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


def frequency(accesses,capacity,keys,*,ranks=False,observe=None,unit=1,mru=False,stats=None):
    """Always admit. Count past dispatches for evicted keys as well.

    The heap may contain stale recency stamps. Its size stays bounded by
    twice the number of slots. The Blood implementation can instead scan
    its existing slot table on misses.
    """
    if not 0<capacity<=keys:raise ValueError("invalid capacity")
    if unit not in (0,1,16):raise ValueError("invalid increment")
    direction=-1 if mru else 1
    clipped=erased=0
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
                    if resident.get(old)==direction*stamp:
                        del resident[old]
                        break
        resident[key]=tick
        score=history[key]+unit*(multiplicity if ranks else 1)
        clipped+=int(score>255)
        history[key]=min(255,score)
        halve=tick%keys==0
        if halve:
            erased+=history.count(1)
            history=bytearray(x>>1 for x in history)
        if halve or len(heap)>=capacity*2:
            heap=[(history[k],direction*t,k) for k,t in resident.items()]
            heapq.heapify(heap)
        else:
            heapq.heappush(heap,(history[key],direction*tick,key))
        if observe is not None:observe(reads,resident,history)
    if stats is not None:stats.update(clipped=clipped,erased=erased)
    return reads


def diagnostic(accesses,slots,keys):
    # No policy changes the sequence of touches. Clipping and erasure
    # therefore depend only on the increment, regardless of tie order.
    a,b={},{}
    plain=frequency(accesses,slots,keys,mru=True,unit=0)
    reverse=frequency(accesses,slots,keys,mru=True,stats=a)
    precise=frequency(accesses,slots,keys,unit=16,stats=b)
    both=frequency(accesses,slots,keys,mru=True,unit=16)
    return dict(mru=plain,reverse=reverse,precise=precise,both=both,
                clipped=a["clipped"],erased=a["erased"],
                clipped16=b["clipped"],erased16=b["erased"])


def trial(name,experts,layers,streams,*,followup=False):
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
                    if followup:
                        data=diagnostic(accesses,slots,keys)
                    else:
                        data=dict(dispatch=frequency(accesses,slots,keys),
                                  ranks=frequency(accesses,slots,keys,ranks=True))
                    yield dict(model=name,agents=n,first=first,skew=skew,tokens=n*steps,
                               slots=slots,demand=demand,union=len(accesses),lru=baseline,**data)


def run(cache,followup=False):
    buf=io.StringIO()
    writer=None
    for source in selections(cache):
        for row in trial(*source,followup=followup):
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
    ap.add_argument("--diagnostic",action="store_true")
    ap.add_argument("--out",type=Path)
    a=ap.parse_args()
    if a.out is None:
        a.out=Path("results/trace")/("aging.csv" if a.diagnostic else "retention.csv")
    data=run(a.cache,a.diagnostic)
    if a.out.exists():
        if a.out.read_text()!=data:raise ValueError("counts differ, choose a fresh output")
    else:
        a.out.parent.mkdir(parents=True,exist_ok=True)
        with a.out.open("x") as f:f.write(data)
