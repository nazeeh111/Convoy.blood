"""Compare progress priority against fixed and adaptive controls on pinned routes.

Synthetic service clocks, one cold start per cohort. The compiled scheduler
must reproduce the independent event stream before any result is accepted.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

import checkpoint
from fixtures import digest
from policy_model import policies
from read_audit import require
import routed_work as work

ROOT=Path(__file__).resolve().parents[1]
ARMS=policies(4,100,True,True,True)
REFERENCE=ROOT/"results/trace/prompts"
WAVE=("model","lanes","offset","profile")


def grid():
    # Whole uses the existing cost-per-read clock. Starts has four prices
    # and all eight new fixed width/grace combinations.
    for suite in ("whole","starts"):
        base=json.loads((REFERENCE/(suite+".json")).read_text())
        controls=(["deadline-4-0","progress-4-0"] if suite=="whole" else
                  [k for k in ARMS if k.startswith("progress-")])
        for row in base["trials"]:
            if row["policy"]=="adaptive":
                for policy in ["adaptive", *controls]:
                    yield suite, row, policy


def validate(row, case):
    suite,ref,policy=case
    require((row["suite"],row["policy"])==(suite,policy) and
            all(row[k]==ref[k] for k in (*WAVE,"tasks","trace","ranks")), "changed workload")
    n=row["lanes"]
    require(0<row["gap"]<=n and 0<row["batches"]<=row["loads"]<=ARMS[policy]["width"]*row["batches"]
            and len(bytes.fromhex(row["events"]))==32 and len(row["first"])==len(row["finish"])==n,
            "bad service or read count")
    require(row["elapsed"]==row["ranks"]*5000+sum(row[k] for k in ("wait_ns","idle_ns","read_ns")),
            "unbalanced synthetic clock")
    end=0
    for i,(a,b) in enumerate(zip(row["first"],row["finish"],strict=True)):
        if i<row["tasks"]:
            require(0<a<=b, "unserved task")
            end=max(end,b+(5*i%(16 if row["model"]=="olmoe" else 24))*346400)
        else:
            require(a==b==0,"nonempty padding")
    require(end==row["elapsed"],"completion clock changed")
    # Fixed controls can deliberately wait even on a warm clock.
    if (ARMS[policy]["adaptive"] and row["profile"]=="warm") or not ARMS[policy]["window"]:
        require(row["waits"]==row["wait_ns"]==0,"waited while warm or with zero allowance")


def identity(binary):
    return dict(schema=1,controller=digest(binary), sources={k:digest(ROOT/k)
                for k in (*work.DRIVERS,"bench/progress_study.py")},
                references={s:digest(REFERENCE/(s+".json")) for s in ("whole","starts")})


def collect(o):
    cases=list(grid())
    data={(suite,m):work.traces(o.routes,m,None if suite=="whole" else 4)
          for m in work.MODELS for suite in ("whole","starts")}
    def check(i,r):
        require(i<len(cases),"too many measurements")
        validate(r,cases[i])
    with work.test_engine(o) as runtime:
        head=identity(runtime[0])
        with checkpoint.resume(o.out,head,check) as (rows,append):
            for i in range(len(rows),len(cases)):
                work.guard(o.out.parent,o.reserve_gib,o.min_free_percent)
                suite,ref,policy=cases[i]
                item=data[suite,ref["model"]]
                n,start=ref["lanes"],ref["offset"]
                wave,layers,experts=work.cohort(item,n,start)
                require(work.fingerprint(item,n,start)["trace"]==ref["trace"],"changed archive")
                summary={}
                work.host.check(wave,layers,experts,8,ref["profile"],ARMS[policy],runtime=runtime,summary=summary)
                row=dict(suite=suite,policy=policy,**{k:ref[k] for k in (*WAVE,"tasks","trace")},**summary)
                check(i,row)
                append(row)
                rows.append(row)
                if suite=="whole" or policy=="adaptive":
                    print(i+1,len(cases),ref["model"],start,ref["profile"],policy,row["loads"],row["gap"],flush=True)
        require(head==identity(runtime[0]),"controller or source changed")
    record=dict(head,trials=rows)
    with o.out.open("xb") as f:
        f.write(checkpoint.line(record))
    require(json.loads(o.out.read_bytes())==record,"record changed during save")
    checkpoint.finish(o.out,head,rows)
    print(len(rows),"runs",sum(r["records"] for r in rows),"events",sum(r["ranks"] for r in rows),"ranks")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--routes",type=Path,default=ROOT/".local/traces")
    p.add_argument("--binary",type=Path)
    p.add_argument("--cxx",default=os.environ.get("CXX","c++"))
    p.add_argument("--reserve-gib",type=int,default=2)
    p.add_argument("--min-free-percent",type=int,default=16 if sys.platform=="darwin" else 0)
    opts=p.parse_args()
    if not __debug__ or opts.reserve_gib<1 or not 0<=opts.min_free_percent<=100 or (
            sys.platform!="darwin" and opts.min_free_percent):
        p.error("enable assertions and use valid reserves")
    if opts.out.is_symlink() or opts.out.exists() or not opts.out.parent.is_dir():
        p.error("choose a fresh output file")
    collect(opts)
