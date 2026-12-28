"""Out-of-core evaluation using distinct prompts on the same GGUF.

For this stress test a task is exact reproduction of a short greedy suffix.
This is deliberately separate from the memorized answer and protocol tests.
"""
from __future__ import annotations
import argparse
import ctypes
import concurrent.futures
from contextlib import contextmanager
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import platform
import threading
import time

from measure import Counters, INPUTS, MODEL_SHA, args_for, digest, guard, result, settings
from wire import server
from sampling import measure_http

PROMPTS=[
    "The capital of France is", "def fibonacci(n):", "H2O is", "SELECT name FROM",
    "Seven times eight is", "Bonjour means", "The violin has", "git status",
    "A compass points", "A tiger is", "Saturn has", "The derivative of",
    "Sourdough starter", "In DNA,", "HTTP status 404", "The speed of light",
]
LIMIT=3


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
            if line.startswith(b":"):continue
            if not line.startswith(b"data:"):raise ValueError(line)
            line=line[5:]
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


def scratch_checkpoint(source,target):
    """A private inode prevents the registry from touching source metadata."""
    source=Path(source).resolve(strict=True)
    if target.is_symlink() or target.exists():
        raise FileExistsError(target)
    size=source.stat().st_size
    if size<=2<<20:
        # Only the tiny integration fixture can take the portable copy path.
        with source.open("rb") as src, target.open("xb") as dst:
            dst.write(src.read((2<<20)+1))
    elif source.stat().st_dev!=target.parent.stat().st_dev:
        raise ValueError("choose a private TMPDIR on the model's filesystem for a copy-on-write clone")
    elif sys.platform=="darwin":
        clone=ctypes.CDLL(None,use_errno=True).clonefile
        clone.argtypes=[ctypes.c_char_p,ctypes.c_char_p,ctypes.c_uint32]
        clone.restype=ctypes.c_int
        if clone(os.fsencode(source),os.fsencode(target),0):
            err=ctypes.get_errno()
            raise OSError(err,"copy-on-write clone failed, refusing a full checkpoint copy")
    elif sys.platform.startswith("linux"):
        subprocess.run(["cp","--reflink=always","--",source,target],check=True)
    else:
        raise ValueError("no copy-on-write import for this filesystem")
    if target.samefile(source) or target.stat().st_size!=size:
        raise ValueError("incomplete or aliased scratch checkpoint")


@contextmanager
def private_ollama(launch,model,n,threads,sha):
    # Ollama refreshes layer mtimes during import. A hard link to the original
    # would update the operator's file too. Link only to a private clone.
    with tempfile.TemporaryDirectory(prefix="convoy-capacity-") as folder:
        scratch=Path(folder)/"isolated.gguf"
        scratch_checkpoint(model,scratch)
        with launch(scratch,n,threads,sha=sha,store=Path(folder)) as service:
            yield service


def http(cmd,ids,mode,n,sha,counters):
    is_ollama=mode=="ollama"
    if is_ollama:
        from ollama_fd import ollama
        service=private_ollama(ollama,cmd[1],n,int(cmd[2]),sha)
    else:service=server(cmd,n,service=mode=="llama-server",startup=3600)
    with service as (channels,ctrl,p):
        with measure_http(p,counters,is_ollama) as observed:
            start=[]
            gate=threading.Barrier(n,action=lambda:start.append(time.perf_counter_ns()))
            def work(i):
                gate.wait(timeout=120)
                items=[receive(channels[i],mode,task) for task in ids[i::n]]
                return items,time.perf_counter_ns()
            with concurrent.futures.ThreadPoolExecutor(max_workers=n) as pool:
                results=list(pool.map(work,range(n)))
            duration=max(t for _,t in results)-start[0]
        samples=[s for group,_ in results for s in group]
        stats=ctrl.json("/metrics") if mode in ("convoy","interleaved") else {}
        if stats and (stats["completed"]!=len(ids) or stats["accepted_tokens"]!=sum(s["tokens"] for s in samples)):
            raise ValueError("HTTP metrics disagree with completed work")
        stats.update(observed)
    if not is_ollama:stats["peak_rss_bytes"]=p.peak_rss_bytes
    stats.update(completed=len(samples),accepted_tokens=sum(s["tokens"] for s in samples),elapsed_ns=duration)
    return sorted(samples,key=lambda x:x["task"]),stats


