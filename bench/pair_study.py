"""Measure the remaining scheduling opportunity on pinned public expert routes.

No weights, network or performance clocks. The optional C++ evaluator runs
only in a temporary directory. The released summary is checkable offline.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

import cache_bound as cache
import checkpoint
from cache_bound import require
from measure import guard
from pair_cache import project
from pair_host import compiled,evaluate,packet
from replay import INPUTS
from trace_inputs import traces

ROOT=Path(__file__).resolve().parents[1]
MODELS={"olmoe":(36,16,64),"granite":(12,24,32)}
SOURCES=("pair_cache.cpp","pair_host.py","pair_cache.py","pair_study.py","trace_inputs.py","cache_bound.py")
SLOTS=8
WIDTH=4


def plan():
    for scope in ("starts","suffix","whole"):
        for name,(tasks,depth,experts) in MODELS.items():
            for count in ((2,4,8,16) if scope!="whole" else (2,)):
                for start in range(0,tasks-count+1,count):
                    yield scope,name,start,count
            if scope!="whole" and tasks==12:
                yield scope,name,0,12


def route(task,experts,depth,scope):
    begin = depth*5 if scope=="suffix" else 0
    end = {"starts":depth*5,"suffix":depth*(5+(32 if depth==16 else 12)),"whole":len(task)}[scope]
    require(end<=len(task) and begin<end, "missing decoder rows")
    return [tuple(sorted(set(layer*experts+k for k in row))) for layer,row in
            zip(task.levels[begin:end],task.routes[begin:end],strict=True)]


def validate(r,case):
    scope,name,start,n=case
    require((r["scope"],r["model"],r["start"],r["agents"])==case,"different cohort")
    require(set(r)=={"scope","model","start","agents","cells","rows","ranks","keys","packet","pair",
                     "baseline","projection","bound","aligned","distinct","aligned_lru"},
            "different receipt fields")
    require(len(r["packet"])==64 and len(bytes.fromhex(r["packet"]))==32, "missing input digest")
    pairs=n*(n-1)//2
    require(len(r["pair"])==pairs and len(r["rows"])==n and
            all(type(k) is int and k>0 for k in [*r["pair"],*r["rows"],r["cells"],r["ranks"],r["keys"],
                r["baseline"],r["projection"],r["bound"],r["aligned"],r["distinct"],r["aligned_lru"]]),
            "incomplete pair counts")
    require(r["cells"]==sum((u+1)*(v+1) for i,u in enumerate(r["rows"]) for v in r["rows"][i+1:]),
            "pair state count differs")
    require(r["distinct"]<=r["baseline"]<=r["bound"] and max(r["pair"])<=r["projection"] and
            r["bound"]==max(r["projection"],r["baseline"])<=r["aligned"]<=r["aligned_lru"]<=r["keys"]<=r["ranks"],
            "lower bound excluded a feasible execution")
    if n==2:
        require(r["projection"]==max(r["pair"][0],r["distinct"]),"invalid two-lane projection")
    if scope=="suffix":
        require(r["keys"]==r["ranks"]==sum(r["rows"])*8,"wrong suffix length")


def fingerprint(lanes,depth):
    return hashlib.sha256(packet(lanes,SLOTS,depth).encode()).hexdigest()


def receipt(case,tasks,lanes,pairs):
    scope,name,start,n=case
    _,depth,experts=MODELS[name]
    baseline,_=cache.solve(lanes,SLOTS,experts,WIDTH)
    waves=cache.aligned(lanes,n)
    aligned=cache.optimum(waves,SLOTS)
    from replay import lru
    feasible=lru(waves,SLOTS,True)
    projection=project(lanes,pairs)
    sizes=[len(lane) for lane in lanes]
    ranks=sum(len(x) for t in tasks for x in t)
    if scope=="suffix":
        ranks=sum(sizes)*8
    if scope=="starts":
        ranks=sum(len(x) for t in tasks for x in t.routes[:5*depth])
    floor=baseline["min_loads"]
    return dict(scope=scope,model=name,start=start,agents=n,rows=sizes,
                cells=sum((u+1)*(v+1) for i,u in enumerate(sizes) for v in sizes[i+1:]),
                ranks=ranks,keys=sum(len(row) for lane in lanes for row in lane),
                packet=fingerprint(lanes,depth),pair=pairs,distinct=baseline["distinct"],
                baseline=floor,projection=projection,bound=max(floor,projection),
                aligned=aligned["min_loads"],aligned_lru=feasible)


def metadata():
    sources={name:hashlib.sha256((ROOT/"bench"/name).read_bytes()).hexdigest() for name in SOURCES}
    return dict(schema=1,slots=SLOTS,width=WIDTH,inputs={k:v[1] for k,v in INPUTS.items()},sources=sources)


def collect(o):
    require(not o.out.exists() and not o.out.is_symlink() and o.out.parent.is_dir(),
            "choose a new receipt in an existing folder")
    guard(o.out.parent,o.reserve_gib,o.min_free_percent)
    work=list(plan())
    full={name:traces(o.routes,name)[0] for name in MODELS}
    def cohort(case):
        scope,name,start,n=case
        _,depth,e=MODELS[name]
        tasks=full[name][start:start+n]
        return tasks,[route(t,e,depth,scope) for t in tasks],depth
    def check(index,r):
        require(index<len(work),"extra trial")
        validate(r,work[index])
        _,lanes,h=cohort(work[index])
        require(r["packet"]==fingerprint(lanes,h),"different input packet")
    head=metadata()
    with compiled(o) as program, checkpoint.resume(o.out,head,check) as (rows,append):
        for i in range(len(rows),len(work)):
            guard(o.out.parent,o.reserve_gib,o.min_free_percent)
            case=work[i]
            tasks,lanes,depth=cohort(case)
            pairs,=evaluate(program,[(lanes,SLOTS,depth)])
            r=receipt(case,tasks,lanes,pairs)
            check(i,r)
            append(r)
            rows.append(r)
            if i%5==0 or i==len(work)-1:
                print(i+1,"of",len(work),*case,r["baseline"],r["bound"],r["aligned"],flush=True)
    require(head==metadata(),"driver changed during the run")
    doc=dict(head,runs=rows)
    with o.out.open("xb") as out:
        out.write(checkpoint.line(doc))
    require(json.loads(o.out.read_bytes())==doc,"receipt changed on readback")
    checkpoint.finish(o.out,head,rows)
    print(len(rows),"cohorts",sum(len(r["pair"]) for r in rows),"pair computations",
          sum(r["cells"] for r in rows),"grid cells")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--routes",type=Path,default=ROOT/".local/traces")
    p.add_argument("--out",required=True,type=Path)
    p.add_argument("--cxx",default=os.environ.get("CXX","c++"))
    p.add_argument("--reserve-gib",type=int,default=2)
    p.add_argument("--min-free-percent",type=int,default=16 if sys.platform=="darwin" else 0)
    args=p.parse_args()
    if not __debug__ or args.reserve_gib<1 or not 0<=args.min_free_percent<=100 or (
            sys.platform!="darwin" and args.min_free_percent):
        p.error("enable assertions and choose suitable resource reserves")
    collect(args)
