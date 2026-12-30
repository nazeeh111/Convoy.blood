"""Out-of-core evaluation using distinct prompts on the same GGUF.

For this stress test a task is exact reproduction of a short greedy suffix.
This is deliberately separate from the memorized answer and protocol tests.
"""
from __future__ import annotations
import argparse
import ctypes
import fcntl
import stat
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
import capacity_tuning as auto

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


def invoke(cmd,ids,env=None,*,workload=None):
    native=cmd[0]=="build/llama-batch"
    prompts=[(PROMPTS if workload is None else workload)[i] for i in ids]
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
            if data.get("done_reason")!=("length" if data["eval_count"]==LIMIT else "stop"):
                raise ValueError("inconsistent generation cap")
        samples.append(dict(task=ids[row["id"]-1],text=data.get("response"),ids=data.get("token_ids"),
                            tokens=data.get("eval_count",len(data.get("token_ids",[]))),
                            prefill=data["prompt_eval_count"],first_ns=data["prompt_eval_duration"],
                            elapsed_ns=data["total_duration"]))
    return sorted(samples,key=lambda x:x["task"]),stats


def receive(channel,mode,i,*,workload=None):
    prompt=(PROMPTS if workload is None else workload)[i]
    llama=mode=="llama-server"
    start=time.perf_counter_ns()
    if llama:
        r=channel.start("/completion",dict(prompt=prompt,stream=True,n_predict=LIMIT,
                        temperature=0,cache_prompt=False,return_tokens=True,repeat_penalty=1))
    else:r=channel.start("/api/generate",raw(prompt,True))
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
    if llama:
        n=len(ids)
        # The pinned native endpoint can include the terminal EOS ID.
        if final.get("stop_type")=="eos":
            count=final["timings"]["predicted_n"]-1
            if n==count+1:ids.pop()
            if len(ids)!=count:raise ValueError("unreconciled llama.cpp terminal token")
            n=count
    else:
        n=final["eval_count"]-int(mode=="ollama" and final.get("done_reason")=="stop")
    if not 0<=n<=LIMIT:raise ValueError("invalid emitted token count")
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


def http(cmd,ids,mode,n,sha,counters,*,workload=None):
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
                items=[receive(channels[i],mode,task,workload=workload) for task in ids[i::n]]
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


def validate_reference(samples,*,count=16):
    if [r["task"] for r in samples]!=list(range(count)):
        raise ValueError("incomplete reference")
    if any(not 1<=r["tokens"]<=LIMIT or len(r["ids"])!=r["tokens"] or r["prefill"]<=0
           or not isinstance(r["text"],str) or not r["text"] for r in samples):
        raise ValueError("reference requires at least one emitted token per input")


def reference(path,model,sha,workload=None):
    prompts=PROMPTS if workload is None else workload
    auto.private(path)
    if path.exists():
        ref=json.loads(path.read_text())
        if ref["model"]!=sha or ref["prompts"]!=prompts or ref["limit"]!=LIMIT:
            raise ValueError("different reference already exists")
        validate_reference(ref["samples"],count=len(prompts))
        return ref["samples"]
    ids=list(range(len(prompts)))
    # One request at a time. Use the original mmap graph and no re-packing.
    cmd=["build/convoy","engine","--model",model,"--mode","llama","--lanes","1","--ctx","256",
         "--batch","16","--timeout-ms","1800000","--audit"]
    samples,stats=invoke(cmd,ids,workload=prompts)
    validate_reference(samples,count=len(prompts))
    cmd[3]="<capacity.gguf>"
    ref=dict(model=sha,prompts=prompts,limit=LIMIT,samples=samples,metrics=stats,cmd=list(map(str,cmd)))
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


