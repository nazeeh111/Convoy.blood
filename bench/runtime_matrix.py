"""Matched GGML and NEON comparisons with one verified temporary checkpoint."""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
from pathlib import Path
import platform
import random
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace

from chat_workload import verify_stats
from fixtures import digest
from measure import Counters,guard
from read_audit import group,verify
import swatch_runs as base
from swatch_runs import ROOT,need

REFERENCE=ROOT/"results/swatch/recall.json"
TUNING=REFERENCE.parent/"performance"
FIELDS=("task","text","tokens","prefill","cached","reported_eval","first_ns","elapsed_ns")
POLICIES={"interleaved":"interleaved","single":"convoy","grouped":"span4"}
UPSTREAM={"llama-batch":"2-unified","llama-server":"1-unified-reuse","ollama":"1"}


def arms(scope):
    local=[policy+suffix for policy in POLICIES for suffix in ("","-neon")]
    return local+(["llama-batch"] if scope=="engine" else ["llama-server","ollama"])


def case_plan(block):
    counts=list(range(1,17))
    random.Random(70244+block*33).shuffle(counts)
    for n in counts:
        order=list(range(32*block,32*(block+1)))
        random.Random(20807+block*31+n).shuffle(order)
        settings=[(scope,arm,n,block,order) for scope in ("engine","server") for arm in arms(scope)]
        random.Random(92617+block*31+n).shuffle(settings)
        yield from settings


def command(case,model=base.LABEL):
    scope,arm,n,block,order=case
    policy=arm.removesuffix("-neon")
    name=POLICIES.get(policy,arm)
    setting=UPSTREAM[arm] if arm in UPSTREAM else base.CONFIGS[name]
    mode,cmd=base.command((scope,name,n,setting,block,order),model)
    if arm.endswith("-neon"):cmd.append("--f32-neon")
    return mode,list(map(str,cmd))


def reference():
    """Recompute the fixed settings from development durations, before any timing."""
    audit=json.loads(REFERENCE.read_text())
    meta=json.loads((TUNING/"manifest.json").read_text())
    need(meta["reference"]==digest(REFERENCE) and meta["model"]==audit["training"]["sha256"],
         "the calibration used a different reference")
    dev,test=base.histories()
    a,b=base.expected_answers(dict(audit,development=meta["development"]))
    _,cal,_=base.read_part(TUNING,True,dev,a)
    need({arm:key for (_,arm),key in base.select(cal).items()}==UPSTREAM,"calibration changed")
    need(b==[case.answer for case in test],"expected the first exact recall checkpoint")
    demand=[sum(len(set(ids)) for ids in r["routes"]) for r in audit["reference"]]
    need(len(test)==128 and sum(demand)==6909,"reference work changed")
    return audit,test,demand


def validate(row,case,cases,demand):
    scope,arm,n,block,order=case
    need([row[k] for k in ("scope","arm","agents","repeat","order")]==list(case),"changed trial plan")
    mode,cmd=command(case)
    need(row["cmd"]==cmd,"unexpected command")
    samples=[dict(zip(FIELDS,values,strict=True)) for values in row["samples"]]
    need(sorted(s["task"] for s in samples)==sorted(order),"missing or repeated input")
    for s in samples:
        answer=cases[s["task"]].answer
        need(s["text"]==answer and s["tokens"]==len(answer)==6 and s["prefill"]==61,"wrong response")
        need(0<s["first_ns"]<=s["elapsed_ns"],"invalid task duration")
    stats=row["stats"]
    need(stats["completed"]==32 and stats["accepted_tokens"]==192 and stats["elapsed_ns"]>0,
         "incomplete block")
    need(stats["peak_rss_bytes"]>0 and not any(stats.get(k,0) for k in ("rejected","cancelled","failures")),
         "unmeasured or failed request")
    need(row["idle"]["duration_ns"]>0,"missing pre-trial observation")
    verify_stats(scope,mode,n,stats,samples,cmd)
    if arm=="ollama":
        need(stats["runner"]=="llamacpp" and stats["version"]=="0.40.22" and stats["rss_processes"]==2,
             "unexpected Ollama runner")
    if arm not in UPSTREAM:
        s=stats
        neon=arm.endswith("-neon")
        limit=4 if arm.startswith("grouped") else 1
        need(s["f32_neon"]==neon and bool(s["neon_vectors"])==neon and
             0<=s["neon_vectors"]<=3*s["rank_outputs"] and s["neon_vectors"]%3==0,"kernel mismatch")
        need(s["dispatches"]==s["hits"]+s["fetches"] and
             s["dispatches"]+s["additional_lanes"]==sum(demand[i] for i in order),"missing private work")
        need(s["cache_bytes"]==4*49152 and s["fetches"]*49152==s["expert_bytes"] and
             0<s["widest_read"]<=limit and s["read_batches"]+s["merged_fetches"]==s["fetches"] and
             3*s["read_batches"]<=s["pread_calls"] and s["max_dispatches_per_turn"]<=2*limit,
             "broken I/O accounting")
        if n==1 or mode=="interleaved":
            need(s["additional_lanes"]==s["decode_shared_reads"]==0,"sharing in negative control")
        if limit==1:need(s["eviction_assists"]==s["merged_fetches"]==0,"unexpected assistance")
    return dict(row,mode=mode,tuning=arm,samples=samples,tasks_per_hour=3.6e12*32/stats["elapsed_ns"])


