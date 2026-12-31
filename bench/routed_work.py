"""Compare the compiled Blood scheduler on the pinned prompt and decoder traces.

No GGUF, user content, measured throughput or physical I/O. All clocks are
synthetic. No trace is downloaded. The test host verifies every destination.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tests"))
import checkpoint
import prompt_replay as host
from blood_trace import test_engine
from fixtures import digest
from measure import guard
from policy_model import policies
from pressure import require
from replay import INPUTS
from trace_inputs import traces

ARMS = policies(4,100,True,True)
PROFILES = ("startup","payload","rotating","warm")
MODELS = {"olmoe":(36,16), "granite":(12,12)}
DRIVERS = ("bench/policy_model.py","bench/trace_inputs.py","bench/trace_host.cpp","bench/routed_work.py",
           "bench/checkpoint.py","bench/blood_trace.py","bench/sweep_replay.py",
           "tests/prompt_replay.py","tests/ragged.py")


def plan(suite):
    if suite == "whole":
        for name,(count,lanes) in MODELS.items():
            for offset in range(0,count,lanes):
                yield name,lanes,offset,"startup","adaptive"
    elif suite == "starts":
        for price in PROFILES:
            for name,(count,lanes) in MODELS.items():
                for offset in range(0,count,lanes):
                    for arm in ARMS:
                        yield name,lanes,offset,price,arm
    elif suite == "levels":
        for name,(_,maximum) in MODELS.items():
            for lanes in range(1, maximum+1):
                for arm in ("deadline-4-0","stall-only","adaptive"):
                    yield name,lanes,0,"startup",arm
    else:
        raise ValueError("unknown cohort")


def cohort(data,n,start):
    tasks,layers,experts=data
    group=tasks[start:start+n]
    return group+[[] for _ in range(n-len(group))],layers,experts


def fingerprint(data,n,offset):
    group,layers,experts=cohort(data,n,offset)
    packet=host.packet(group,layers,experts,"warm")
    return dict(trace=hashlib.sha256(packet).hexdigest(), tasks=sum(map(bool,group)),
                positions=[sum(len(v) for v in seq)//(8*layers) for seq in group],
                prompt=[len(seq[0])//8 if seq else 0 for seq in group])


def validate(row, case, meta=None):
    name,n,offset,price,policy=case
    require(tuple(row[k] for k in ("model","lanes","offset","profile","policy"))==case, "different case")
    require(all(len(bytes.fromhex(row[k]))==32 for k in ("trace","events")), "invalid digest")
    if meta is not None:
        require(all(row[k]==v for k,v in meta.items()), "different routes")
    lengths, pre = row["positions"], row["prompt"]
    layers = 16 if name=="olmoe" else 24
    require(len(lengths)==len(pre)==len(row["first"])==len(row["finish"])==n and
            row["tasks"]==min(n,MODELS[name][0]-offset), "missing positions")
    starts=[]
    for i,(steps,prompt,a,b) in enumerate(zip(lengths,pre,row["first"],row["finish"],strict=True)):
        if i>=row["tasks"]:
            require(not (steps or prompt or a or b),"vacant seat acquired work")
            continue
        require(1<=prompt<=64 and 1<=steps-prompt<=127 and 0<a<=b,"unbalanced sequence or clock")
        starts.append((i*5%layers)*(300000+5800*8)+b)
    require(max(starts)==row["elapsed"]==row["read_ns"]+row["wait_ns"]+row["idle_ns"]+5000*row["ranks"],
            "unbalanced clock")
    require(row["ranks"]==sum(lengths)*layers*8 and 1<=row["gap"]<=n, "work or scheduler bound violated")
    shared=row["shared"]
    require(0<row["batches"]<=row["loads"]<=ARMS[policy]["width"]*row["batches"] and
            0<=shared["all_shared"]<=row["loads"] and 0<=shared["single_repeat"]<=row["loads"]-shared["all_shared"]
            and 0<=row["hits"]<=row["ranks"]-row["loads"]-shared["all_shared"]-shared["single_repeat"],
            "inconsistent load counts")
    require(0<=row["wait_ns"]<=row["waits"]*ARMS[policy]["window"]*1000 and
            0<=row["immediate"]<=row["loads"]-row["batches"] and
            (policy=="adaptive" or row["immediate"]==0), "inconsistent wait or grouping counters")
    counts = [shared[k] for k in ("prompt_shared","decoder_shared","mixed")]
    require(min(counts)>=0 and max(counts)<=shared["all_shared"]<=sum(counts) and
            shared["all_shared"]<=row["ranks"]-row["loads"] and shared["largest"]<=64*n and
            (n>1 or not shared["all_shared"]), "impossible sharing")
    require(row["records"]>=row["ranks"]+row["batches"]+row["hits"]+row["loads"]+
            layers*sum(1+s-p for s,p in zip(lengths,pre) if s),"missing ordered events")


def identity(suite,exe):
    return dict(schema=1, suite=suite, controller=digest(exe), sources={name:digest(ROOT/name) for name in DRIVERS},
                inputs={k:v[1] for k,v in INPUTS.items()},slots=8,window_us=100)


def collect(o):
    require(o.out.parent.is_dir() and not o.out.exists() and not o.out.is_symlink(),"choose a new output file")
    guard(o.out.parent,o.reserve_gib,o.min_free_percent)
    cases=list(plan(o.suite))
    inputs={m:traces(o.routes,m,None if o.suite=="whole" else 4) for m in MODELS}
    refs={(m,n,j):fingerprint(inputs[m],n,j) for m,n,j in {c[:3] for c in cases}}
    for (m,n,j),ref in refs.items():
        group,layers,_=cohort(inputs[m],n,j)
        assert sum(ref["positions"])*layers*8==sum(len(keys) for seq in group for keys in seq)
        assert all((a-b==4 if o.suite!="whole" else 1<=a-b<=127) for a,b in
                   zip(ref["positions"],ref["prompt"]) if a)
    def check(i,row):
        require(i<len(cases),"too many runs")
        validate(row,cases[i],refs[cases[i][:3]])
    with test_engine(o) as runtime:
        head=identity(o.suite,runtime[0])
        with checkpoint.resume(o.out,head,check) as (rows,append):
            for i in range(len(rows),len(cases)):
                name,n,offset,price,policy=cases[i]
                guard(o.out.parent,o.reserve_gib,o.min_free_percent)
                wave,layers,experts=cohort(inputs[name],n,offset)
                summary={}
                host.check(wave,layers,experts,8,price,ARMS[policy],runtime=runtime,summary=summary)
                trial=dict(model=name,lanes=n,offset=offset,profile=price,policy=policy,
                           **refs[name,n,offset],**summary)
                check(i,trial)
                append(trial)
                rows.append(trial)
                if policy=="adaptive":
                    print(i+1,"of",len(cases),name,n,offset,price,trial["ranks"],"ranks",flush=True)
        require(head==identity(o.suite,runtime[0]),"driver changed during collection")
    doc=dict(head,trials=rows)
    with o.out.open("xb") as out:
        out.write(checkpoint.line(doc))
    require(json.loads(o.out.read_bytes())==doc,"different receipt on readback")
    checkpoint.finish(o.out,head,rows)
    print("Matched",len(rows),"runs",sum(r["records"] for r in rows),"events",sum(r["ranks"] for r in rows),"ranks")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--suite",required=True,choices=("whole","starts","levels"))
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--routes",type=Path,default=ROOT/".local/traces")
    p.add_argument("--binary",type=Path)
    p.add_argument("--cxx",default=os.environ.get("CXX","c++"))
    p.add_argument("--reserve-gib",type=int,default=2)
    p.add_argument("--min-free-percent",type=int,default=16 if sys.platform=="darwin" else 0)
    args=p.parse_args()
    if not __debug__ or args.reserve_gib<1 or not 0<=args.min_free_percent<=100 or (
            sys.platform!="darwin" and args.min_free_percent):
        p.error("enable assertions and choose valid reserves")
    collect(args)