def validate_trial(row,case,expected,manifest,*,tasks=None):
    scope,mode,n,rep,key=case
    order=list(range(n)) if tasks is None else tasks
    if [row[k] for k in ("scope","mode","agents","repeat","tuning")]!=list(case):
        raise ValueError("unexpected benchmark order")
    if row["model"]!=manifest["model"] or row["binaries"]!=manifest["binaries"]:
        raise ValueError("model or binaries changed")
    argv=command(scope,mode,n,key,"<capacity.gguf>",manifest["uncached"])
    if row["cmd"]!=list(map(str,argv)) or row["order"]!=order:
        raise ValueError("mismatched command or task order")
    stats=row["stats"]
    samples=row["samples"]
    if row["task_count"]!=n or stats["completed"]!=n or stats["accepted_tokens"]!=sum(s["tokens"] for s in samples):
        raise ValueError("wrong task or token count")
    if any(stats.get(k,0) for k in ("failures","rejected","cancelled")):
        raise ValueError("unfinished work")
    prior=[s["matched"] for s in samples]
    count=check(samples,order,expected)
    if count!=row["matches"] or prior!=[s["matched"] for s in samples]:
        raise ValueError("invalid recorded matches")
    if mode=="llama-batch" and any(s["ids"] is None for s in samples):
        raise ValueError("missing token IDs")
    if mode!="llama-batch" and any(s["text"] is None for s in samples):
        raise ValueError("missing text")
    if manifest["cue_check"] and count!=n:
        raise ValueError("cue check mismatch")
    if stats["elapsed_ns"]<=0 or row["tasks_per_hour"]!=count*3600*1e9/stats["elapsed_ns"]:
        raise ValueError("wrong task rate")
    if any(not 0<=s["first_ns"]<=s["elapsed_ns"] or s["elapsed_ns"]<=0 or
           not 0<=s["tokens"]<=LIMIT or s["prefill"]<=0 for s in samples):
        raise ValueError("invalid response latency")


def read_prefix(path,planned,oracle,meta):
    auto.private(path)
    rows=[]
    if not path.exists():return rows
    with path.open() as stream:
        for line in stream:
            if not line.endswith("\n") or len(rows)>=len(planned):
                raise ValueError("truncated or extra trial, preserve the original record")
            case,tasks=planned[len(rows)]
            row=json.loads(line)
            validate_trial(row,case,oracle,meta,tasks=tasks)
            rows.append(row)
    return rows


def immutable(model,source):
    now=model.stat()
    if not os.path.samestat(source,now) or (source.st_size,source.st_mtime_ns)!=(now.st_size,now.st_mtime_ns):
        raise ValueError("checkpoint changed")


