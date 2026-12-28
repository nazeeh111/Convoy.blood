"""Independently enumerate cold dispatches, without assuming diagonal progress."""
from __future__ import annotations

import argparse
import csv
from collections import Counter
from functools import lru_cache
from itertools import combinations,product
from pathlib import Path
import random
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from meeting_bound import cluster,cohort,maximize,two,WINDOWS,COUNTS
from pair_ceiling import ceiling,charge,choose2,price_table,units


def brute(rows,layers,window,prices=None):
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
                    if prices is None:
                        cost=1
                    elif count==1:
                        cost=0
                    else:
                        assert count==2
                        a,b=(state[q][0] for q in members)
                        assert prices[a][1<<j]==prices[b][1<<j]
                        cost=-prices[a][1<<j]
                    best=min(best,cost+solve(tuple(after)))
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
                estimate=ceiling(traces,layers,3,row["window"])
                assert estimate["relaxed"]==row["relaxed"]
                assert estimate["lower"]<=expected
                if n==2:assert expected==row["feasible"]==estimate["lower"]
                count+=1
    return count


def prices():
    # Directly enumerate all compositions, including unbalanced partitions.
    def partitions(n):
        if not n:yield ()
        for first in range(1,n+1):
            for rest in partitions(n-first):
                yield (first,)+rest

    total=0
    for d in range(1,10):
        sizes=list(partitions(d))
        for r in range(1,d+1):
            for p in (0,1,2,5,8):
                best=min(len(s)*6+p*sum(choose2(i) for i in s) for s in sizes if len(s)>=r)
                assert best==charge(d,r,p,6)
                total+=1
    assert ceiling([[1,2],[2,1]],1,2,1)["lower"]==3
    rng=random.Random(64077)
    unequal=0
    for _ in range(100):
        rows=[[rng.randint(1,7) for i in range(4)] for j in range(4)]
        layers=rng.choice([1,2])
        for window in range(3):
            table,_=price_table(rows,layers,3,window)
            unequal+=int(len({v for row in table for v in row.values()})>1)
            def value(i,mask):
                return sum(price for bit,price in table[i].items() if bit&mask)
            left,right=rows[:2]
            optimum=-brute([left,right],layers,window,table)
            for a,b in ((left,right),(right,left)):
                assert maximize(a,b,layers,window,value)[0]==optimum
            total+=1
    assert unequal>150
    return total


def paired(path,reference):
    with reference.open() as f:
        rows={(r["model"],int(r["agents"])):r for r in csv.DictReader(f) if r["window"]=="1"}
    seen=set()
    sums={k:Counter() for k in rows}
    with path.open() as f:
        for item in csv.DictReader(f):
            v={k:int(x) for k,x in item.items() if k!="model"}
            n,first=v["agents"],v["first"]
            k=(item["model"],n)
            assert (k,first) not in seen and first%n==0 and v["window"]==1
            seen.add((k,first))
            size=units(n)
            assert v["pairs"]==choose2(n) and v["scale"]==size
            assert (v["states"]>0)==(n>1) and 0<v["components"]<=v["relaxed"]
            assert 0<=v["aligned_credit"]<=v["budget"]
            assert v["charge"]<=v["aligned"]*size+v["aligned_credit"]
            assert v["weighted"]==(v["charge"]-v["budget"]+size-1)//size
            assert v["lower"]==max(v["weighted"],v["relaxed"])<=v["aligned"]
            sums[k].update(v)
    assert seen=={(k,i*k[1]) for k,r in rows.items() for i in range(int(r["groups"]))}
    for k,totals in sums.items():
        for col in ("tokens","aligned","relaxed"):
            assert totals[col]==int(rows[k][col])
        assert totals["lower"]<=int(rows[k]["feasible"])
        if k[1]<=2:assert totals["lower"]==int(rows[k]["feasible"])
    print(len(seen),"cohorts and",sum(s["pairs"] for s in sums.values()),"weighted pair solves checked")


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
    mode=p.add_mutually_exclusive_group()
    mode.add_argument("--algorithms-only",action="store_true")
    mode.add_argument("--records-only",action="store_true")
    p.add_argument("--pairs",type=Path,default=ROOT/"results/trace/pairs.csv")
    p.add_argument("--path",type=Path,default=ROOT/"results/trace/meetings.csv")
    args=p.parse_args()
    if not args.records_only:
        print(unordered(),"single-key groupings checked",flush=True)
        print(prices(),"charge and weighted causal comparisons",flush=True)
        print(causal(),"exact two-request comparisons",flush=True)
        print(larger(),"seeded causal comparisons through four lanes",flush=True)
    if not args.algorithms_only:
        stored(args.path)
        paired(args.pairs,args.path)
