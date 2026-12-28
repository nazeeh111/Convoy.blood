"""Independently enumerate cold dispatches, without assuming diagonal progress."""
from __future__ import annotations

import argparse
import csv
from functools import lru_cache
from itertools import combinations,product
from pathlib import Path
import random
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from meeting_bound import cluster,cohort,two,WINDOWS,COUNTS


def brute(rows,layers,window):
    """Each move can consume one real rank on any compatible subset of lanes."""
    length=len(rows[0])
    n=len(rows)

    @lru_cache(None)
    def solve(state):
        demands={}
        for lane,(pos,pending) in enumerate(state):
            for j in range(pending.bit_length()):
                if pending>>j&1:
                    demands.setdefault((pos%layers,j),[]).append(lane)
        if not demands:
            return 0
        best=10**9
        for (_,j),lanes in demands.items():
            for count in range(1,len(lanes)+1):
                for members in combinations(lanes,count):
                    times=[state[q][0]//layers for q in members]
                    if max(times)-min(times)>window:continue
                    after=list(state)
                    for q in members:
                        pos,mask=state[q]
                        mask^=1<<j
                        if not mask:
                            pos+=1
                            if pos<length:mask=rows[q][pos]
                        after[q]=pos,mask
                    best=min(best,1+solve(tuple(after)))
        return best

    answer=solve(tuple((0,r[0]) for r in rows))
    solve.cache_clear()
    return answer


def unordered():
    # Search all partitions for one key across three times and three lanes.
    universe=list(product(range(3),repeat=2))
    total=0
    for w in (0,1,2):
        @lru_cache(None)
        def solve(events):
            if not events:return 0
            first=events[0]
            candidates=[p for p in events[1:] if p[0]-first[0]<=w and p[1]!=first[1]]
            best=1+solve(events[1:])
            for size in (1,2):
                for extra in combinations(candidates,size):
                    if len({p[1] for p in extra})!=size:continue
                    best=min(best,1+solve(tuple(p for p in events[1:] if p not in extra)))
            return best
        for mask in range(1<<len(universe)):
            events=tuple(v for i,v in enumerate(universe) if mask>>i&1)
            assert solve(events)==cluster(events,w)
            total+=1
    return total


def causal():
    # If the two streams demand the keys in reverse order, simultaneous
    # matching of both keys is impossible even with unlimited skew.
    cross=list(cohort([[1,2],[2,1]],1,2))[1]
    assert (cross["relaxed"],cross["feasible"],cross["aligned"])==(2,3,4)
    # A single row may meet two different rows on the other side.
    assert two([3,4],[1,2],1,1).reads==3
    assert two([1,2],[2,1],2,1).reads==4
    total=0
    for layers,steps in ((1,3),(2,2)):
        sequences=list(product((1,2,3),repeat=layers*steps))
        for a,b in combinations(sequences,2):
            for w in range(steps):
                expect=brute([a,b],layers,w)
                answer=two(a,b,layers,w)
                assert expect==answer.reads,(a,b,w,answer,expect)
                assert two(b,a,layers,w).reads==expect
                total+=1
    return total


def larger():
    rng=random.Random(128418)
    count=0
    for n,layers,length,tests in ((2,2,6,80),(3,1,3,60),(3,2,4,40),(4,1,2,25)):
        for _ in range(tests):
            traces=[[rng.choice([1,2,4,3,5,6,7]) for _ in range(length)] for _ in range(n)]
            for row in cohort(traces,layers,3):
                expected=brute(traces,layers,row["window"])
                assert row["relaxed"]<=expected<=row["feasible"]<=row["aligned"]
                if n==2:assert expected==row["feasible"]
                count+=1
    return count


def stored(path):
    with (ROOT/"results/trace/extents.csv").open() as f:
        base={(r["model"],int(r["agents"])):r for r in csv.DictReader(f)
              if r["width"]=="1" and r["skew"]=="0"}
    seen=set()
    prev={}
    total=0
    with path.open() as f:
        for item in csv.DictReader(f):
            v={k:int(x) for k,x in item.items() if k!="model"}
            name,n,w=item["model"],v["agents"],v["window"]
            key=name,n,w
            assert key not in seen and w in WINDOWS
            seen.add(key)
            ref=base[name,n]
            assert v["tokens"]==int(ref["tokens"]) and v["demand"]==int(ref["demand"])
            assert v["groups"]==(36 if name=="olmoe" else 12)//n
            assert v["aligned"]==int(ref["experts_fetched"])
            assert v["demand"]//n<=v["relaxed"]<=v["feasible"]<=v["aligned"]
            if not w or n==1:assert v["relaxed"]==v["feasible"]==v["aligned"]
            if n==2:assert v["partitions"]==v["groups"]
            if n>1:assert v["states"]>0
            assert 0<=v["improved"]<=v["groups"]
            assert (v["aligned"]==v["feasible"])==(v["improved"]==0)==(v["jumps"]==0)
            if w:
                a=prev[name,n]
                assert w>a["window"] and v["relaxed"]<=a["relaxed"] and v["feasible"]<=a["feasible"]
            prev[name,n]=v
            total+=v["states"]
    assert seen=={(model,n,w) for model,maximum in (("olmoe",16),("granite",12))
                  for n in COUNTS if n<=maximum for w in WINDOWS}
    print(len(seen),"rows and",total,"recorded dynamic programming states")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--algorithms-only",action="store_true")
    p.add_argument("--path",type=Path,default=ROOT/"results/trace/meetings.csv")
    args=p.parse_args()
    print(unordered(),"single-key groupings checked",flush=True)
    print(causal(),"exact two-request comparisons",flush=True)
    print(larger(),"seeded causal comparisons through four lanes",flush=True)
    if not args.algorithms_only:stored(args.path)