def trial(case,cases,model,sha,store,counters):
    scope,arm,n,block,order=case
    mode,cmd=command(case,model)
    before=counters.environment()
    if scope=="engine":samples,stats=base.engine(mode,cmd,order,cases)
    else:
        # Ollama's adapter expects a numeric thread count.
        if mode=="ollama":cmd[2]=int(cmd[2])
        samples,stats=base.http(mode,cmd,n,order,cases,counters,model,sha,store)
    return dict(scope=scope,arm=arm,agents=n,repeat=block,order=order,cmd=command(case)[1],
                stats=stats,idle=before,samples=[[s[k] for k in FIELDS] for s in samples])


def inputs(audit):
    return dict(reference=digest(REFERENCE),model=audit["training"]["sha256"],inputs=audit["inputs"],
                tuning=digest(TUNING/"tuning.jsonl"),fields=list(FIELDS),upstream=UPSTREAM,
                arms={s:arms(s) for s in ("engine","server")})


def meta(audit,options):
    opts=SimpleNamespace(record=REFERENCE,reserve_gib=options.reserve_gib,
                         min_free_percent=options.min_free_percent)
    host=base.build_meta(opts,audit,[])
    del host["development"]
    host.update(inputs(audit))
    for name in ("bench/runtime_matrix.py","native/f32_neon.hpp","bench/read_audit.py","tests/parity.py"):
        host["sources"][name]=digest(ROOT/name)
    return host


def safe(path):
    if path.is_symlink():raise ValueError("linked measurement path")
    if path.exists():
        s=path.stat()
        need(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and s.st_size<8*2**20,
             "expected a private regular measurement file")


def records(folder,cases,demand,*,complete):
    parts=[]
    gap=False
    for block in range(4):
        path=folder/f"block{block+1}.jsonl"
        safe(path)
        plan=list(case_plan(block))
        text=path.read_text() if path.exists() else ""
        need(not text or text.endswith("\n"),"truncated measurement, preserve it and choose a new directory")
        lines=text.splitlines()
        need(not (gap and lines) and len(lines)<=len(plan),"invalid saved prefix")
        rows=[validate(json.loads(line),case,cases,demand) for line,case in zip(lines,plan)]
        if len(rows)<len(plan):gap=True
        parts.append((path,plan,rows))
    need(not (complete and gap),"timing series incomplete")
    return parts


