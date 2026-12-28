"""Cross-check the eviction order, delivery audit and temporal split."""
from __future__ import annotations

import argparse
from collections import OrderedDict
import csv
import json
from pathlib import Path
import random
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from holdout import PRIMARY,OTHER,Delivery,FrequencyMRU
from sweep_replay import simulate,COSTS


def algorithms():
    rng=random.Random(30281)
    for layers,experts in ((1,1),(1,3),(4,5),(16,64)):
        policy=FrequencyMRU(layers,experts)
        keys=[(l,e) for l in range(layers) for e in range(experts)]
        scores=dict.fromkeys(keys,0)
        for i in range(3000):
            k=keys[0] if i<300 else rng.choice(keys)
            policy.observe(k)
            scores[k]=min(255,scores[k]+1)
            if (i+1)%len(keys)==0:scores={k:v//2 for k,v in scores.items()}
            order=rng.sample(keys,rng.randint(1,min(16,len(keys))))
            size=rng.randint(1,min(4,len(order)))
            victims=policy.reserve(OrderedDict.fromkeys(order),size)
            expect=[]
            for _ in range(size):
                score=min(scores[k] for k in order)
                candidate=next(k for k in reversed(order) if scores[k]==score)
                order.remove(candidate)
                expect.append(candidate)
            assert victims==expect
    for _ in range(96):
        n=rng.randint(1,16)
        l=rng.randint(1,6)
        top=rng.randint(1,4)
        group=[[tuple(rng.sample(range(8),top)) for pos in range(l*rng.randint(1,4))]
               for i in range(n)]
        audit=Delivery(group,l,top)
        hits=FrequencyMRU(l,8)
        width=rng.randint(1,4)
        cost=rng.choice(list(COSTS.values()))
        record=simulate(group,l,cost,slots=4,width=width,slack=rng.choice([0,1,32]),
                        replacement=hits,audit=audit)
        audit.verify()
        assert record["hits"]+record["fetches"]==hits.visits
        assert record["ranks"]==sum(len(t)*top for t in group)
    for events in ([],[(0,0,0,0,7)],[(0,0,0,1,1)],[(0,0,0,0,1)]*2):
        audit=Delivery([[(1,)]],1,1)
        try:
            for item in events:audit.append(item)
            audit.verify()
        except ValueError:pass
        else:raise AssertionError("bad event accepted")
    print("12,000 victim sets, 96 arrival schedules and delivery corruption checked",flush=True)


def stored(path):
    source=json.loads((ROOT/"results/trace/sources.json").read_text())["traces"]["olmoe"]
    lengths=zip(source["order"],source["decode_steps"],strict=True)
    selected=[str(i) for i,n in lengths if n>=68][:32]
    assert len(selected)==len(set(selected))==32
    seen=set()
    digests={}
    work=0
    with path.open() as f:
        for r in csv.DictReader(f):
            n,s,w,d,start=(int(r[k]) for k in ("agents","slots","width","sweep_turns","first"))
            setting=n,r["profile"],s,w,d
            key=setting,start,r["policy"]
            assert key not in seen
            seen.add(key)
            assert r["positions"]=="36-67" and r["requests"].split("-")==selected[start:start+n]
            assert len(bytes.fromhex(r["routes"]))==32
            assert digests.setdefault((n,start),r["routes"])==r["routes"]
            assert int(r["tokens"])==32*n and int(r["ranks"])==4096*n
            work+=int(r["ranks"])
            a,b,h=(int(r[k]) for k in ("fetches","ranges","hits"))
            assert 0<b<=a<=b*w and a+h<=4096*n and 0<=int(r["assists"])<=h
            assert 0<=int(r["shared_misses"])<=a
            assert 0<int(r["max_turn_gap"])<=n+d
            assert not (int(r["forced"]) and d==0)
            cost=COSTS[r["profile"]]
            assert int(r["elapsed_units"])>=a*cost.payload+b*cost.startup+4096*n
            assert 0<int(r["slowest_units"])<=int(r["elapsed_units"])
    assert seen=={(s,start,p) for s in PRIMARY+OTHER for start in range(0,32,s[0])
                  for p in ("lru","frequency_mru")}
    assert len(seen)==112 and work==2359296
    print(len(seen),"simulations with",work,"rank destinations across all settings")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--algorithms-only",action="store_true")
    p.add_argument("--path",type=Path,default=ROOT/"results/trace/holdout.csv")
    a=p.parse_args()
    algorithms()
    if not a.algorithms_only:stored(a.path)