def check(samples,ids,expected):
    if sorted(ids)!=[s["task"] for s in samples]:raise ValueError("missing responses")
    for s in samples:
        target=expected[s["task"]]
        if s["ids"] is None and s["text"] is None:raise ValueError("no decoded result")
        keys=["tokens","prefill"]+[k for k in ("ids","text") if s[k] is not None]
        s["matched"]=all(s[k]==target[k] for k in keys)
    return sum(s["matched"] for s in samples)


def validate_reference(samples):
    if [r["task"] for r in samples]!=list(range(len(PROMPTS))):
        raise ValueError("incomplete reference")
    if any(r["tokens"]!=LIMIT or not r["ids"] or len(r["ids"])!=LIMIT or r["prefill"]<=0
           or not isinstance(r["text"],str) for r in samples):
        raise ValueError("invalid greedy reference")


def reference(path,model,sha):
    if path.exists():
        ref=json.loads(path.read_text())
        if ref["model"]!=sha or ref["prompts"]!=PROMPTS or ref["limit"]!=LIMIT:
            raise ValueError("different reference already exists")
        validate_reference(ref["samples"])
        return ref["samples"]
    ids=list(range(len(PROMPTS)))
    # One request at a time. Use the original mmap graph and no re-packing.
    cmd=["build/convoy","engine","--model",model,"--mode","llama","--lanes","1","--ctx","256",
         "--batch","16","--timeout-ms","1800000","--audit"]
    samples,stats=invoke(cmd,ids)
    validate_reference(samples)
    cmd[3]="<capacity.gguf>"
    ref=dict(model=sha,prompts=PROMPTS,limit=LIMIT,samples=samples,metrics=stats,cmd=list(map(str,cmd)))
    with path.open("x") as f:json.dump(ref,f,indent=2)
    return samples


BACKENDS={"engine":("convoy","interleaved","llama-batch"),
          "server":("convoy","interleaved","llama-server","ollama")}
DEFAULTS={"convoy":"8-100-pipe","interleaved":"8-0-pipe",
          "llama-batch":"1-unified","llama-server":"1-unified","ollama":"1"}


def command(scope,mode,n,key,model,uncached):
    if mode not in BACKENDS[scope] or (uncached and mode not in ("convoy","interleaved")):
        raise ValueError("unsupported scope and backend combination")
    cmd=args_for(mode,n,settings(mode,key),model,uncached)
    if mode in ("convoy","interleaved"):
        cmd[cmd.index("--timeout-ms")+1]=1800000
        if scope=="server":cmd[1]="serve"
    elif mode=="llama-server":
        cmd.append("--no-repack")
    elif mode=="llama-batch":
        # The direct runner takes the generation limit as its penultimate
        # positional argument. The normal Cues workload uses a different cap.
        cmd[-2]=LIMIT
    return cmd


def schedule(args,tuning):
    for rep in range(args.repeats):
        for n in args.agents:
            choices=[(s,m) for s in args.scopes for m in args.modes if m in BACKENDS[s]
                     and (not args.uncached or m in ("convoy","interleaved"))]
            random.Random(513+n+rep*29).shuffle(choices)
            for scope,mode in choices:
                key=tuning.get(scope,{}).get(mode,DEFAULTS[mode])
                yield scope,mode,n,rep,str(key)


