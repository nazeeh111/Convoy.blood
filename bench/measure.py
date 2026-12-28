"""Paired CPU engine and HTTP workload. Every record must pass answer checks.

Run from the project root. A run file is append-only. Resume validates input
digests and observed task IDs before skipping any completed measurement.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor
import ctypes
import json
import math
import os
from pathlib import Path
import platform
import random
import re
import shutil
import statistics
import subprocess
import sys
import threading
import time

import chat_workload
from wire import server
from sampling import measure_http
from fixtures import F32, digest, fixture

ROOT=Path(__file__).resolve().parents[1]
NS=1_000_000_000
CTXT=256
LIMIT=12
INPUTS=json.loads((ROOT/"examples/cues.json").read_text())
MODEL_SHA=F32.sha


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


def guard(folder,gib,percent):
    """Pause only before a new measurement, after fsync of the last row."""
    if shutil.disk_usage(folder).free<gib*2**30:
        raise SystemExit("Paused at a trial boundary to preserve free storage")
    if percent:
        data=subprocess.check_output(["/usr/bin/memory_pressure","-Q"],text=True)
        available=re.search(r"free percentage:\s*(\d+)%",data)
        if not available or int(available[1])<percent:
            raise SystemExit("Paused at a trial boundary to preserve free memory")


def settings(mode, key):
    if key.endswith("-b64") and mode in ("convoy","interleaved"):
        return dict(settings(mode,key.removesuffix("-b64")),batch=64)
    if key.endswith("-reuse") and mode=="llama-server":
        return dict(settings(mode,key.removesuffix("-reuse")),reuse=True)
    if mode=="ollama": return {"threads":int(key)}
    if mode in ("llama-batch","llama-server"):
        return {"threads":int(key.split("-")[0]),"unified":key.endswith("-unified"),"batch":128}
    parts=key.split("-")
    if len(parts) not in (3,4) or parts[2] not in ("sync","pipe"):
        raise ValueError("invalid offload setting")
    policy=parts[3] if len(parts)==4 else ""
    if policy and (mode!="convoy" or policy not in ("drain","span","planes")):
        raise ValueError("unknown or incompatible read policy")
    return {"threads":1,"batch":16,"slots":int(parts[0]),
            "window":int(parts[1]),"sync":parts[2]=="sync","policy":policy}


def args_for(mode,n,params,model,uncached,*,chat=False,scope=None):
    cmd=base_args(mode,n,params,model,uncached)
    if not chat:return cmd
    if scope not in ("engine","server"):raise ValueError("chat requires a scope")
    if mode=="llama-batch":cmd.append("--hex-prompts")
    if mode=="llama-server":
        cmd.extend(["--chat-template","chatml"])
        if params.get("reuse"):cmd[cmd.index("--no-cache-prompt")]="--cache-prompt"
    if mode in ("convoy","interleaved") and scope=="server":
        cmd.extend(["--chat-template","model"])
    return cmd


def base_args(mode,n,params,model,uncached):
    if mode=="ollama": return ["build/ollama-fd",model,params["threads"]]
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
    if params["policy"]=="drain": argv.append("--drain-victims")
    if params["policy"] in ("span","planes"): argv.extend(["--read-span",4])
    if params["policy"]=="planes": argv.extend(["--cache-layout","planes"])
    if uncached and mode!="llama": argv.append("--uncached")
    return argv


def request(cue,stream):
    return dict(model="convoy",raw=True,prompt=cue+":",stream=stream,
                options={"temperature":0,"num_predict":LIMIT,"repeat_penalty":1.0})


def verify(task_ids, samples,*,chat=False):
    if sorted(task_ids)!=sorted(s["task"] for s in samples):
        raise ValueError("dropped, duplicated or unexpected task")
    for s in samples:
        cue,target=INPUTS[s["task"]]
        prompt_tokens=chat_workload.length(cue) if chat else len(cue.encode())+1
        if s["text"]!=target or s["tokens"]!=len(target.encode()) or s["prefill"]!=prompt_tokens:
            raise ValueError((cue,s))
        if s["elapsed_ns"]<=0 or s["first_ns"]<0 or s["first_ns"]>s["elapsed_ns"]:
            raise ValueError("invalid latency")


def engine(cmd,task_ids,*,chat=False):
    batched=cmd[0].endswith("llama-batch")
    rows=[]
    for i in task_ids:
        cue=INPUTS[i][0]
        prompt=chat_workload.render(cue) if chat else cue+":"
        if batched:
            rows.append(prompt.encode().hex() if chat else prompt)
        else:
            rows.append(json.dumps(dict(request(cue,False),prompt=prompt)))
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
    if chat:
        for sample in samples:sample.update(cached=0,reported_eval=sample["tokens"])
    verify(task_ids,samples,chat=chat)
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
            # The pinned server emits SSE comment heartbeats during a wait.
            # These contribute to elapsed time and never count as first text.
            if line.startswith(b":"): continue
            if not line.startswith(b"data:"): raise ValueError(line)
            line=line[5:]
        data=json.loads(line)
        if final is not None or "error" in data: raise ValueError(data)
        piece=data["content" if native else "response"]
        if piece and first is None: first=time.perf_counter_ns()
        text+=piece
        if data["stop" if native else "done"]: final=data
    end=time.perf_counter_ns()
    if first is None or final is None: raise ValueError(f"truncated reply: {text}")
    if native:
        if final["stop_type"]!="eos" or final["timings"]["cache_n"]!=0: raise ValueError(final)
        prefill=final["timings"]["prompt_n"]
    else:
        if final["done_reason"]!="stop": raise ValueError(final)
        prefill=final["prompt_eval_count"]
    # The Cues byte vocabulary has exactly one token for every answer byte.
    # Never count the terminal EOS, which different APIs report differently.
    return dict(text=text,tokens=len(text.encode()),prefill=prefill,first_ns=first-start,elapsed_ns=end-start)


def exercise(channels,task_ids,kind,*,chat=False,reuse=False):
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
            if chat:
                sample=chat_workload.stream(c,INPUTS[k][0],kind,LIMIT,reuse)
            else:
                sample=stream(c,INPUTS[k][0],kind)
            rows.append(dict(task=k,**sample))
            with lock: k=next(todo,None)
        return rows,time.perf_counter_ns()
    with ThreadPoolExecutor(max_workers=n) as pool:
        results=list(pool.map(run,range(n)))
    duration=max(t for _,t in results)-start[0]
    samples=[s for rows,_ in results for s in rows]
    verify(task_ids,samples,chat=chat)
    return samples,duration


def http(cmd,task_ids,mode,n,counters,*,model_sha=MODEL_SHA,store=None,chat=False):
    runner=mode=="ollama"
    if runner:
        from ollama_fd import ollama
        if model_sha!=MODEL_SHA and store is None:
            raise ValueError("the quantized trial needs its own temporary store")
        opts={} if store is None else {"store":store}
        service=ollama(cmd[1],n,cmd[2],sha=model_sha,**opts)
    else:
        if mode!="llama-server": cmd[1]="serve"
        service=server(cmd,n,service=mode=="llama-server")
    with service as (channels,ctrl,p):
        if chat:chat_workload.probe(ctrl,mode)
        # Count the server and any child runner after loading, excluding the client.
        with measure_http(p,counters,runner) as observed:
            samples,duration=exercise(channels,task_ids,mode,chat=chat,reuse="--cache-prompt" in cmd)
        stats={}
        if mode in ("convoy","interleaved"):
            stats=ctrl.json("/metrics")
            if stats["completed"]!=len(task_ids) or stats["failures"] or stats["cancelled"]:
                raise ValueError("server counters disagree with completed task count")
        stats.update(observed)
        stats.update(elapsed_ns=duration,accepted_tokens=sum(s["tokens"] for s in samples),
                     completed=len(samples))
    if not runner: stats["peak_rss_bytes"]=p.peak_rss_bytes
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


def variants(scope,with_ollama):
    modes = ["convoy","interleaved","llama-batch" if scope=="engine" else "llama-server"]
    if with_ollama and scope=="server": modes.append("ollama")
    return modes


def calibrated(path):
    receipt=json.loads(path.with_suffix(".manifest.json").read_text())
    rows=[json.loads(line) for line in path.read_text().splitlines()]
    if not rows or len(rows)!=len(receipt["plan"]):raise ValueError("incomplete tuning run")
    if receipt.get("chat"):
        # Validate the entire candidate grid before choosing a winner.
        groups={}
        for scope,mode,n,key,rep,ids in receipt["plan"]:
            if mode not in variants(scope,True) or key not in candidates(mode,True,chat=True):
                raise ValueError("unknown chat candidate")
            visits=groups.setdefault((scope,mode),{}).setdefault(key,set())
            if (n,rep) in visits:raise ValueError("duplicate chat calibration")
            visits.add((n,rep))
        for (_,mode),tested in groups.items():
            if set(tested)!=set(candidates(mode,True,chat=True)) or len({frozenset(s) for s in tested.values()})!=1:
                raise ValueError("incomplete chat calibration")
    times={}
    for r,planned in zip(rows,receipt["plan"],strict=True):
        actual=[r[k] for k in ("scope","mode","agents","tuning","repeat","order")]
        if planned!=actual or sorted(r["order"])!=list(range(24,32)):
            raise ValueError("wrong tuning partition or measurement plan")
        verify(r["order"],r["samples"],chat=bool(receipt.get("chat")))
        if receipt.get("chat"):
            validate_chat_row(r,receipt)
        expected=len(r["samples"])*3600*NS/r["stats"]["elapsed_ns"]
        if not math.isclose(r["tasks_per_hour"],expected):raise ValueError("invalid calibration rate")
        k=r["scope"],r["mode"],r["tuning"]
        times.setdefault(k,[]).append(r["tasks_per_hour"])
    choices={}
    for (scope,mode,key),values in times.items():
        score=statistics.geometric_mean(values)
        if score>choices.get((scope,mode),(0,""))[0]:
            choices[scope,mode]=(score,key)
    return {k:v[1] for k,v in choices.items()}


def validate_chat_row(row,manifest):
    from fixtures import checkpoint
    scope,mode,n,key=(row[k] for k in ("scope","mode","agents","tuning"))
    cmd=args_for(mode,n,settings(mode,key),checkpoint(manifest["model"]).label,
                 manifest["uncached"],chat=True,scope=scope)
    if scope=="server" and mode in ("convoy","interleaved"):cmd[1]="serve"
    samples,stats=row["samples"],row["stats"]
    if row["cmd"]!=list(map(str,cmd)):raise ValueError("different chat invocation")
    if stats["completed"]!=len(samples) or stats["accepted_tokens"]!=sum(s["tokens"] for s in samples):
        raise ValueError("different completed chat work")
    if stats["elapsed_ns"]<=0 or not math.isclose(len(samples)*3.6e12/stats["elapsed_ns"],row["tasks_per_hour"]):
        raise ValueError("inconsistent chat timing")
    chat_workload.verify_stats(scope,mode,n,stats,samples,row["cmd"])


def candidates(mode,range_tuning,*,chat=False):
    if chat:
        base=candidates(mode,range_tuning)
        if mode=="llama-server":return base+[k+"-reuse" for k in base]
        if mode in ("convoy","interleaved"):return base+[k+"-b64" for k in base]
        return base
    if mode=="ollama":
        return ["1","2","4"]
    if mode.startswith("llama"):
        return ["1-unified","2-unified","4-split","4-unified"]
    slots=4 if range_tuning else 2
    if mode=="interleaved":
        return [f"{slots}-0-sync",f"{slots}-0-pipe"]
    keys=[f"{slots}-{v}" for v in ("0-sync","100-sync","0-pipe")]
    if range_tuning:
        # Select on calibration inputs only. Always include the no-range arms.
        keys += ["4-0-sync-drain"]+[f"{k}-{p}" for k in keys for p in ("span","planes")]
    return keys


def plan(a):
    if a.calibrate:
        choices={}
    elif a.tuning:
        choices=calibrated(a.tuning)
    else:
        choices={}
    for rep in range(a.repeats):
        counts=list(a.agents)
        if a.range_tuning:
            random.Random(24491+rep).shuffle(counts)
        for n in counts:
            todo=[]
            ids=list(range(24,32)) if a.calibrate else list(range(a.tasks))
            random.Random(4594+rep*31+n).shuffle(ids)
            if n>len(ids): raise ValueError("not enough distinct tasks")
            for scope in a.scopes:
                for mode in variants(scope,a.with_ollama):
                    if a.modes and mode not in a.modes: continue
                    keys=candidates(mode,a.range_tuning,chat=getattr(a,"chat",False))
                    if not a.calibrate: keys=[choices.get((scope,mode),keys[0])]
                    for key in keys:
                        todo.append((scope,mode,n,key,rep,ids))
            random.Random(883+n+rep*99).shuffle(todo)
            yield from todo


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("output",type=Path)
    ap.add_argument("--model",default=F32.label)
    ap.add_argument("--experts-q4",action="store_true",help="quantize only the pinned Cues expert rows in a temporary directory")
    ap.add_argument("--calibrate",action="store_true")
    ap.add_argument("--chat",action="store_true",help="ChatML inputs and streaming chat endpoints")
    ap.add_argument("--with-ollama",action="store_true",help="include the pinned Ollama HTTP baseline")
    ap.add_argument("--tuning",type=Path)
    ap.add_argument("--scopes",nargs="+",choices=["engine","server"],default=["engine","server"])
    ap.add_argument("--modes",nargs="+",choices=["convoy","interleaved","llama-batch","llama-server","ollama"])
    ap.add_argument("--tasks",default=24,type=int,choices=range(1,25))
    ap.add_argument("--agents",nargs="+",type=int,choices=range(1,17))
    ap.add_argument("--repeats",type=int,default=1)
    ap.add_argument("--uncached",action="store_true")
    ap.add_argument("--range-tuning",action="store_true",help="four slots, including grouped IO candidates")
    ap.add_argument("--reserve-gib",type=int,default=2)
    ap.add_argument("--min-free-percent",type=int,default=0,choices=range(101))
    a=ap.parse_args()
    if a.modes and "ollama" in a.modes:a.with_ollama=True
    if a.uncached and (not a.modes or set(a.modes)-{"convoy","interleaved"}):
        ap.error("the uncached flag is only supported by --modes convoy interleaved")
    if not a.agents:a.agents=[1,8] if a.calibrate else list(range(1,17))
    if a.repeats<1:ap.error("positive repeats required")
    if a.min_free_percent and sys.platform!="darwin":
        ap.error("the optional memory guard requires Darwin memory_pressure")
    if a.reserve_gib<1:ap.error("reserve at least one GiB")
    if len(set(a.agents))!=len(a.agents):ap.error("duplicate concurrency")
    if a.range_tuning and not (a.calibrate or a.tuning):
        ap.error("--range-tuning requires --calibrate or --tuning")
    if a.calibrate and a.tuning:ap.error("calibration cannot consume its own results")
    if a.experts_q4 and not a.range_tuning:
        ap.error("--experts-q4 requires --range-tuning")
    if a.chat and not a.range_tuning:ap.error("--chat requires --range-tuning")
    a.output.parent.mkdir(parents=True,exist_ok=True)
    guard(a.output.parent,a.reserve_gib,a.min_free_percent)
    with fixture(a.model,a.experts_q4) as (info,path,store):
        run(a,info,path,store)


def run(a,info,model,store):
    counters=Counters()
    cases=list(plan(a))
    if not cases:raise ValueError("empty measurement plan")
    chat=getattr(a,"chat",False)
    binaries=set()
    for scope,mode,n,key,rep,ids in cases:
        binaries.add(args_for(mode,n,settings(mode,key),model,a.uncached,chat=chat,scope=scope)[0])
    if "build/ollama-fd" in binaries: binaries.add("build/llama-server-fd")
    suffix=".dylib" if sys.platform=="darwin" else ".so"
    binaries.update("build/lib/libconvoy_"+lib+suffix for lib in ("native","counters"))
    hashes={p:digest(p) for p in sorted(binaries)}
    manifest=dict(model=info.sha,workload=digest("examples/cues.json"),binaries=hashes,
                  converter=digest(Path(__file__).with_name("fixtures.py")),
                  cpu=platform.machine(),system=platform.system(),os_version=platform.release(),
                  mem_bytes=os.sysconf("SC_PAGE_SIZE")*os.sysconf("SC_PHYS_PAGES"),
                  device=os.getenv("CONVOY_DEVICE","disk0" if sys.platform=="darwin" else None),
                  uncached=a.uncached,range_tuning=a.range_tuning,
                  reserve_gib=a.reserve_gib,min_free_percent=a.min_free_percent,
                  plan=[list(it) for it in cases],harness=digest(__file__),
                  wire=digest(Path(__file__).with_name("wire.py")),
                  sampling=digest(Path(__file__).with_name("sampling.py")),
                  ollama=digest(Path(__file__).with_name("ollama_fd.py")) if a.with_ollama else None)
    if chat:manifest["chat"]=digest(Path(chat_workload.__file__))
    if a.tuning:
        prior=json.loads(a.tuning.with_suffix(".manifest.json").read_text())
        for key in ("model","workload","cpu","system","os_version","mem_bytes","device","binaries",
                    "uncached","harness","wire","sampling","ollama","range_tuning",
                    "reserve_gib","min_free_percent","converter","chat"):
            if manifest.get(key)!=prior.get(key): raise ValueError(f"tuning input changed: {key}")
        winners=calibrated(a.tuning)
        if any(winners.get((scope,mode))!=key for scope,mode,_,key,*_ in cases):
            raise ValueError("missing tuning result for selected implementation")
    receipt=a.output.with_suffix(".manifest.json")
    if receipt.exists():
        if json.loads(receipt.read_text())!=manifest: raise ValueError("changed inputs, use a new run path")
    else:
        if a.output.exists(): raise ValueError("missing run manifest")
        with receipt.open("x") as f:json.dump(manifest,f,separators=(",",":"))
    done=0
    if a.output.exists():
        for row in map(json.loads,a.output.read_text().splitlines()):
            if done>=len(cases): raise ValueError("excess measurements")
            if tuple(row[k] for k in ("scope","mode","agents","tuning","repeat","order"))!=cases[done]:
                raise ValueError("inconsistent run prefix")
            verify(row["order"],row["samples"],chat=chat)
            if chat:
                validate_chat_row(row,manifest)
            done+=1
    with a.output.open("a") as f:
        for ix,(scope,mode,n,key,rep,ids) in enumerate(cases[done:],done+1):
            guard(a.output.parent,a.reserve_gib,a.min_free_percent)
            params=settings(mode,key)
            cmd=args_for(mode,n,params,model,a.uncached,chat=chat,scope=scope)
            idle=counters.environment()
            if scope=="engine": samples,stats=engine(cmd,ids,chat=chat)
            else: samples,stats=http(cmd,ids,mode,n,counters,model_sha=info.sha,store=store,chat=chat)
            if chat:chat_workload.verify_stats(scope,mode,n,stats,samples,cmd)
            public_cmd=[info.label if arg==model else arg for arg in cmd]
            row=result(scope,mode,n,key,rep,ids,stats,samples,idle,public_cmd)
            if chat:validate_chat_row(row,manifest)
            f.write(json.dumps(row,separators=(",",":"),allow_nan=False)+"\n")
            f.flush()
            os.fsync(f.fileno())
            print(ix,len(cases),scope,mode,n,key,round(row["tasks_per_hour"]),round(row["p95_ms"],3),flush=True)


if __name__=="__main__": main()
