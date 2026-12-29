"""Balanced four-way ablation for cache eviction and contiguous GGUF reads.

The same 24 task IDs, cache size, byte budget and compute settings run on each
arm. Four repeats form a Williams design. Every arm occurs in every position
and directly follows every other arm once for a given scope and concurrency.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import platform
import random
import sys

from measure import (Counters, MODEL_SHA, args_for, digest, engine, guard, http, result,
                     settings, verify)

ARMS=("interleaved","convoy","drain","span4")
MODEL="examples/cues.gguf"
BASE="4-0-sync"


def plan(agents,scopes,choices=ARMS):
    if len(set(choices))!=len(choices) or len(choices)!=4:
        raise ValueError("the balanced plan requires four distinct arms")
    for repeat in range(4):
        counts=list(agents)
        random.Random(7207+repeat).shuffle(counts)
        for n in counts:
            ids=list(range(24))
            random.Random(7999+31*n+183*repeat).shuffle(ids)
            for scope in (scopes if (n+repeat)%2==0 else scopes[::-1]):
                arms=list(choices)
                random.Random(307*n+(scope=="engine")).shuffle(arms)
                for position,index in enumerate((0,1,3,2)):
                    yield (scope,arms[(index+repeat)%4],n,repeat,position,ids)


def configuration(arm,n,uncached):
    mode="interleaved" if arm=="interleaved" else "convoy"
    cmd=args_for(mode,n,settings(mode,BASE),MODEL,uncached)
    if arm=="drain":cmd.append("--drain-victims")
    if arm=="span4":cmd.extend(["--read-span",4])
    return mode,cmd


def check(row,case,uncached):
    scope,arm,n,rep,pos,ids=case
    if [row[f] for f in ("scope","arm","agents","repeat","position","order")]!=list(case):
        raise ValueError("trial order changed")
    verify(ids,row["samples"])
    mode,cmd=configuration(arm,n,uncached)
    if scope=="server":cmd[1]="serve"
    if row["mode"]!=mode or row["cmd"]!=list(map(str,cmd)):raise ValueError("configuration drift")
    s=row["stats"]
    width=4 if arm=="span4" else 1
    if not (s["completed"]==24 and s["accepted_tokens"]==100 and
            s["failures"]==s["rejected"]==s["cancelled"]==0 and
            s["max_turn_gap"]<=n and s["max_dispatches_per_turn"]<=2*width and
            s["owner_turns"]<=s["dispatches"]==s["hits"]+s["fetches"] and
            s["fetches"]==s["merged_fetches"]+s["read_batches"] and
            s["pread_calls"]>=3*s["read_batches"] and
            s["cache_bytes"]==4*49152 and s["expert_bytes"]==49152*s["fetches"] and
            s["eviction_assists"]<=s["hits"] and 0<s["widest_read"]<=width):
        raise ValueError("unexpected memory, fairness, I/O, or completion counters")
    if arm in ("interleaved","convoy") and s["eviction_assists"]:raise ValueError("unexpected assist")
    if (arm=="interleaved" or n==1) and s["additional_lanes"]:raise ValueError("unexpected sharing")
    if arm!="span4" and s["merged_fetches"]:raise ValueError("unexpected grouped I/O")


def read(prefix):
    meta=json.loads((prefix/"manifest.json").read_text())
    if meta["model"]!=MODEL_SHA or meta["workload"]!=digest("examples/cues.json"):
        raise ValueError("wrong workload")
    cases=list(plan(meta["agents"],meta["scopes"]))
    rows=[json.loads(line) for line in (prefix/"trials.jsonl").read_text().splitlines()]
    if len(rows)>len(cases):raise ValueError("extra results")
    for row,case in zip(rows,cases):check(row,case,meta["uncached"])
    return meta,cases,rows


def run(args):
    if len(set(args.agents))!=len(args.agents) or len(set(args.scopes))!=len(args.scopes):
        raise ValueError("duplicate counts or scopes")
    if args.uncached and sys.platform!="darwin":
        raise ValueError("F_NOCACHE is available only on Darwin")
    if Path(MODEL).stat().st_size!=1525408 or digest(MODEL)!=MODEL_SHA:
        raise ValueError("expected the pinned Cues fixture")
    suffix="dylib" if sys.platform=="darwin" else "so"
    binaries=["build/convoy",f"build/lib/libconvoy_native.{suffix}",f"build/lib/libconvoy_counters.{suffix}"]
    harness=["bench/"+k+".py" for k in ("ranges","measure","sampling","wire")]
    manifest=dict(model=MODEL_SHA,workload=digest("examples/cues.json"),agents=args.agents,scopes=args.scopes,
                  arms=ARMS,uncached=args.uncached,arch=platform.machine(),os=platform.system(),
                  reserve_gib=args.reserve_gib,min_free_percent=args.min_free_percent,
                  os_version=platform.release(),mem_bytes=os.sysconf("SC_PAGE_SIZE")*os.sysconf("SC_PHYS_PAGES"),
                  device=os.getenv("CONVOY_DEVICE","disk0" if sys.platform=="darwin" else None),
                  binaries={k:digest(k) for k in binaries},sources={k:digest(k) for k in harness})
    out=args.output
    out.mkdir(parents=True,exist_ok=True)
    guard(out,args.reserve_gib,args.min_free_percent)
    info=out/"manifest.json"
    data=out/"trials.jsonl"
    if info.exists():
        if json.loads(info.read_text())!=json.loads(json.dumps(manifest)):
            raise ValueError("changed inputs, use a new run directory")
    else:
        if data.exists():raise ValueError("data without a manifest")
        with info.open("x") as f:json.dump(manifest,f,indent=2);f.write("\n")
    if not data.exists():data.touch(exist_ok=False)
    _,cases,rows=read(out)
    counters=Counters()
    with data.open("a") as f:
        for ix,case in enumerate(cases[len(rows):],start=len(rows)+1):
            guard(out,args.reserve_gib,args.min_free_percent)
            scope,arm,n,rep,pos,ids=case
            mode,cmd=configuration(arm,n,args.uncached)
            idle=counters.environment()
            samples,stats=engine(cmd,ids) if scope=="engine" else http(cmd,ids,mode,n,counters)
            row=result(scope,mode,n,BASE,rep,ids,stats,samples,idle,cmd)
            row.update(arm=arm,position=pos)
            check(row,case,args.uncached)
            f.write(json.dumps(row,separators=(",",":"),allow_nan=False)+"\n")
            f.flush()
            os.fsync(f.fileno())
            print(ix,len(cases),scope,arm,n,rep,stats["pread_calls"],round(row["tasks_per_hour"]),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    parser.add_argument("--agents",type=int,nargs="+",default=list(range(1,17)),choices=range(1,17))
    parser.add_argument("--scopes",nargs="+",choices=["engine","server"],default=["engine","server"])
    parser.add_argument("--uncached",action="store_true")
    parser.add_argument("--reserve-gib",type=int,default=2)
    parser.add_argument("--min-free-percent",type=int,default=0,choices=range(101))
    args=parser.parse_args()
    if args.min_free_percent and sys.platform!="darwin":parser.error("memory guard requires Darwin")
    if args.reserve_gib<1:parser.error("positive reserve required")
    run(args)
