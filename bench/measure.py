"""Paired CPU engine and HTTP workload. Every record must pass answer checks.

Run from the project root. A run file is append-only. Resume validates input
digests and observed task IDs before skipping any completed measurement.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor
import ctypes
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import statistics
import subprocess
import sys
import threading
import time

from wire import server

ROOT=Path(__file__).resolve().parents[1]
NS=1_000_000_000
CTXT=256
LIMIT=12
INPUTS=json.loads((ROOT/"examples/cues.json").read_text())
MODEL_SHA="4ca9db950fa8fbfeb421a987d7f1bb1fee15558f7e375c7c6f60116a24c86c22"


def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def p95(values):
    return sorted(values)[math.ceil(.95*len(values))-1]


def delta(a,b):
    return b-a if a>=0 and b>=a else None


def ratios(count, accepted):
    return count/accepted if count is not None and count>=0 and accepted>0 else None


class Counters:
    def __init__(self):
        suffix=".dylib" if sys.platform=="darwin" else ".so"
        self.lib=ctypes.CDLL(str(ROOT/"build"/"lib"/("libconvoy_counters"+suffix)))
        for f in (self.lib.storage_bytes,self.lib.device_reads,self.lib.memory_bytes):
            f.argtypes=[ctypes.c_int]
            f.restype=ctypes.c_int64

    def read(self,pid):
        return (self.lib.device_reads(0),self.lib.device_reads(1),self.lib.storage_bytes(pid))

    def environment(self):
        a=self.read(os.getpid())
        start=time.perf_counter_ns()
        time.sleep(.1)
        b=self.read(os.getpid())
        return {"duration_ns":time.perf_counter_ns()-start,"device_bytes":delta(a[0],b[0]),
                "device_ops":delta(a[1],b[1])}


def settings(mode, key):
    if mode in ("llama-batch","llama-server"):
        return {"threads":int(key.split("-")[0]),"unified":key.endswith("-unified"),"batch":128}
    return {"threads":1,"batch":16,"slots":int(key.split("-")[0]),
            "window":int(key.split("-")[1]),"sync":key.endswith("-sync")}


def args_for(mode,n,params,model,uncached):
    if mode=="llama-batch":
        return ["build/llama-batch",model,n,params["threads"],params["batch"],CTXT,LIMIT,int(params["unified"])]
    if mode=="llama-server":
        return ["build/llama-server-fd","-m",model,"-t",params["threads"],"-tb",params["threads"],
                "-np",n,"-c",CTXT*n,"-b",params["batch"],"-ub",params["batch"],"--offline","--no-ui",
                "--no-warmup","--device","none","--fit","off","-ngl",0,"--no-op-offload","--no-kv-offload",
                "--cache-ram",0,"--no-cache-prompt","--kv-unified" if params["unified"] else "--no-kv-unified"]
    argv=["build/convoy","engine","--mode",mode,"--model",model,"--ctx",CTXT,"--lanes",n,
          "--batch",params["batch"],"--threads",params["threads"],"--slots",params["slots"],
          "--window-us",params["window"],"--timeout-ms",300000]
    if params["sync"]: argv.append("--sync")
    if uncached and mode!="llama": argv.append("--uncached")
    return argv


def request(cue,stream):
    return dict(model="convoy",raw=True,prompt=cue+":",stream=stream,
                options={"temperature":0,"num_predict":LIMIT,"repeat_penalty":1.0})


def verify(task_ids, samples):
    if sorted(task_ids)!=sorted(s["task"] for s in samples):
        raise ValueError("dropped, duplicated or unexpected task")
    for s in samples:
        cue,target=INPUTS[s["task"]]
        if s["text"]!=target or s["tokens"]!=len(target.encode()) or s["prefill"]!=len(cue.encode())+1:
            raise ValueError((cue,s))
        if s["elapsed_ns"]<=0 or s["first_ns"]<0 or s["first_ns"]>s["elapsed_ns"]:
            raise ValueError("invalid latency")


def engine(cmd,task_ids):
    batched=cmd[0].endswith("llama-batch")
    rows=[INPUTS[i][0]+":" if batched else json.dumps(request(INPUTS[i][0],False)) for i in task_ids]
    p=subprocess.run(list(map(str,cmd)),input="\n".join(rows)+"\n",text=True,capture_output=True,timeout=900)
    if p.returncode:
        raise RuntimeError((cmd,p.returncode,p.stdout[-1200:],p.stderr[-1600:]))
    stats=json.loads(p.stderr.strip().splitlines()[-1])
    samples=[]
    for row in map(json.loads,p.stdout.splitlines()):
        if not 1<=row["id"]<=len(task_ids): raise ValueError(row)
        if batched:
            body=row
            text=bytes(body["token_ids"]).decode()
            tokens=len(body["token_ids"])
        else:
            body=row["body"]
            if row["status"]!=200 or not body["done"] or body["done_reason"]!="stop":
                raise ValueError(row)
            text=body["response"]
            tokens=body["eval_count"]
        samples.append(dict(task=task_ids[row["id"]-1],text=text,tokens=tokens,prefill=body["prompt_eval_count"],
                            elapsed_ns=body["total_duration"],first_ns=body["prompt_eval_duration"]))
    verify(task_ids,samples)
    if stats["completed"]!=len(task_ids) or stats["accepted_tokens"]!=sum(s["tokens"] for s in samples):
        raise ValueError("count mismatch")
    return samples,stats


def stream(c,cue,kind):
    start=time.perf_counter_ns()
    native=kind=="llama-server"
    if native:
        r=c.start("/completion",dict(prompt=cue+":",stream=True,n_predict=LIMIT,temperature=0,
                                    cache_prompt=False,return_tokens=True,repeat_penalty=1))
    else:
        r=c.start("/api/generate",request(cue,True))
    if r.status!=200:
        raise ValueError((kind,r.status,r.read()[:1024]))
    text=""
    first=None
    final=None
    for line in r:
        if not line.strip(): continue
        if native:
            if not line.startswith(b"data: "): raise ValueError(line)
            line=line[6:]
        data=json.loads(line)
        if final is not None or "error" in data: raise ValueError(data)
        piece=data["content" if native else "response"]
        if piece and first is None: first=time.perf_counter_ns()
        text+=piece
        if data["stop" if native else "done"]: final=data
    end=time.perf_counter_ns()
    if first is None or final is None: raise ValueError(f"truncated reply: {text}")
    if native:
        assert final["stop_type"]=="eos" and final["timings"]["cache_n"]==0
        prefill=final["timings"]["prompt_n"]
    else:
        assert final["done_reason"]=="stop"
        prefill=final["prompt_eval_count"]
    # The Cues byte vocabulary has exactly one token for every answer byte.
    # Never count the terminal EOS, which different APIs report differently.
    return dict(text=text,tokens=len(text.encode()),prefill=prefill,first_ns=first-start,elapsed_ns=end-start)


def exercise(channels,task_ids,kind):
    # Closed-loop, work-conserving refill. No artificial barrier between waves.
    n=len(channels)
    todo=iter(task_ids[n:])
    lock=threading.Lock()
    start=[None]
    def release(): start[0]=time.perf_counter_ns()
    gate=threading.Barrier(n,action=release)
    def run(i):
        c=channels[i]
        k=task_ids[i]
        rows=[]
        gate.wait(timeout=60)
        while k is not None:
            sample=stream(c,INPUTS[k][0],kind)
            rows.append(dict(task=k,**sample))
            with lock: k=next(todo,None)
        return rows,time.perf_counter_ns()
    with ThreadPoolExecutor(max_workers=n) as pool:
        results=list(pool.map(run,range(n)))
    duration=max(t for _,t in results)-start[0]
    samples=[s for rows,_ in results for s in rows]
    verify(task_ids,samples)
    return samples,duration


def http(cmd,task_ids,mode,n,counters):
    native=mode=="llama-server"
    if not native: cmd[1]="serve"
    stats={}
    with server(cmd,n,service=native) as (channels,ctrl,p):
        # No prompt is used for readiness. Counters start after loading.
        a=counters.read(p.pid)
        samples,duration=exercise(channels,task_ids,mode)
        b=counters.read(p.pid)
        if not native:
            stats=ctrl.json("/metrics")
            assert stats["completed"]==len(task_ids) and stats["failures"]==stats["cancelled"]==0
        stats.update(elapsed_ns=duration,device_read_bytes=delta(a[0],b[0]),device_read_ops=delta(a[1],b[1]),
                     process_disk_read_bytes=delta(a[2],b[2]),accepted_tokens=sum(s["tokens"] for s in samples),
                     completed=len(samples))
    stats["peak_rss_bytes"]=p.peak_rss_bytes
    return samples,stats


def result(scope,mode,n,key,rep,ids,stats,samples,baseline,cmd):
    accepted=sum(s["tokens"] for s in samples)
    dt=stats["elapsed_ns"]
    if dt<=0 or not accepted: raise ValueError("empty measurement")
    return dict(scope=scope,mode=mode,agents=n,tuning=key,repeat=rep,order=ids,
                tasks_per_hour=len(samples)*3600*NS/dt,p95_ms=p95([s["elapsed_ns"] for s in samples])/1e6,
                p95_first_ms=p95([s["first_ns"] for s in samples])/1e6,
                peak_mib=stats["peak_rss_bytes"]/2**20 if stats.get("peak_rss_bytes") else None,
                device_bytes_per_token=ratios(stats.get("device_read_bytes"),accepted),
                device_ops_per_token=ratios(stats.get("device_read_ops"),accepted),
                process_bytes_per_token=ratios(stats.get("process_disk_read_bytes"),accepted),
                logical_bytes_per_token=ratios(stats.get("expert_bytes"),accepted) if mode in ("convoy","interleaved") else None,
                stats=stats,idle=baseline,cmd=list(map(str,cmd)),samples=samples)


def variants(scope):
    return ["convoy","interleaved","llama-batch" if scope=="engine" else "llama-server"]


def calibrated(path):
    times={}
    for r in map(json.loads,path.read_text().splitlines()):
        k=r["scope"],r["mode"],r["tuning"]
        times.setdefault(k,[]).append(r["tasks_per_hour"])
    choices={}
    for (scope,mode,key),values in times.items():
        score=statistics.geometric_mean(values)
        if score>choices.get((scope,mode),(0,""))[0]:
            choices[scope,mode]=(score,key)
    return {k:v[1] for k,v in choices.items()}


def plan(a):
    if a.calibrate:
        choices={}
    elif a.tuning:
        choices=calibrated(a.tuning)
    else:
        choices={}
    for rep in range(a.repeats):
        for n in a.agents:
            todo=[]
            ids=list(range(24,32)) if a.calibrate else list(range(a.tasks))
            random.Random(4594+rep*31+n).shuffle(ids)
            if n>len(ids): raise ValueError("not enough distinct tasks")
            for scope in a.scopes:
                for mode in variants(scope):
                    if a.modes and mode not in a.modes: continue
                    if mode.startswith("llama"):
                        keys=["1-unified","2-unified","4-split","4-unified"]
                    else:
                        keys=["2-0-sync","2-100-sync","2-0-pipe"]
                        if mode=="interleaved": keys.remove("2-100-sync")
                    if not a.calibrate: keys=[choices.get((scope,mode),keys[0])]
                    for key in keys:
                        todo.append((scope,mode,n,key,rep,ids))
            random.Random(883+n+rep*99).shuffle(todo)
            yield from todo


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("output",type=Path)
    ap.add_argument("--model",default="examples/cues.gguf")
    ap.add_argument("--calibrate",action="store_true")
    ap.add_argument("--tuning",type=Path)
    ap.add_argument("--scopes",nargs="+",choices=["engine","server"],default=["engine","server"])
    ap.add_argument("--modes",nargs="+")
    ap.add_argument("--tasks",default=24,type=int,choices=range(1,25))
    ap.add_argument("--agents",nargs="+",type=int,choices=range(1,17))
    ap.add_argument("--repeats",type=int,default=1)
    ap.add_argument("--uncached",action="store_true")
    a=ap.parse_args()
    if not a.agents:a.agents=[1,8] if a.calibrate else list(range(1,17))
    if a.repeats<1:ap.error("positive repeats required")
    inputs=digest(a.model)
    if inputs!=MODEL_SHA:ap.error("benchmark requires the shipped, byte-token Cues checkpoint")
    a.output.parent.mkdir(parents=True,exist_ok=True)
    counters=Counters()
    cases=list(plan(a))
    if not cases: ap.error("empty measurement plan")
    binaries=set()
    for scope,mode,n,key,rep,ids in cases:
        binaries.add(args_for(mode,n,settings(mode,key),a.model,a.uncached)[0])
    suffix=".dylib" if sys.platform=="darwin" else ".so"
    binaries.update("build/lib/libconvoy_"+lib+suffix for lib in ("native","counters"))
    hashes={p:digest(p) for p in sorted(binaries)}
    manifest=dict(model=inputs,workload=digest("examples/cues.json"),binaries=hashes,
                  cpu=platform.machine(),system=platform.system(),os_version=platform.release(),
                  mem_bytes=os.sysconf("SC_PAGE_SIZE")*os.sysconf("SC_PHYS_PAGES"),
                  device=os.getenv("CONVOY_DEVICE","disk0" if sys.platform=="darwin" else None),
                  uncached=a.uncached,plan=[list(it) for it in cases],harness=digest(__file__),
                  wire=digest(Path(__file__).with_name("wire.py")))
    receipt=a.output.with_suffix(".manifest.json")
    if receipt.exists():
        if json.loads(receipt.read_text())!=manifest: raise ValueError("changed inputs, use a new run path")
    else:
        if a.output.exists(): raise ValueError("missing run manifest")
        receipt.write_text(json.dumps(manifest,indent=2)+"\n")
    done=0
    if a.output.exists():
        for row in map(json.loads,a.output.read_text().splitlines()):
            if tuple(row[k] for k in ("scope","mode","agents","tuning","repeat","order"))!=cases[done]:
                raise ValueError("inconsistent run prefix")
            verify(row["order"],row["samples"])
            done+=1
    with a.output.open("a") as f:
        for ix,(scope,mode,n,key,rep,ids) in enumerate(cases[done:],done+1):
            params=settings(mode,key)
            cmd=args_for(mode,n,params,a.model,a.uncached)
            idle=counters.environment()
            if scope=="engine": samples,stats=engine(cmd,ids)
            else: samples,stats=http(cmd,ids,mode,n,counters)
            row=result(scope,mode,n,key,rep,ids,stats,samples,idle,cmd)
            f.write(json.dumps(row,separators=(",",":"),allow_nan=False)+"\n")
            f.flush()
            os.fsync(f.fileno())
            print(ix,len(cases),scope,mode,n,key,round(row["tasks_per_hour"]),round(row["p95_ms"],3),flush=True)


if __name__=="__main__": main()
