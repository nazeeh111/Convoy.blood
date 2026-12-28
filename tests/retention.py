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


def literal(seq,size,keys,ranks):
    order=[]
    totals=[0]*keys
    reads=0
    for i,(key,m) in enumerate(seq,1):
        if key in order:
            order.remove(key)
        else:
            reads+=1
            if len(order)==size:
                order.remove(min(order,key=totals.__getitem__))
        order.append(key)
        totals[key]=min(totals[key]+(m if ranks else 1),255)
        if i%keys==0:
            totals=[n//2 for n in totals]
        yield reads,list(order),list(totals)


def compare(seq,size,keys,ranks):
    reference=iter(literal(seq,size,keys,ranks))
    def check(reads,resident,history):
        assert next(reference)==(reads,sorted(resident,key=resident.get),list(history))
    n=frequency(seq,size,keys,ranks=ranks,observe=check)
    assert next(reference,None) is None
    return n


def algorithms():
    total=0
    for seq in itertools.product(((0,1),(0,3),(1,1),(2,2)),repeat=5):
        for cap,ranks in itertools.product((1,2,3),(True,False)):
            compare(seq,cap,3,ranks)
            total+=1
    rng=random.Random(87018)
    for keys in (1,3,19,65):
        for _ in range(12):
            seq=[(rng.randrange(keys),rng.choice([1,2,16,256])) for _ in range(keys*9+2)]
            s=rng.randint(1,keys)
            for ranks in (True,False):
                compare(seq,s,keys,ranks)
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


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--algorithms-only",action="store_true")
    p.add_argument("--path",type=Path,default=ROOT/"results/trace/retention.csv")
    args=p.parse_args()
    algorithms()
    if not args.algorithms_only:stored(args.path)
