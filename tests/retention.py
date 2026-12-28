"""Check every replacement, including ties, saturation, aging and old copies."""
from __future__ import annotations

import argparse
import csv
import itertools
from pathlib import Path
import random
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from retention import frequency,COUNTS


def literal(seq,size,keys,ranks,unit,mru):
    order=[]
    totals=[0]*keys
    reads=clipped=erased=0
    for i,(key,m) in enumerate(seq,1):
        if key in order:
            order.remove(key)
        else:
            reads+=1
            if len(order)==size:
                candidates=order[::-1] if mru else order
                order.remove(min(candidates,key=totals.__getitem__))
        order.append(key)
        totals[key]+=unit*(m if ranks else 1)
        if totals[key]>255:
            clipped+=1
            totals[key]=255
        if i%keys==0:
            erased+=sum(n==1 for n in totals)
            totals=[n//2 for n in totals]
        yield (reads,list(order),list(totals)),dict(clipped=clipped,erased=erased)


def compare(seq,size,keys,ranks,unit=1,mru=False):
    reference=iter(literal(seq,size,keys,ranks,unit,mru))
    expected=None
    def check(reads,resident,history):
        nonlocal expected
        actual,expected=next(reference)
        assert actual==(reads,sorted(resident,key=resident.get),list(history))
    stats={}
    n=frequency(seq,size,keys,ranks=ranks,observe=check,unit=unit,mru=mru,stats=stats)
    assert next(reference,None) is None and stats==expected
    return n


def algorithms():
    total=0
    for seq in itertools.product(((0,1),(0,3),(1,1),(2,2)),repeat=5):
        for cap,ranks in itertools.product((1,2,3),(True,False)):
            compare(seq,cap,3,ranks)
            total+=1
    scan=[(i%3,1) for i in range(18)]
    assert compare(scan,2,3,False,0,False)==18
    assert compare(scan,2,3,False,0,True)==10
    rng=random.Random(87018)
    for keys in (1,3,19,65):
        for _ in range(12):
            seq=[(rng.randrange(keys),rng.choice([1,2,16,256])) for _ in range(keys*9+2)]
            s=rng.randint(1,keys)
            for ranks,unit,mru in itertools.product((True,False),(0,1,16),(True,False)):
                compare(seq,s,keys,ranks,unit,mru)
                total+=1
    print(total,"counter traces checked at every access",flush=True)


def stored(file):
    def index(r):
        return (r["model"],int(r["agents"]),int(r["first"]),int(r["skew"]),int(r["slots"]))
    with (ROOT/"results/trace/waves.csv").open() as f:
        waves={index(r):r for r in csv.DictReader(f) if int(r["agents"]) in COUNTS and int(r["slots"])}
    seen=set()
    with file.open() as f:
        for row in csv.DictReader(f):
            key=index(row)
            assert key not in seen
            seen.add(key)
            old=waves[key]
            assert all(row[k]==old[k] for k in ("tokens","demand","union"))
            assert row["lru"]==old["fanout"]
            for k in ("lru","dispatch","ranks"):
                assert int(old["offline"])<=int(row[k])<=int(old["union"])
            if old["demand"]==old["union"]:
                assert row["dispatch"]==row["ranks"]
    assert seen==set(waves)
    print(len(seen),"retention rows checked against original LRU and offline wave bounds")


def followup(path,original):
    def key(r):return tuple(r[k] for k in ("model","agents","first","skew","slots"))
    with (ROOT/"results/trace/waves.csv").open() as f:
        floors={key(r):int(r["offline"]) for r in csv.DictReader(f)}
    with original.open() as f:
        baseline={key(r):r for r in csv.DictReader(f)}
    observed=set()
    ages={}
    with path.open() as f:
        for r in csv.DictReader(f):
            i=key(r)
            assert i not in observed
            observed.add(i)
            old=baseline[i]
            assert all(r[k]==old[k] for k in ("union","lru","tokens","demand"))
            assert all(floors[i]<=int(r[k])<=int(r["union"])
                       for k in ("mru","reverse","precise","both"))
            counts=tuple(int(r[k]) for k in ("clipped","erased","clipped16","erased16"))
            assert all(0<=v<=int(r["union"]) for v in counts)
            assert ages.setdefault(i[:-1],counts)==counts
    assert observed==set(baseline)
    print(len(observed),"aging controls, shared inputs and per-trace clipping counts checked")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--algorithms-only",action="store_true")
    p.add_argument("--path",type=Path,default=ROOT/"results/trace/retention.csv")
    p.add_argument("--diagnostic",type=Path,default=ROOT/"results/trace/aging.csv")
    args=p.parse_args()
    algorithms()
    if not args.algorithms_only:
        stored(args.path)
        followup(args.diagnostic,args.path)
