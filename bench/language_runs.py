"""Timed raw generation on one frozen natural-text MoE. No prompts in logs."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
import json
from math import prod
import os
from pathlib import Path
import platform
import random
import subprocess
import sys
import tempfile
import threading
import time

from fixtures import digest
from language_audit import FLAGS,identity,request,runtime
from measure import Counters,args_for,guard,settings
from ollama_fd import ollama
from runtime_matrix import append_part,lock_manifest,safe
from sampling import measure_http
from shakespeare import ROOT,LIMIT,PROMPT,corpus,decode,fingerprint,need,sha
from swatch_runs import CAL
from wire import server

ARMS={"engine":("interleaved","single","grouped","llama-batch"),
      "server":("interleaved","single","grouped","llama-server","ollama")}
CONFIG={"interleaved":"4-0-sync-b64","single":"4-0-sync-b64","grouped":"4-0-sync-span-b64"}
FIELDS=("task","text_sha256","tokens","prefill","cached","first_ns","elapsed_ns")
LABEL="generated/shakespeare.gguf"


def plan(cal,chosen=None):
    for repeat in range(2 if cal else 4):
        counts=[1,8] if cal else list(range(1,17))
        random.Random(27114+repeat).shuffle(counts)
        for n in counts:
            order=list(range(8)) if cal else list(range(repeat*16,repeat*16+16))
            random.Random(78415+repeat*137+n).shuffle(order)
            cases=[]
            for scope,arms in ARMS.items():
                for arm in arms:
                    choices=CAL.get((scope,arm),()) if cal else (
                        CONFIG[arm] if arm in CONFIG else chosen[scope,arm],)
                    cases.extend((scope,arm,n,key,repeat,order) for key in choices)
            random.Random(95351+repeat*101+n).shuffle(cases)
            yield from cases


def winner(rows,omit=None):
    selected={}
    for (scope,arm),keys in CAL.items():
        bucket={k:{} for k in keys}
        for row in rows:
            if (row["scope"],row["arm"])!=(scope,arm):continue
            block=row["agents"],row["repeat"]
            data=bucket[row["tuning"]]
            need(block not in data,"duplicate calibration block")
            data[block]=Fraction(row["matches"],row["stats"]["elapsed_ns"])
        need(all(set(blocks)=={(1,0),(1,1),(8,0),(8,1)} for blocks in bucket.values()),
             "calibration is incomplete")
        def score(k):return prod(value for block,value in bucket[k].items() if block!=omit)
        selected[scope,arm]=max(keys,key=score)
    return selected


def command(case,model=LABEL):
    scope,arm,n,key,_,_=case
    name=FLAGS[arm][1] if arm in CONFIG else arm
    cmd=args_for(name,n,settings(name,key),str(model),False)
    if name=="llama-batch":
        cmd[-2]=LIMIT
        cmd.append("--hex-prompts")
    elif name=="llama-server":
        need(key.endswith("-reuse"),"cache policy drift")
        cmd[cmd.index("--no-cache-prompt")]="--cache-prompt"
    elif arm in CONFIG and scope=="server":cmd[1]="serve"
    return list(map(str,cmd))


def sample(task,value,count,prompt,cached,first,elapsed):
    # The only join token is zz. Use the implementation's reported count
    # even if two byte tokens spell the same text as that one merged ID.
    return [task,sha(value.encode("utf8")),count,prompt,cached,first,elapsed]


def engine(cmd,arm,order,windows):
    batch=arm=="llama-batch"
    messages=[windows[i].prefix.encode().hex() if batch else json.dumps(request(windows[i],False)) for i in order]
    p=subprocess.run(cmd,input="\n".join(messages)+"\n",text=True,capture_output=True,timeout=3600)
    need(p.returncode==0,"engine failed")
    stats=json.loads(p.stderr.splitlines()[-1])
    samples=[]
    for line in p.stdout.splitlines():
        row=json.loads(line)
        need(1<=row["id"]<=len(order),"invalid task ID")
        i=order[row["id"]-1]
        if batch:
            q=row
            value=decode(q["token_ids"])
            count=len(q["token_ids"])
        else:
            q=row["body"]
            need(row["status"]==200 and q["done"] and q["done_reason"]=="length","missing generation cap")
            value=q["response"]
            count=q["eval_count"]
        samples.append(sample(i,value,count,q["prompt_eval_count"],0,q["prompt_eval_duration"],q["total_duration"]))
    return stats,samples


def streamed(channel,arm,i,item):
    start=time.perf_counter_ns()
    raw=arm=="llama-server"
    if raw:
        req=dict(prompt=item.prefix,stream=True,n_predict=LIMIT,temperature=0,repeat_penalty=1,
                 cache_prompt=True,return_tokens=True)
        response=channel.start("/completion",req)
    else:response=channel.start("/api/generate",request(item,True))
    need(response.status==200,"request failed")
    chunks=[]
    tokens=[]
    first=final=None
    for line in response:
        if not line.strip() or (raw and line.startswith(b":")):continue
        if raw:
            need(line.startswith(b"data:"),"bad SSE framing")
            line=line[5:]
        event=json.loads(line)
        need(final is None and "error" not in event,"stream failure or late data")
        piece=event["content" if raw else "response"]
        if piece and first is None:first=time.perf_counter_ns()
        chunks.append(piece)
        if raw:tokens.extend(event["tokens"])
        if event["stop" if raw else "done"]:final=event
    end=time.perf_counter_ns()
    need(first and final,"missing terminal stream event")
    text="".join(chunks)
    if raw:
        timing=final["timings"]
        count=len(tokens)
        prompt=final["tokens_evaluated"]
        cached=timing["cache_n"]
        need(count==final["tokens_predicted"]==timing["predicted_n"] and prompt==timing["prompt_n"]+cached,
             "unreconciled upstream token counts")
        need(final["stop_type"]=="limit" and not final["truncated"] and decode(tokens)==text,
             "inconsistent llama.cpp stream")
    else:
        need(final["done_reason"]=="length","unexpected end")
        count=final["eval_count"]
        prompt=final["prompt_eval_count"]
        cached=final["prompt_eval_cached_count"] if arm=="ollama" else 0
    return sample(i,text,count,prompt,cached,first-start,end-start)


def http(cmd,arm,order,windows,model,sha256,store,n,counters):
    runner=arm=="ollama"
    service=(ollama(model,n,int(cmd[2]),sha256,store) if runner else
             server(cmd,n,service=arm=="llama-server",startup=1800))
    with service as (clients,control,p):
        with measure_http(p,counters,runner) as observations:
            rest=iter(order[n:])
            mutex=threading.Lock()
            start=0
            def begin():
                nonlocal start
                start=time.perf_counter_ns()
            gate=threading.Barrier(n,action=begin)
            def run(lane):
                result=[]
                task=order[lane]
                gate.wait(timeout=240)
                while task is not None:
                    result.append(streamed(clients[lane],arm,task,windows[task]))
                    with mutex:task=next(rest,None)
                return result,time.perf_counter_ns()
            with ThreadPoolExecutor(max_workers=n) as pool:
                completed=list(pool.map(run,range(n)))
            elapsed=max(t for _,t in completed)-start
            samples=[q for block,t in completed for q in block]
        stats=control.json("/metrics") if arm in CONFIG else {}
        if stats:
            need(stats["completed"]==len(order) and stats["accepted_tokens"]==LIMIT*len(order),
                 "client and runtime disagree")
        stats.update(observations)
        stats.update(completed=len(order),accepted_tokens=sum(v[2] for v in samples),elapsed_ns=elapsed)
    if not runner:stats["peak_rss_bytes"]=p.peak_rss_bytes
    return stats,samples


def validate(row,case,ref):
    scope,arm,n,key,repeat,order=case
    need([row[k] for k in ("scope","arm","agents","tuning","repeat","order")]==list(case),"different schedule")
    need(row["cmd"]==command(case),"changed command")
    observations=[dict(zip(FIELDS,v,strict=True)) for v in row["samples"]]
    need(sorted(v["task"] for v in observations)==sorted(order),"missing or duplicate answer")
    matches=0
    for x in observations:
        q=ref[x["task"]]
        need(all(type(x[k]) is int for k in ("task","tokens","prefill","cached","first_ns","elapsed_ns")),
             "invalid request counters")
        need(x["tokens"]==len(q["token_ids"])==LIMIT and x["prefill"]==q["prompt_eval_count"]==PROMPT,
             "different token work")
        need(0<=x["cached"]<PROMPT and (arm in ("ollama","llama-server") or x["cached"]==0),"unexpected KV use")
        need(0<x["first_ns"]<=x["elapsed_ns"] and len(bytes.fromhex(x["text_sha256"]))==32,
             "invalid duration or digest")
        # Every backend reached the length cap, so the reported count covers
        # exactly the accepted output IDs. No stop token needs subtracting.
        x["reported_eval"]=x["tokens"]
        matches+=int(x["text_sha256"]==sha(decode(q["token_ids"]).encode()))
    s=row["stats"]
    need(row["matches"]==matches and s["completed"]==len(order) and s["elapsed_ns"]>0 and
         s["accepted_tokens"]==LIMIT*len(order) and s["peak_rss_bytes"]>0,"different score or missing metrics")
    need(row["idle"]["duration_ns"]>0,"no background sample")
    if arm in CONFIG:
        limit=4 if arm=="grouped" else 1
        need(not any(s[k] for k in ("active_requests","pending_ranks","rejected","cancelled","failures","parked_requests")),
             "unfinished offload work")
        need(s["turn_gap_limit"]==n and 0<s["max_turn_gap"]<=n and 0<s["peak_active_requests"]<=n and
             s["max_decoders_on_miss"]<=s["max_lanes_on_miss"]<=s["peak_active_requests"],"service mismatch")
        decoded=6*(LIMIT-1)
        need(s["rank_outputs"]==(4*PROMPT+2+decoded)*len(order) and s["decode_rank_outputs"]==decoded*len(order)
             and s["cache_bytes"]==196608 and s["expert_bytes"]==s["fetches"]*49152 and
             s["dispatches"]==s["hits"]+s["fetches"] and not s["f32_neon"] and s["neon_vectors"]==0 and
             0<s["widest_read"]<=limit and s["read_batches"]+s["merged_fetches"]==s["fetches"] and
             3*s["read_batches"]<=s["pread_calls"],"work counter mismatch")
        if n==1 or arm=="interleaved":
            need(s["additional_lanes"]==s["decode_shared_reads"]==0,"shared execution in a private control")
        if limit==1:need(s["eviction_assists"]==s["merged_fetches"]==0,"grouping in single-key control")
    if arm=="ollama":
        need(s["rss_processes"]==2 and s["runner"]=="llamacpp" and s["version"]=="0.40.22","wrong runner")
    return dict(row,mode="convoy" if arm in ("single","grouped") else arm,samples=observations,
                tasks_per_hour=s["completed"]*3.6e12/s["elapsed_ns"])


def manifest(options,ref):
    suffix=".dylib" if sys.platform=="darwin" else ".so"
    files=["build/lib/libconvoy_counters"+suffix,"build/llama-server-fd","build/ollama-fd"]
    binaries=runtime()
    need(binaries==ref["binaries"],"run the audit with these binaries first")
    binaries.update({k:digest(ROOT/k) for k in files})
    scripts=["measure","language_runs","language_audit","shakespeare","runtime_matrix","swatch_runs",
             "sampling","wire","ollama_fd","read_audit","fixtures"]
    return dict(model=ref["model"],reference=digest(options.reference),inputs=ref["inputs"],fields=list(FIELDS),
                binaries=binaries,sources={k:digest(ROOT/"bench"/(k+".py")) for k in scripts},
                cpu=platform.machine(),system=platform.system(),os_version=platform.release(),
                mem_bytes=os.sysconf("SC_PAGE_SIZE")*os.sysconf("SC_PHYS_PAGES"),
                device=os.getenv("CONVOY_DEVICE","disk0" if sys.platform=="darwin" else None),
                reserve_gib=options.reserve_gib,min_free_percent=options.min_free_percent)


def read(folder,tuning,ref,chosen=None,complete=True):
    dest=folder/("tuning.jsonl" if tuning else "trials.jsonl")
    safe(dest)
    raw=dest.read_text() if dest.exists() else ""
    need(not raw or raw.endswith("\n"),"truncated record")
    lines=raw.splitlines()
    grid=list(plan(tuning,chosen))
    need(len(lines)<=len(grid) and (not complete or len(lines)==len(grid)),"incomplete plan")
    rows=[validate(json.loads(line),case,ref) for line,case in zip(lines,grid)]
    return dest,grid,rows


def checked_file(path,expected,content_hash,*,after_import=False):
    """Only the private Ollama registry may refresh a linked blob's timestamp."""
    current=path.lstat()
    need(not path.is_symlink() and os.path.samestat(expected,current) and
         current.st_size==expected.st_size and
         (current.st_mtime_ns==expected.st_mtime_ns or (after_import and current.st_nlink>=2)),
         "changed checkpoint identity, length or timestamp")
    need(digest(path)==content_hash,"changed checkpoint bytes")
    end=path.lstat()
    need(os.path.samestat(current,end) and current.st_size==end.st_size and
         current.st_mtime_ns==end.st_mtime_ns,"checkpoint changed during verification")
    return end