@contextlib.contextmanager
def lock_manifest(path,expected):
    safe(path)
    if not path.exists():
        need(not any(path.parent.iterdir()),"new run needs an empty directory")
        with path.open("x") as f:
            json.dump(expected,f,indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
    with path.open("r+") as f:
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        need(json.load(f)==expected,"changed host, build, data, configuration or script")
        yield


@contextlib.contextmanager
def append_part(path):
    safe(path)
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_APPEND|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    with os.fdopen(fd,"a") as out:
        s=os.fstat(fd)
        need(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and os.path.samestat(path.lstat(),s),
             "output must be a private regular file")
        yield out


def verify_parity(proof,manifest):
    for k in ("model","reference","binaries"):
        need(proof[k]==manifest[k],"parity receipt belongs to different inputs")
    policies={a for a in arms("engine") if a not in UPSTREAM}
    need(set(proof["policies"])==policies,"missing policy check")
    for arm,row in proof["policies"].items():
        s=row["metrics"]
        need(s["completed"]==128 and s["rank_outputs"]==36096 and s["accepted_tokens"]==768 and
             s["dispatches"]+s["additional_lanes"]==6909 and s["max_turn_gap"]<=16,
             "incomplete router check")
        need(row["shared"]==s["decode_shared_reads"] and row["diverged"]<=row["shared"] and
             (row["shared"]==0 if arm.startswith("interleaved") else row["diverged"]>0),
             "unexpected joint work")
        need(bool(s["neon_vectors"])==arm.endswith("-neon") and 0<=s["neon_vectors"]<=108288,
             "unexpected projection count")
        need(s["completed"]==row["matching_outputs"] and row["matching_routes"]==s["rank_outputs"],
             "independent execution mismatch")


def precheck(folder,manifest,model,cases,truth,options):
    from parity import invoke
    payload=[json.dumps(dict(model="convoy",prompt=q.render(),raw=True,stream=False,
              options=dict(temperature=0,repeat_penalty=1,num_predict=base.LIMIT))) for q in cases]
    proof={k:manifest[k] for k in ("model","reference","binaries")}
    proof["policies"]={}
    counters=("completed","accepted_tokens","rank_outputs","dispatches","additional_lanes","max_turn_gap",
              "neon_vectors","fetches","read_batches","decode_misses","decode_shared_reads")
    for arm in arms("engine"):
        if arm in UPSTREAM:continue
        guard(folder,options.reserve_gib,options.min_free_percent)
        mode,cmd=command(("engine",arm,16,0,[]),model)
        records,stats=invoke([*cmd,"--audit"],payload)
        bodies=[]
        exact=ranks=0
        for case,reference,entry in zip(cases,truth,records,strict=True):
            body=entry["body"]
            need(entry["status"]==200 and body["done"] and body["done_reason"]=="stop" and
                 body["response"]==case.answer and body["eval_count"]==6,"wrong untimed output")
            need(all(body[k]==v for k,v in reference.items()),"changed ordered route or token ID")
            bodies.append(body)
            exact+=1
            ranks+=sum(map(len,body["routes"]))
        evidence=verify(truth,stats,group(bodies),lanes=16,layers=3,experts=8,top=2,batch=64,
                        span=4 if arm.startswith("grouped") else 1)
        proof["policies"][arm]=dict(matching_outputs=exact,matching_routes=ranks,**evidence,
                                    metrics={k:stats[k] for k in counters})
        print("untimed",arm,exact,ranks,stats["neon_vectors"],flush=True)
    verify_parity(proof,manifest)
    path=folder/"parity.json"
    safe(path)
    if not path.exists():
        with path.open("x") as f:
            json.dump(proof,f,indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())


def run(options):
    folder=options.folder
    need(not folder.is_symlink() and platform.system()=="Darwin" and platform.machine()=="arm64",
         "use a regular run directory on Apple Silicon")
    folder.mkdir(exist_ok=True,parents=True)
    guard(folder,options.reserve_gib,options.min_free_percent)
    audit,cases,demand=reference()
    manifest=meta(audit,options)
    with lock_manifest(folder/"manifest.json",manifest):
        parts=records(folder,cases,demand,complete=False)
        done=sum(len(rows) for _,_,rows in parts)
        total=sum(len(plan) for _,plan,_ in parts)
        print(done,total,"recorded trials verified",flush=True)
        receipt=folder/"parity.json"
        safe(receipt)
        if done or receipt.exists():verify_parity(json.loads(receipt.read_text()),manifest)
        if done==total:return
        guard(Path(tempfile.gettempdir()),options.reserve_gib,options.min_free_percent)
        sys.path.insert(0,str(ROOT/"tools"))
        sys.path.insert(0,str(ROOT/"tests"))
        from train_swatch import train
        from prompt_reference import independent
        with tempfile.TemporaryDirectory(prefix="convoy-runtime-") as tmp:
            model=Path(tmp)/"swatch.gguf"
            trained=train(model,options.reserve_gib,options.min_free_percent)
            need(trained["sha256"]==manifest["model"],"different weights")
            print("regenerated",trained["sha256"],flush=True)
            guard(folder,options.reserve_gib,options.min_free_percent)
            truth=independent(model,[c.render() for c in cases],64,base.LIMIT,256)
            need(truth==audit["reference"],"independent routes changed")
            probe=json.loads(subprocess.check_output([ROOT/"build/convoy","inspect","--model",model,
                "--lanes","16","--ctx","256","--batch","64","--slots","4","--f32-neon"],text=True))
            need(probe["within_limits"] and probe["f32_neon"] and probe["cache_bytes"]==196608,"wrong runtime")
            precheck(folder,manifest,model,cases,truth,options)
            print("verified 128 histories and routes before timing",flush=True)
            counters=Counters()
            for path,plan,rows in parts:
                if len(rows)==len(plan):continue
                with append_part(path) as out:
                    for case in plan[len(rows):]:
                        guard(folder,options.reserve_gib,options.min_free_percent)
                        row=trial(case,cases,model,manifest["model"],Path(tmp)/"ollama",counters)
                        checked=validate(row,case,cases,demand)
                        out.write(json.dumps(row,separators=(",",":"),allow_nan=False)+"\n")
                        out.flush()
                        os.fsync(out.fileno())
                        done+=1
                        print(done,total,*case[:4],round(checked["tasks_per_hour"]),flush=True)
            need(digest(model)==manifest["model"] and meta(audit,options)==manifest,"changed inputs")
        need(not Path(tmp).exists(),"scratch cleanup failed")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("--reserve-gib",default=40,type=int)
    p.add_argument("--min-free-percent",default=16,type=int)
    a=p.parse_args()
    if a.reserve_gib<1 or not 0<=a.min_free_percent<=100:p.error("invalid resource guard")
    run(a)
