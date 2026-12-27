"""Out-of-core evaluation using distinct prompts on the same GGUF.

For this stress test a task is exact reproduction of a short greedy suffix.
This is deliberately separate from the memorized answer and protocol tests.
"""
from __future__ import annotations
import argparse
import contextlib
import concurrent.futures
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import statistics
import subprocess
import sys
import threading
import time

from measure import Counters, args_for, delta, digest, result, settings
from wire import server

PROMPTS=[
    "The capital of France is", "def fibonacci(n):", "H2O is", "SELECT name FROM",
    "Seven times eight is", "Bonjour means", "The violin has", "git status",
    "A compass points", "A tiger is", "Saturn has", "The derivative of",
    "Sourdough starter", "In DNA,", "HTTP status 404", "The speed of light",
]
LIMIT=3


def runner_pids(p):
    ids=list(map(int,re.findall(rb"convoy_runner_pid=(\d+)",p.server_log())))
    if len(ids)!=1: raise RuntimeError(f"expected one persistent Ollama runner, observed {ids}")
    return [p.pid,*ids]


def raw(prompt,stream):
    return {"model":"convoy","raw":True,"prompt":prompt,"stream":stream,
            "options":{"num_predict":LIMIT,"temperature":0,"repeat_penalty":1.0}}


def invoke(cmd,ids,env=None):
    native=cmd[0]=="build/llama-batch"
    prompts=[PROMPTS[i] for i in ids]
    rows=prompts if native else [json.dumps(raw(q,False)) for q in prompts]
    p=subprocess.run(list(map(str,cmd)),input="\n".join(rows)+"\n",text=True,capture_output=True,
                     env=env,timeout=10800)
    if p.returncode:raise RuntimeError((cmd,p.returncode,p.stderr[-1200:],p.stdout[-512:]))
    stats=json.loads(p.stderr.strip().splitlines()[-1])
    samples=[]
    for row in map(json.loads,p.stdout.splitlines()):
        if not 1<=row["id"]<=len(ids):raise ValueError(row)
        if native: data=row
        else:
            data=row["body"]
            if row["status"]!=200 or not data.get("done"):raise ValueError(row)
        samples.append(dict(task=ids[row["id"]-1],text=data.get("response"),ids=data.get("token_ids"),
                            tokens=data.get("eval_count",len(data.get("token_ids",[]))),
                            prefill=data["prompt_eval_count"],first_ns=data["prompt_eval_duration"],
                            elapsed_ns=data["total_duration"]))
    return sorted(samples,key=lambda x:x["task"]),stats


def receive(channel,mode,i):
    llama=mode=="llama-server"
    start=time.perf_counter_ns()
    if llama:
        r=channel.start("/completion",dict(prompt=PROMPTS[i],stream=True,n_predict=LIMIT,
                        temperature=0,cache_prompt=False,return_tokens=True,repeat_penalty=1))
    else:r=channel.start("/api/generate",raw(PROMPTS[i],True))
    if r.status!=200:raise RuntimeError((mode,r.status,r.read()[:512]))
    pieces=[]
    ids=[]
    first=None
    final=None
    for line in r:
        if not line.strip():continue
        if llama:
            if not line.startswith(b"data: "):raise ValueError(line)
            line=line[6:]
        data=json.loads(line)
        if final is not None or "error" in data:raise ValueError(data)
        fragment=data["content" if llama else "response"]
        if fragment and first is None:first=time.perf_counter_ns()
        pieces.append(fragment)
        if llama:ids.extend(data.get("tokens",[]))
        if data["stop" if llama else "done"]:final=data
    end=time.perf_counter_ns()
    if final is None:raise ValueError("missing terminal event")
    prefill=final["timings"]["prompt_n"] if llama else final["prompt_eval_count"]
    if llama and final["timings"]["cache_n"]!=0: raise ValueError("prompt reuse")
    n=len(ids) if llama else final["eval_count"]
    return dict(task=i,first_ns=(first or end)-start,elapsed_ns=end-start,tokens=n,
                prefill=prefill,ids=ids if llama else None,text="".join(pieces))


