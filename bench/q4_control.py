"""Disentangle compute overlap, sharing and pre-eviction work on Q4_0 HTTP."""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import platform
import sys

from fixtures import Q4, F32, fixture, digest
from measure import Counters, args_for, guard, http, result, settings, verify
from ranges import plan

ARMS={
    "worker":("interleaved","4-0-pipe"),
    "sync":("interleaved","4-0-sync"),
    "share":("convoy","4-0-sync"),
    "drain":("convoy","4-0-sync-drain"),
}


def command(arm,n,model):
    mode,key=ARMS[arm]
    cmd=args_for(mode,n,settings(mode,key),model,False)
    cmd[1]="serve"
    return list(map(str,cmd))


def check(row,case):
    scope,arm,n,rep,pos,ids=case
    if [row[f] for f in ("scope","arm","agents","repeat","position","order")]!=list(case):
        raise ValueError("unmatched trial")
    if row["cmd"]!=command(arm,n,Q4.label) or (row["mode"],row["tuning"])!=ARMS[arm]:
        raise ValueError("wrong invocation")
    verify(ids,row["samples"])
    s=row["stats"]
    if not (s["completed"]==24 and s["accepted_tokens"]==100 and
            s["failures"]==s["rejected"]==s["cancelled"]==0 and
            s["max_turn_gap"]<=n and s["max_dispatches_per_turn"]<=(2 if arm=="drain" else 1) and
            s["dispatches"]==s["fetches"]+s["hits"] and s["owner_turns"]+s["eviction_assists"]==s["dispatches"]
            and s["widest_read"]==1 and s["read_batches"]==s["fetches"] and
            s["cache_bands"]==1 and s["pread_calls"]>=3*s["fetches"] and
            s["cache_bytes"]==4*Q4.stride and s["expert_bytes"]==Q4.stride*s["fetches"]):
        raise ValueError("different work or cache configuration")
    if (arm in ("worker","sync") or n==1) and s["additional_lanes"]:
        raise ValueError("unexpected sharing")
    if arm!="drain" and s["eviction_assists"]:
        raise ValueError("unexpected eviction assistance")
    if not math.isclose(24*3.6e12/s["elapsed_ns"],row["tasks_per_hour"]):
        raise ValueError("invalid rate")


def load(folder,complete=True):
    meta=json.loads((folder/"manifest.json").read_text())
    if meta["model"]!=Q4.sha or meta["workload"]!=digest("examples/cues.json"):
        raise ValueError("wrong inputs")
    cases=list(plan(meta["agents"],["server"],ARMS))
    rows=[json.loads(r) for r in (folder/"trials.jsonl").read_text().splitlines()]
    if len(rows)>len(cases) or (complete and len(rows)!=len(cases)):
        raise ValueError("wrong trial count")
    for r,case in zip(rows,cases):check(r,case)
    return meta,cases,rows


def main():
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("--agents",type=int,nargs="+",default=list(range(1,17)),choices=range(1,17))
    p.add_argument("--reserve-gib",type=int,default=2)
    p.add_argument("--min-free-percent",type=int,default=0,choices=range(101),metavar="PERCENT")
    args=p.parse_args()
    if args.min_free_percent and sys.platform!="darwin":
        p.error("memory pressure check requires Darwin")
    if len(set(args.agents))!=len(args.agents) or args.reserve_gib<1:
        p.error("require unique lane counts and a positive disk reserve")
    folder=args.folder
    folder.mkdir(parents=True,exist_ok=True)
    guard(folder,args.reserve_gib,args.min_free_percent)
    suffix="dylib" if sys.platform=="darwin" else "so"
    binaries=["build/convoy",f"build/lib/libconvoy_native.{suffix}",f"build/lib/libconvoy_counters.{suffix}"]
    source=["bench/"+k+".py" for k in ("fixtures","measure","wire","sampling","ranges","q4_control")]
    meta=dict(model=Q4.sha,workload=digest("examples/cues.json"),agents=args.agents,
              system=platform.system(),cpu=platform.machine(),os_version=platform.release(),
              mem_bytes=os.sysconf("SC_PAGE_SIZE")*os.sysconf("SC_PHYS_PAGES"),
              device=os.getenv("CONVOY_DEVICE","disk0" if sys.platform=="darwin" else None),
              reserve_gib=args.reserve_gib,min_free_percent=args.min_free_percent,
              binaries={f:digest(f) for f in binaries},sources={f:digest(f) for f in source})
    receipt=folder/"manifest.json"
    data=folder/"trials.jsonl"
    if receipt.exists():
        if json.loads(receipt.read_text())!=meta:raise ValueError("inputs changed")
    else:
        if data.exists():raise ValueError("records without manifest")
        with receipt.open("x") as f:json.dump(meta,f,indent=2);f.write("\n")
    if not data.exists():data.touch(exist_ok=False)
    _,cases,rows=load(folder,False)
    counters=Counters()
    with fixture(F32.label,True) as (_,model,_),data.open("a") as out:
        for i,case in enumerate(cases[len(rows):],len(rows)+1):
            guard(folder,args.reserve_gib,args.min_free_percent)
            scope,arm,n,rep,pos,ids=case
            mode,key=ARMS[arm]
            cmd=command(arm,n,model)
            idle=counters.environment()
            samples,stats=http(cmd,ids,mode,n,counters,model_sha=Q4.sha)
            row=result(scope,mode,n,key,rep,ids,stats,samples,idle,command(arm,n,Q4.label))
            row.update(arm=arm,position=pos)
            check(row,case)
            out.write(json.dumps(row,separators=(",",":"),allow_nan=False)+"\n")
            out.flush()
            os.fsync(out.fileno())
            print(i,len(cases),arm,n,rep,stats["fetches"],round(row["tasks_per_hour"]),flush=True)


if __name__=="__main__":main()