def execute(options,store,meta,tuning,windows,ref,chosen=None):
    path,grid,rows=read(options.folder,tuning,ref,chosen,complete=False)
    if len(rows)==len(grid):
        print("verified",len(rows),"previous trials",flush=True)
        return rows
    counters=Counters()
    model=options.model
    expected=model.stat()
    with append_part(path) as out:
        for number,case in enumerate(grid[len(rows):],len(rows)+1):
            guard(options.folder,options.reserve_gib,options.min_free_percent)
            expected=checked_file(model,expected,meta["model"])
            scope,arm,n,key,rep,order=case
            cmd=command(case,model)
            background=counters.environment()
            if scope=="engine":stats,samples=engine(cmd,arm,order,windows)
            else:stats,samples=http(cmd,arm,order,windows,model,meta["model"],store,n,counters)
            # Outside the timer. v0.40.22 refreshes a blob with os.Chtimes
            # on import. Never accept a replacement or any byte change.
            expected=checked_file(model,expected,meta["model"],after_import=arm=="ollama")
            count=sum(v[1]==sha(decode(ref[v[0]]["token_ids"]).encode()) for v in samples)
            row=dict(scope=scope,arm=arm,agents=n,tuning=key,repeat=rep,order=order,cmd=command(case),
                     matches=count,stats=stats,idle=background,samples=samples)
            validate(row,case,ref)
            out.write(json.dumps(row,separators=(",",":"),allow_nan=False)+"\n")
            out.flush()
            os.fsync(out.fileno())
            rows.append(row)
            print(number,len(grid),scope,arm,n,key,rep,count,round(3.6e12*count/stats["elapsed_ns"]),flush=True)
    return rows


