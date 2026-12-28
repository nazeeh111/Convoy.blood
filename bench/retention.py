"""Does a cache benefit from counting each dispatch or every consumer?"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import heapq
import io
from pathlib import Path

from replay import lru,selections

COUNTS=(1,4,8,12,16)


def frequency(accesses,capacity,keys,*,ranks=False,observe=None):
    """Always admit. Count past dispatches for evicted keys as well.

    The heap may contain stale recency stamps. Its size stays bounded by
    twice the number of slots. The Blood implementation can instead scan
    its existing slot table on misses.
    """
    if not 0<capacity<=keys:raise ValueError("invalid capacity")
    history=bytearray(keys)
    resident={}
    heap=[]
    reads=0
    for tick,(key,multiplicity) in enumerate(accesses,1):
        if not 0<=key<keys or multiplicity<1:raise ValueError("invalid demand")
        if key not in resident:
            reads+=1
            if len(resident)==capacity:
                while True:
                    _,stamp,old=heapq.heappop(heap)
                    if resident.get(old)==stamp:
                        del resident[old]
                        break
        resident[key]=tick
        history[key]=min(255,history[key]+(multiplicity if ranks else 1))
        halve=tick%keys==0
        if halve:
            history=bytearray(x>>1 for x in history)
        if halve or len(heap)>=capacity*2:
            heap=[(history[k],t,k) for k,t in resident.items()]
            heapq.heapify(heap)
        else:
            heapq.heappush(heap,(history[key],tick,key))
        if observe is not None:observe(reads,resident,history)
    return reads


def trial(name,experts,layers,streams):
    steps=min(32,min(map(len,streams.values()))-4)
    if steps<1:raise ValueError("insufficient generated suffix")
    seq=[]
    for stream in streams.values():
        rows=[]
        for token in stream[4:steps+4]:
            if len(token)!=layers:raise ValueError("missing layer")
            for l,ids in enumerate(token):
                if len(set(ids))!=8 or len(ids)!=8 or not 0<=min(ids)<=max(ids)<experts:
                    raise ValueError("invalid rank")
                rows.append(tuple(l*experts+i for i in ids))
        seq.append(rows)
    keys=layers*experts
    for n in COUNTS:
        for first in range(0,len(seq)-n+1,n):
            group=seq[first:first+n]
            for skew in (0,1):
                offsets=[skew*((5*i)%layers) for i in range(n)]
                waves=[[k for request,d in zip(group,offsets,strict=True)
                        if 0<=t-d<len(request) for k in request[t-d]]
                       for t in range(steps*layers+max(offsets))]
                accesses=[item for wave in waves for item in Counter(wave).items()]
                demand=sum(m for k,m in accesses)
                if demand!=n*steps*layers*8:raise ValueError("lost selection")
                for slots in (8,64,keys//4):
                    baseline=lru(waves,slots,True)
                    dispatch=frequency(accesses,slots,keys)
                    ranks=frequency(accesses,slots,keys,ranks=True)
                    yield dict(model=name,agents=n,first=first,skew=skew,tokens=n*steps,
                               slots=slots,demand=demand,union=len(accesses),lru=baseline,
                               dispatch=dispatch,ranks=ranks)


def run(cache):
    buf=io.StringIO()
    writer=None
    for source in selections(cache):
        for row in trial(*source):
            if writer is None:
                writer=csv.DictWriter(buf,list(row),lineterminator="\n")
                writer.writeheader()
            writer.writerow(row)
            if row["skew"] and row["slots"]>64:
                print(row["model"],row["agents"],row["first"],flush=True)
    return buf.getvalue()


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--cache",type=Path,default=Path(".local/traces"))
    ap.add_argument("--out",type=Path,default=Path("results/trace/retention.csv"))
    a=ap.parse_args()
    data=run(a.cache)
    if a.out.exists():
        if a.out.read_text()!=data:raise ValueError("counts differ, choose a fresh output")
    else:
        a.out.parent.mkdir(parents=True,exist_ok=True)
        with a.out.open("x") as f:f.write(data)