def http(cmd,ids,mode,n,sha,counters):
    is_ollama=mode=="ollama"
    if is_ollama:
        from ollama_fd import ollama
        service=ollama(cmd[1],n,int(cmd[2]),sha=sha)
    else:service=server(cmd,n,service=mode=="llama-server",startup=3600)
    with service as (channels,ctrl,p):
        pids=runner_pids(p) if is_ollama else [p.pid]
        def total(f):
            values=[f(pid) for pid in pids]
            return sum(values) if min(values)>=0 else -1
        peak=[-1]
        stop=threading.Event()
        def watch():
            while not stop.is_set():
                peak[0]=max(peak[0],total(counters.lib.memory_bytes))
                stop.wait(.01)
        watcher=threading.Thread(target=watch)
        watcher.start()
        try:
            first=total(counters.lib.storage_bytes)
            a=counters.read(p.pid)
            start=[]
            gate=threading.Barrier(n,action=lambda:start.append(time.perf_counter_ns()))
            def work(i):
                gate.wait(timeout=120)
                items=[receive(channels[i],mode,task) for task in ids[i::n]]
                return items,time.perf_counter_ns()
            with concurrent.futures.ThreadPoolExecutor(max_workers=n) as pool:
                results=list(pool.map(work,range(n)))
            duration=max(t for _,t in results)-start[0]
            b=counters.read(p.pid)
            last=total(counters.lib.storage_bytes)
            samples=[s for group,_ in results for s in group]
            stats=ctrl.json("/metrics") if mode in ("convoy","interleaved") else {}
            if is_ollama:
                if pids!=runner_pids(p):raise RuntimeError("runner restarted")
                stats.update(version="0.40.22",runner=p.runner_info.get("runner"),
                             context=p.runner_info.get("context_length"))
        finally:
            stop.set()
            watcher.join()
    stats.update(completed=len(samples),accepted_tokens=sum(s["tokens"] for s in samples),elapsed_ns=duration,
                 process_disk_read_bytes=delta(first,last),device_read_bytes=delta(a[0],b[0]),
                 device_read_ops=delta(a[1],b[1]),peak_rss_bytes=(peak[0] if peak[0]>0 else None)
                 if is_ollama else p.peak_rss_bytes,sampled_rss_bytes=peak[0] if peak[0]>0 else None)
    return sorted(samples,key=lambda x:x["task"]),stats


def check(samples,ids,expected):
    if sorted(ids)!=[s["task"] for s in samples]:raise ValueError("missing responses")
    for s in samples:
        target=expected[s["task"]]
        if s["ids"] is None and s["text"] is None:raise ValueError("no decoded result")
        keys=["tokens","prefill"]+[k for k in ("ids","text") if s[k] is not None]
        s["matched"]=all(s[k]==target[k] for k in keys)
    return sum(s["matched"] for s in samples)