def collect(a,source,meta,path,planned,oracle,workload):
    rows=read_prefix(path,planned,oracle,meta)
    if len(rows)==len(planned):
        print("all",len(rows),"previous trials verified")
        return rows
    counters=Counters()
    fd=os.open(path,os.O_CREAT|os.O_WRONLY|os.O_APPEND|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    with os.fdopen(fd,"a") as out:
        target=os.fstat(fd)
        if not stat.S_ISREG(target.st_mode) or target.st_nlink!=1 or not os.path.samestat(path.lstat(),target):
            raise ValueError("choose an unlinked regular measurement file")
        for case,ids in planned[len(rows):]:
            guard(a.out,a.reserve_gib,a.min_free_percent)
            immutable(a.model,source)
            scope,mode,n,rep,key=case
            cmd=command(scope,mode,n,key,a.model,a.uncached)
            print("start",scope,mode,n,key,flush=True)
            idle=counters.environment()
            if scope=="engine":
                samples,stats=invoke(cmd,ids,dict(os.environ,CONVOY_NO_REPACK="1"),workload=workload)
            else:
                samples,stats=http(cmd,ids,mode,n,meta["model"],counters,workload=workload)
            immutable(a.model,source)
            matches=check(samples,ids,oracle)
            cmd[cmd.index(a.model)]="<capacity.gguf>"
            row=result(scope,mode,n,key,rep,ids,stats,samples,idle,cmd)
            row.update(model=meta["model"],binaries=meta["binaries"],matches=matches,task_count=n,
                       tasks_per_hour=matches*3600*1e9/stats["elapsed_ns"])
            validate_trial(row,case,oracle,meta,tasks=ids)
            out.write(json.dumps(row,separators=(",",":"),allow_nan=False)+"\n")
            out.flush()
            os.fsync(out.fileno())
            rows.append(row)
            print("end",scope,mode,n,matches,round(row["tasks_per_hour"],1),flush=True)
    return rows


def calibrate(a,source,base,oracle,pairs):
    paths=auto.paths(a.out,a.uncached)
    for path in paths.values():auto.private(path)
    dev_prompts=auto.prompts(a.cue_check)
    if set(dev_prompts).intersection(PROMPTS):raise ValueError("overlapping calibration prompts")
    if paths["trials"].exists() and not all(paths[k].exists() for k in ("reference","stock","manifest")):
        raise ValueError("incomplete calibration history")
    guard(a.out,a.reserve_gib,a.min_free_percent)
    immutable(a.model,source)
    dev=reference(paths["reference"],a.model,base["model"],dev_prompts)
    if a.cue_check:
        for row,k in zip(dev,auto.CUES,strict=True):
            answer=INPUTS[k][1][:LIMIT]
            if row["text"]!=answer or row["ids"]!=list(answer.encode()):
                raise ValueError("wrong calibration fixture reply")
    raw=oracle+dev
    expected=dict(model=base["model"],binary=base["binaries"]["build/llama-batch"],
                  reference=base["reference"],development=digest(paths["reference"]),
                  ids=[s["ids"] for s in raw],prefill=[s["prefill"] for s in raw])
    # Keep the single-lane stock check out of both timing and calibration.
    if not paths["stock"].exists():
        guard(a.out,a.reserve_gib,a.min_free_percent)
        immutable(a.model,source)
        cmd=command("engine","llama-batch",1,"1-unified",a.model,False)
        ids=list(range(len(raw)))
        observed,_=invoke(cmd,ids,dict(os.environ,CONVOY_NO_REPACK="1"),workload=PROMPTS+dev_prompts)
        if check(observed,ids,raw)!=len(raw):
            raise ValueError("stock llama.cpp disagrees with the one-lane reference")
    auto.saved(paths["stock"],expected)
    maximum=max(a.agents)
    planned=list(auto.plan(pairs,maximum,a.calibration_repeats))
    meta=dict(base,reference=expected["development"],stock=digest(paths["stock"]),
              evaluation=base["reference"],repeats=a.calibration_repeats,
              plan=[[*case,ids] for case,ids in planned])
    auto.saved(paths["manifest"],meta)
    rows=collect(a,source,meta,paths["trials"],planned,dev,dev_prompts)
    choices=auto.select(pairs,maximum,a.calibration_repeats,rows)
    auto.saved(paths["selection"],choices)
    print("frozen selection",json.dumps(choices,sort_keys=True),flush=True)
    return choices,{k:digest(path) for k,path in paths.items()}


def preview(a,cases,pairs):
    # Inspect the directory and metadata only. Do not hash a multi-GB model,
    # create a registry, load a graph or open the requested output path.
    settings=["build/convoy","inspect","--model",a.model,"--lanes",max(a.agents),"--ctx",256,"--slots",8]
    info=json.loads(subprocess.check_output(list(map(str,settings)),timeout=180))
    warm=list(auto.plan(pairs,max(a.agents),a.calibration_repeats)) if a.calibrate else []
    tests=[] if a.reference_only else cases
    counts=([c[2] for c in tests]+[len(ids) for c,ids in warm])
    prompt_count=16+(8+24 if a.calibrate else 0)
    offload={"convoy","interleaved"}
    requests=sum(c[2] for c in tests if c[1] in offload)+sum(c[2] for c,_ in warm if c[1] in offload)
    # No prefetch or holes. A complete logical fetch must have at least
    # one rank. Each prompt and continuation together fit 256 positions.
    max_logical=requests*info["context"]*info["layers"]*info["top_k"]*info["slot_bytes"]
    data=dict(metadata_only=True,architecture=info["architecture"],gguf_bytes=info["file_bytes"],
              expert_bytes=info["expert_bytes"],estimated_total_kv_bytes=info["kv_estimate_bytes"],
              large_machine_required=info["file_bytes"]>1<<30,agents=a.agents,
              calibration_trials=len(warm),evaluation_trials=len(tests),reference_requests=prompt_count,
              calibration_requests=sum(len(ids) for c,ids in warm),
              evaluation_requests=sum(c[2] for c in tests),
              max_emitted_tokens=(prompt_count+sum(counts))*LIMIT,
              offload_requests=requests,offload_logical_payload_upper_bytes=max_logical,
              offline_reference="private graph and independent stock llama.cpp" if a.calibrate else "private graph",
              ollama_imports=sum(c[1]=="ollama" for c in tests)+sum(c[1]=="ollama" for c,ids in warm))
    print(json.dumps(data,indent=2))


def execute(a,cases,pairs):
    guard(a.out,a.reserve_gib,a.min_free_percent)
    source=a.model.stat()
    sha=digest(a.model)
    immutable(a.model,source)
    if a.cue_check and sha!=MODEL_SHA:raise ValueError("--cue-check requires the pinned Cues model")
    if (a.out/"model.json").exists():
        if sha!=json.loads((a.out/"model.json").read_text())["model"]:
            raise ValueError("unexpected model")
    output=a.out/("nocache.jsonl" if a.uncached else "sweep.jsonl")
    receipt=output.with_suffix(".manifest.json")
    for path in (output,receipt,a.out/"reference.json"):auto.private(path)
    if output.exists() and not receipt.is_file() and not a.reference_only:
        raise ValueError("unversioned results, preserve them and use a new output directory")
    if (output.exists() or receipt.exists()) and not (a.out/"reference.json").is_file():
        raise ValueError("missing prior reference")
    previous=json.loads(receipt.read_text()) if receipt.exists() else None
    if previous and not a.reference_only:
        if ("calibration" in previous)!=a.calibrate:raise ValueError("calibration setting differs")
        if a.calibrate:auto.verify(a.out,previous,read_prefix,validate_reference)
    guard(a.out,a.reserve_gib,a.min_free_percent)
    oracle=reference(a.out/"reference.json",a.model,sha)
    immutable(a.model,source)
    if a.cue_check:
        for s,(_,answer) in zip(oracle,INPUTS[:16],strict=True):
            if s["text"]!=answer[:LIMIT] or s["ids"]!=list(answer[:LIMIT].encode()):
                raise ValueError("incorrect fixture reference")
    print("one-lane reference",sha,len(oracle),flush=True)
    if a.reference_only:return
    binaries={command(scope,mode,n,key,a.model,a.uncached)[0] for scope,mode,n,_,key in cases}
    if "build/ollama-fd" in binaries:binaries.add("build/llama-server-fd")
    if a.calibrate:binaries.add("build/llama-batch")
    suffix="dylib" if sys.platform=="darwin" else "so"
    binaries.update(("build/convoy",f"build/lib/libconvoy_native.{suffix}",f"build/lib/libconvoy_counters.{suffix}"))
    digests={path:digest(path) for path in sorted(binaries)}
    sources=["capacity","measure","fixtures","wire","sampling","ollama_fd","capacity_tuning"]
    manifest=dict(model=sha,model_bytes=source.st_size,reference=digest(a.out/"reference.json"),
                  cpu=platform.machine(),system=platform.system(),os_version=platform.release(),
                  mem_bytes=os.sysconf("SC_PAGE_SIZE")*os.sysconf("SC_PHYS_PAGES"),
                  device=os.getenv("CONVOY_DEVICE","disk0" if sys.platform=="darwin" else None),
                  uncached=a.uncached,cue_check=a.cue_check,reserve_gib=a.reserve_gib,
                  min_free_percent=a.min_free_percent,binaries=digests,limit=LIMIT,
                  harness={name:digest(Path(__file__).with_name(name+".py")) for name in sources})
    if a.calibrate:
        if previous:
            selection=auto.paths(a.out,a.uncached)
            initial=json.loads(selection["manifest"].read_text())
            if initial["repeats"]!=a.calibration_repeats or any(previous[k]!=manifest[k] for k in auto.BOUND):
                raise ValueError("changed calibration parameters")
        tuning,proof=calibrate(a,source,manifest,oracle,pairs)
        cases=list(schedule(a,tuning))
        manifest["calibration"]=proof
    manifest["plan"]=[list(c) for c in cases]
    if a.calibrate:auto.verify(a.out,manifest,read_prefix,validate_reference)
    auto.saved(receipt,manifest)
    planned=[(case,list(range(case[2]))) for case in cases]
    collect(a,source,manifest,output,planned,oracle,PROMPTS)
    immutable(a.model,source)


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("model",type=Path)
    ap.add_argument("--out",type=Path,default=Path("build/runs/capacity"))
    ap.add_argument("--agents",type=int,nargs="+",choices=range(1,17),default=[1,2,4,8,16])
    ap.add_argument("--scopes",nargs="+",choices=["engine","server"],default=["engine","server"])
    ap.add_argument("--modes",nargs="+",choices=list(DEFAULTS),default=list(DEFAULTS))
    tune=ap.add_mutually_exclusive_group()
    tune.add_argument("--tuning",type=Path)
    tune.add_argument("--calibrate",action="store_true",help="select per-backend settings on disjoint prompts")
    ap.add_argument("--calibration-repeats",type=int,default=2,choices=range(1,5))
    ap.add_argument("--plan-only",action="store_true",help="inspect metadata and print workload counts without inference")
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
    if a.calibrate and a.reference_only:ap.error("calibration requires measured comparisons")
    if not a.plan_only and a.model.stat().st_size > 1<<30 and not a.large_machine:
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
    pairs={(scope,mode) for scope,mode,*_ in cases}
    if a.plan_only:
        preview(a,cases,pairs)
        return
    if a.out.is_symlink():ap.error("choose an unlinked result directory")
    a.out.mkdir(parents=True,exist_ok=True)
    name=a.out/".capacity.lock"
    auto.private(name)
    fd=os.open(name,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    try:
        current=os.fstat(fd)
        if not stat.S_ISREG(current.st_mode) or current.st_nlink!=1 or not os.path.samestat(current,name.lstat()):
            raise ValueError("invalid output lock")
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        execute(a,cases,pairs)
    finally:os.close(fd)


if __name__=="__main__":main()
