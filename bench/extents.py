"""Count the opportunity to read consecutive requested expert IDs together.

A wave is a fixed set of parked rows. This experiment has no retention across
waves. Within each wave, every requested expert is read exactly once. Only
neighboring rows of the same tensor may be combined, with no holes allowed.
"""
from __future__ import annotations

import argparse
import csv
import io
from pathlib import Path

from replay import selections

WIDTHS=(1,2,4,8,16)


def split_runs(mask):
    """Lengths of the maximal runs of set bits, in increasing order."""
    while mask:
        mask //= mask & -mask
        length = (mask ^ (mask+1)).bit_length()-1
        yield length
        mask >>= length


def anchored(mask, owner, width):
    """The canonical increasing-ID partition containing the requested owner."""
    if width<1 or owner<0 or not (mask>>owner)&1:
        raise ValueError("expected a demanded position and positive width")
    start = owner
    while start>0 and (mask>>(start-1))&1:
        start -= 1
    lo = owner-(owner-start)%width
    hi = lo+1
    while hi-lo<width and (mask>>hi)&1:
        hi += 1
    return ((1<<(hi-lo))-1)<<lo


def pack(streams, experts, layers):
    steps=min(32,min(map(len,streams.values()))-4)
    if steps<=0:
        raise ValueError("no generated suffix")
    rows=[]
    for sequence in streams.values():
        keys=[]
        for step in sequence[4:steps+4]:
            if len(step)!=layers:raise ValueError("wrong layer count")
            for ids in step:
                if not (len(ids)==len(set(ids))==8 and 0<=min(ids)<=max(ids)<experts):
                    raise ValueError("invalid route")
                keys.append(sum(1<<e for e in ids))
        rows.append(keys)
    return rows,steps


def counts(name,experts,layers,streams):
    rows,steps=pack(streams,experts,layers)
    for n in range(1,min(16,len(rows))+1):
        groups=len(rows)//n
        for skew in (0,1):
            offsets=[(i*5)%layers if skew else 0 for i in range(n)]
            hist=[0]*(experts+1)
            for g in range(groups):
                cohort=rows[g*n:(g+1)*n]
                for t in range(steps*layers+max(offsets)):
                    wave={}
                    for sequence,offset in zip(cohort,offsets):
                        pos=t-offset
                        if 0<=pos<len(sequence):
                            l=pos%layers
                            wave[l]=wave.get(l,0)|sequence[pos]
                    for mask in wave.values():
                        for length in split_runs(mask):hist[length]+=1
            tokens=groups*n*steps
            demand=tokens*layers*8
            union=sum(i*x for i,x in enumerate(hist))
            for width in WIDTHS:
                calls=sum(((i+width-1)//width)*x for i,x in enumerate(hist))
                yield dict(model=name,agents=n,skew=skew,tokens=tokens,width=width,
                           demand=demand,experts_fetched=union,ranges_per_tensor=calls)


def run(cache):
    rows=[]
    for source in selections(cache):
        rows.extend(counts(*source))
        print(source[0],len(rows),"cumulative rows",flush=True)
    text=io.StringIO()
    out=csv.DictWriter(text,list(rows[0]),lineterminator="\n")
    out.writeheader()
    out.writerows(rows)
    return text.getvalue()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--cache",type=Path,default=Path(".local/traces"))
    parser.add_argument("--out",type=Path,default=Path("build/runs/extents.csv"))
    args=parser.parse_args()
    data=run(args.cache)
    if args.out.exists():
        if args.out.read_text()!=data:raise ValueError("existing counts differ")
    else:
        args.out.parent.mkdir(exist_ok=True,parents=True)
        with args.out.open("x") as out:out.write(data)
    print("Model  agents  skew  width  reduction vs single-key fanout")
    for r in csv.DictReader(io.StringIO(data)):
        if int(r["agents"]) in (1,8,12,16) and int(r["width"]) in (2,4,8):
            delta=1-int(r["ranges_per_tensor"])/int(r["experts_fetched"])
            print(r["model"],r["agents"],r["skew"],r["width"],f"{delta:.2%}")