def reference(path,model,sha):
    if path.exists():
        ref=json.loads(path.read_text())
        if ref["model"]!=sha or ref["prompts"]!=PROMPTS or ref["limit"]!=LIMIT:
            raise ValueError("different reference already exists")
        return ref["samples"]
    ids=list(range(len(PROMPTS)))
    # One request at a time. Use the original mmap graph and no re-packing.
    cmd=["build/convoy","engine","--model",model,"--mode","llama","--lanes","1","--ctx","256",
         "--batch","16","--timeout-ms","1800000","--audit"]
    samples,stats=invoke(cmd,ids)
    if len(samples)!=len(ids) or any(r["tokens"]!=LIMIT for r in samples):raise ValueError(samples)
    ref=dict(model=sha,prompts=PROMPTS,limit=LIMIT,samples=samples,metrics=stats,cmd=list(map(str,cmd)))
    with path.open("x") as f:json.dump(ref,f,indent=2)
    return samples


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("model",type=Path)
    ap.add_argument("--out",type=Path,default=Path("results/capacity"))
    ap.add_argument("--agents",type=int,nargs="+",choices=range(1,17),default=[1,2,4,8,16])
    ap.add_argument("--scopes",nargs="+",choices=["engine","server"],default=["engine","server"])
    ap.add_argument("--modes",nargs="+",default=["convoy","interleaved","llama-batch","llama-server","ollama"])
    ap.add_argument("--tuning",type=Path)
    ap.add_argument("--uncached",action="store_true")
    ap.add_argument("--repeats",type=int,default=1)
    ap.add_argument("--reference-only",action="store_true")
    a=ap.parse_args()
    a.out.mkdir(parents=True,exist_ok=True)
    sha=digest(a.model)
    if (a.out/"model.json").exists():
        if sha!=json.loads((a.out/"model.json").read_text())["model"]:raise ValueError("unexpected model")
    oracle=reference(a.out/"reference.json",a.model,sha)
    print("independent reference",sha,len(oracle),flush=True)
    if a.reference_only:return
    output=a.out/("nocache.jsonl" if a.uncached else "sweep.jsonl")
    counters=Counters()
    complete=set()
    if output.exists():
        for row in map(json.loads,output.read_text().splitlines()):
            if row["model"]!=sha:raise ValueError("weight drift")
            matches=check(row["samples"],row["order"],oracle)
            if row["matches"]!=matches:raise ValueError("invalid prior evidence")
            complete.add(tuple(row[k] for k in ("scope","mode","agents","repeat","tuning")))
    tuning=json.loads(a.tuning.read_text()) if a.tuning else {}
    digests={str(p):digest(p) for p in (Path("build/convoy"),*Path("build/lib").glob("libconvoy*"),
             Path("build/llama-batch"),Path("build/llama-server-fd"),Path("build/ollama-fd"),
             Path("build/ollama-runner-fd")) if p.is_file()}
    for rep in range(a.repeats):
        for n in a.agents:
            choices=[]
            for scope in a.scopes:
                for mode in a.modes:
                    if scope=="engine" and mode in ("llama-server","ollama"):continue
                    if scope=="server" and mode=="llama-batch":continue
                    if a.uncached and mode not in ("convoy","interleaved"):continue
                    choices.append((scope,mode))
            random.Random(513+n+rep*29).shuffle(choices)
            for scope,mode in choices:
                key=tuning.get(scope,{}).get(mode,{"convoy":"8-100-pipe","interleaved":"8-0-pipe",
                        "llama-batch":"1-unified","llama-server":"1-unified","ollama":"1"}[mode])
                if (scope,mode,n,rep,key) in complete:continue
                if mode=="ollama": cmd=["build/ollama-fd",a.model,key]
                else:
                    cmd=args_for(mode,n,settings(mode,key),a.model,a.uncached)
                    if mode in ("convoy","interleaved"):
                        cmd[cmd.index("--timeout-ms")+1]=1800000
                        if scope=="server":cmd[1]="serve"
                    elif mode=="llama-server":cmd.append("--no-repack")
                ids=list(range(n))
                print("start",scope,mode,n,key,flush=True)
                idle=counters.environment()
                if scope=="engine":
                    samples,stats=invoke(cmd,ids,dict(os.environ,CONVOY_NO_REPACK="1"))
                else:samples,stats=http(cmd,ids,mode,n,sha,counters)
                matches=check(samples,ids,oracle)
                row=result(scope,mode,n,key,rep,ids,stats,samples,idle,cmd)
                row.update(model=sha,binaries=digests,matches=matches,task_count=n,
                           tasks_per_hour=matches*3600*1e9/stats["elapsed_ns"])
                with output.open("a") as out:
                    out.write(json.dumps(row,separators=(",",":"),allow_nan=False)+"\n")
                    out.flush()
                    os.fsync(out.fileno())
                print("end",scope,mode,n,matches,round(row["tasks_per_hour"],1),flush=True)


if __name__=="__main__":main()
