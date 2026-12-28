"""A stronger cold read floor from all two-request projections.

Jointly serving m requests spends m*(m-1)/2 pair meetings. For each
pair, an exact causal optimizer upper bounds the credit it can spend.
See docs/meeting-bound.md. Everything uses integer arithmetic.
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from functools import lru_cache
import io
import itertools
import math
from pathlib import Path

from extents import pack
from meeting_bound import COUNTS,cluster,histories,maximize
from replay import selections


def choose2(n):
    return n*(n-1)//2


def units(n):
    return math.lcm(*(choose2(k+1) for k in range(1,n)))


def components(events,window):
    """Consecutive gaps larger than W separate all possible meetings."""
    start=0
    for i in range(1,len(events)):
        if events[i][0]-events[i-1][0]>window:
            yield events[start:i]
            start=i
    if events:
        yield events[start:]


@lru_cache(maxsize=8192)
def charge(demand,floor,price,scale):
    """Minimum scaled cost plus credit for any partition into >=floor loads.

    For a fixed number of loads, balanced sizes minimize the number of
    pairs. Ignoring times and lane conflicts can only reduce this charge.
    """
    best=demand*scale
    for r in range(floor,demand+1):
        q,rem=divmod(demand,r)
        pairs=r*choose2(q)+q*rem
        best=min(best,r*scale+price*pairs)
    return best


def price_table(group,layers,experts,window):
    if window<0 or not group:raise ValueError("empty cohort or negative window")
    scale=units(len(group))
    table=[{} for _ in group[0]]
    aligned=relaxed=cost=parts=baseline=0
    for key,events in enumerate(histories(group,layers,experts)):
        layer,e=divmod(key,experts)
        for part in components(events,window):
            counts=Counter(t for t,lane in part)
            d=len(part)
            g=cluster(part,window)
            # Rounding the size-biased aligned multiplicity down (at an
            # integer, use the preceding slope) gives one valid price.
            k=max(1,(sum(m*m for m in counts.values())-1)//d)
            price=scale//choose2(k+1)
            if price*choose2(k+1)!=scale:raise ValueError("inexact price")
            for t in counts:table[t*layers+layer][1<<e]=price
            cost+=charge(d,g,price,scale)
            baseline+=sum(choose2(m) for m in counts.values())*price
            aligned+=len(counts)
            relaxed+=g
            parts+=1
    return table,dict(scale=scale,components=parts,aligned=aligned,relaxed=relaxed,
                      charge=cost,aligned_credit=baseline)


def ceiling(group,layers,experts,window):
    table,stats=price_table(group,layers,experts,window)

    def credit(i,mask):
        value=0
        while mask:
            bit=mask & -mask
            value+=table[i][bit]
            mask^=bit
        return value

    budget=states=pairs=0
    for left,right in itertools.combinations(group,2):
        optimum,_,visited=maximize(left,right,layers,window,credit)
        budget+=optimum
        states+=visited
        pairs+=1
    scale=stats["scale"]
    weighted=(stats["charge"]-budget+scale-1)//scale
    lower=max(stats["relaxed"],weighted)
    if budget<stats["aligned_credit"] or lower>stats["aligned"]:
        raise ValueError("pair bound excludes the aligned schedule")
    return dict(**stats,pairs=pairs,states=states,budget=budget,weighted=weighted,lower=lower)


def run(name,experts,layers,streams):
    rows,steps=pack(streams,experts,layers)
    for n in COUNTS:
        for start in range(0,len(rows)-n+1,n):
            stats=ceiling(rows[start:start+n],layers,experts,1)
            yield dict(model=name,agents=n,first=start,window=1,tokens=steps*n,**stats)


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--cache",type=Path,default=Path(".local/traces"))
    ap.add_argument("--out",type=Path,default=Path("results/trace/pairs.csv"))
    a=ap.parse_args()
    buf=io.StringIO()
    writer=None
    for source in selections(a.cache):
        for record in run(*source):
            if writer is None:
                writer=csv.DictWriter(buf,list(record),lineterminator="\n")
                writer.writeheader()
            writer.writerow(record)
            print(*(record[k] for k in ("model","agents","first","aligned","lower","relaxed")),flush=True)
    if a.out.exists():
        if a.out.read_text()!=buf.getvalue():raise ValueError("different result, use a fresh output")
    else:
        a.out.parent.mkdir(exist_ok=True,parents=True)
        with a.out.open("x") as f:f.write(buf.getvalue())