def validate_trial(row,case,expected,manifest):
    scope,mode,n,rep,key=case
    if [row[k] for k in ("scope","mode","agents","repeat","tuning")]!=list(case):
        raise ValueError("unexpected benchmark order")
    if row["model"]!=manifest["model"] or row["binaries"]!=manifest["binaries"]:
        raise ValueError("model or binaries changed")
    argv=command(scope,mode,n,key,"<capacity.gguf>",manifest["uncached"])
    if row["cmd"]!=list(map(str,argv)) or row["order"]!=list(range(n)):
        raise ValueError("mismatched command or task order")
    stats=row["stats"]
    samples=row["samples"]
    if row["task_count"]!=n or stats["completed"]!=n or stats["accepted_tokens"]!=sum(s["tokens"] for s in samples):
        raise ValueError("wrong task or token count")
    if any(stats.get(k,0) for k in ("failures","rejected","cancelled")):
        raise ValueError("unfinished work")
    prior=[s["matched"] for s in samples]
    count=check(samples,list(range(n)),expected)
    if count!=row["matches"] or prior!=[s["matched"] for s in samples]:
        raise ValueError("invalid recorded matches")
    if mode=="llama-batch" and any(s["ids"] is None for s in samples):
        raise ValueError("missing token IDs")
    if mode!="llama-batch" and any(s["text"] is None for s in samples):
        raise ValueError("missing text")
    if manifest["cue_check"] and count!=n:
        raise ValueError("cue check mismatch")
    if row["tasks_per_hour"]!=count*3600*1e9/stats["elapsed_ns"]:
        raise ValueError("wrong task rate")
    if any(not 0<=s["first_ns"]<=s["elapsed_ns"] for s in samples):
        raise ValueError("invalid response latency")


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("model",type=Path)
    ap.add_argument("--out",type=Path,default=Path("build/runs/capacity"))
    ap.add_argument("--agents",type=int,nargs="+",choices=range(1,17),default=[1,2,4,8,16])
    ap.add_argument("--scopes",nargs="+",choices=["engine","server"],default=["engine","server"])
    ap.add_argument("--modes",nargs="+",choices=list(DEFAULTS),default=list(DEFAULTS))
    ap.add_argument("--tuning",type=Path)
    ap.add_argument("--uncached",action="store_true")
    ap.add_argument("--repeats",type=int,default=1)
    ap.add_argument("--reference-only",action="store_true")
    ap.add_argument("--reserve-gib",type=int,default=2)
    ap.add_argument("--min-free-percent",type=int,default=0,metavar="PERCENT",choices=range(101))
    ap.add_argument("--cue-check",action="store_true",help="small integration test, no capacity claim")
    ap.add_argument("--large-machine",action="store_true",help="enable large-model baselines only on a dedicated benchmark host")
    a=ap.parse_args()
    if not a.model.is_file():
        ap.error("supply a regular local model file")
    if a.model.stat().st_size > 1<<30 and not a.large_machine:
        ap.error("large full-mapping baselines can exhaust RAM, use --large-machine on a dedicated machine")
    if a.cue_check and a.model.stat().st_size!=1525408:
        ap.error("--cue-check requires the pinned 1.5 MB Cues file")
    if a.repeats<1 or a.reserve_gib<1:
        ap.error("positive repeats and disk reserve required")
    if a.min_free_percent and sys.platform!="darwin":
        ap.error("the optional memory guard requires Darwin memory_pressure")
    if any(len(set(items))!=len(items) for items in (a.agents,a.modes,a.scopes)):
        ap.error("duplicate agents, scopes or modes")
    if a.cue_check:
        PROMPTS[:]=[q+":" for q,_ in INPUTS[:16]]
    tuning=json.loads(a.tuning.read_text()) if a.tuning else {}
    cases=list(schedule(a,tuning))
    if not a.reference_only and not cases:
        ap.error("no matching benchmark paths")
    a.out.mkdir(parents=True,exist_ok=True)
    guard(a.out,a.reserve_gib,a.min_free_percent)
    source=a.model.stat()
    sha=digest(a.model)
    if a.cue_check and sha!=MODEL_SHA:
        ap.error("--cue-check requires the pinned Cues model")
    if (a.out/"model.json").exists():
        if sha!=json.loads((a.out/"model.json").read_text())["model"]:
            raise ValueError("unexpected model")
    output=a.out/("nocache.jsonl" if a.uncached else "sweep.jsonl")
    receipt=output.with_suffix(".manifest.json")
    if output.exists() and not receipt.is_file() and not a.reference_only:
        raise ValueError("unversioned results, preserve them and use a new output directory")
    if output.exists() and not (a.out/"reference.json").is_file():
        raise ValueError("missing prior reference")
    guard(a.out,a.reserve_gib,a.min_free_percent)
    oracle=reference(a.out/"reference.json",a.model,sha)
    if a.cue_check:
        for s,(_,answer) in zip(oracle,INPUTS[:16],strict=True):
            if s["text"]!=answer[:LIMIT] or s["ids"]!=list(answer[:LIMIT].encode()):
                raise ValueError("incorrect fixture reference")
    print("one-lane reference",sha,len(oracle),flush=True)
    if a.reference_only:return
    binaries={command(scope,mode,n,key,a.model,a.uncached)[0] for scope,mode,n,_,key in cases}
    if "build/ollama-fd" in binaries:binaries.add("build/llama-server-fd")
    suffix="dylib" if sys.platform=="darwin" else "so"
    binaries.update(("build/convoy",f"build/lib/libconvoy_native.{suffix}",f"build/lib/libconvoy_counters.{suffix}"))
    digests={path:digest(path) for path in sorted(binaries)}
    sources=["capacity","measure","fixtures","wire","sampling","ollama_fd"]
    manifest=dict(model=sha,model_bytes=source.st_size,reference=digest(a.out/"reference.json"),
                  cpu=platform.machine(),system=platform.system(),os_version=platform.release(),
                  mem_bytes=os.sysconf("SC_PAGE_SIZE")*os.sysconf("SC_PHYS_PAGES"),
                  device=os.getenv("CONVOY_DEVICE","disk0" if sys.platform=="darwin" else None),
                  uncached=a.uncached,cue_check=a.cue_check,reserve_gib=a.reserve_gib,
                  min_free_percent=a.min_free_percent,binaries=digests,limit=LIMIT,
                  harness={name:digest(Path(__file__).with_name(name+".py")) for name in sources},
                  plan=[list(c) for c in cases])
    if receipt.exists():
        if json.loads(receipt.read_text())!=manifest:
            raise ValueError("input drift, use a fresh output directory")
    else:
        with receipt.open("x") as out:
            json.dump(manifest,out,indent=2)
            out.write("\n")
    done=0
    if output.exists():
        with output.open() as prior:
            for line in prior:
                if done>=len(cases):
                    raise ValueError("extra trial")
                validate_trial(json.loads(line),cases[done],oracle,manifest)
                done+=1
    if done==len(cases):
        print("all",done,"previous trials verified")
        return
    counters=Counters()
    with output.open("a") as out:
        for case in cases[done:]:
            guard(a.out,a.reserve_gib,a.min_free_percent)
            current=a.model.stat()
            if not os.path.samestat(source,current) or (source.st_size,source.st_mtime_ns)!=(current.st_size,current.st_mtime_ns):
                raise ValueError("checkpoint changed")
            scope,mode,n,rep,key=case
            cmd=command(scope,mode,n,key,a.model,a.uncached)
            ids=list(range(n))
            print("start",scope,mode,n,key,flush=True)
            idle=counters.environment()
            if scope=="engine":
                samples,stats=invoke(cmd,ids,dict(os.environ,CONVOY_NO_REPACK="1"))
            else:
                samples,stats=http(cmd,ids,mode,n,sha,counters)
            matches=check(samples,ids,oracle)
            cmd[cmd.index(a.model)]="<capacity.gguf>"
            row=result(scope,mode,n,key,rep,ids,stats,samples,idle,cmd)
            row.update(model=sha,binaries=digests,matches=matches,task_count=n,
                       tasks_per_hour=matches*3600*1e9/stats["elapsed_ns"])
            validate_trial(row,case,oracle,manifest)
            out.write(json.dumps(row,separators=(",",":"),allow_nan=False)+"\n")
            out.flush()
            os.fsync(out.fileno())
            print("end",scope,mode,n,matches,round(row["tasks_per_hour"],1),flush=True)


if __name__=="__main__":main()