def run(options):
    target=options.folder
    need(not target.is_symlink() and not options.model.is_symlink(),"refuse linked model or result directory")
    target.mkdir(exist_ok=True,parents=True)
    guard(target,options.reserve_gib,options.min_free_percent)
    guard(Path(tempfile.gettempdir()),options.reserve_gib,options.min_free_percent)
    info,parts=identity(options.model,corpus(options.corpus))
    ref=json.loads(options.reference.read_text())
    need(ref["model"]==info["model"] and ref["training"]==digest(options.model.parent/"model.json"),
         "reference belongs to another model")
    need(ref["inputs"]==fingerprint(info["inputs"]),"reference data changed")
    for name,size in (("dev",8),("test",64)):
        routes=ref[name]["routes"]
        need(len(routes)==size and fingerprint(routes)==ref[name]["fingerprint"],"reference changed")
    meta=manifest(options,ref)
    with lock_manifest(target/"manifest.json",meta):
        need((target/"tuning.jsonl").exists() or not (target/"trials.jsonl").exists(),
             "measurements without tuning")
        with tempfile.TemporaryDirectory(prefix="convoy-language-") as temp:
            # The registry receives a private copy of this tiny model only.
            # Keep its links and metadata separate from the training output.
            path=Path(temp)/"input.gguf"
            with options.model.open("rb") as inp,path.open("xb") as out:
                content=inp.read(1600001)
                need(len(content)==info["model_bytes"] and sha(content)==info["model"],"input changed")
                out.write(content)
            need(path.stat().st_size==info["model_bytes"] and digest(path)==info["model"],"invalid private copy")
            local=argparse.Namespace(**vars(options))
            local.model=path
            store=Path(temp)/"registry"
            tuning=execute(local,store,meta,True,parts["dev"][:8],ref["dev"]["routes"])
            selected=winner(tuning)
            execute(local,store,meta,False,parts["test"],ref["test"]["routes"],selected)
            need(digest(path)==digest(options.model)==info["model"] and manifest(options,ref)==meta,"drift")
        need(not Path(temp).exists(),"registry cleanup failure")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("model",type=Path)
    p.add_argument("reference",type=Path)
    p.add_argument("folder",type=Path)
    p.add_argument("--corpus",type=Path)
    p.add_argument("--reserve-gib",type=int,default=40)
    p.add_argument("--min-free-percent",type=int,default=16 if sys.platform=="darwin" else 0)
    a=p.parse_args()
    if a.reserve_gib<1 or not 0<=a.min_free_percent<=100 or (sys.platform!="darwin" and a.min_free_percent):
        p.error("invalid resource settings")
    run(a)
