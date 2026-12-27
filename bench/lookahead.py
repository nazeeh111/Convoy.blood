"""Transfer sensitivity for hypothetical verification of several target positions.

No drafting, acceptance simulation or timing. Preserve every observed target
rank and layer, but allow the same layer of a consecutive block to run together.
"""
import argparse
from collections import Counter
import csv
import io
from pathlib import Path

from replay import lru, selections


def blocks(group, experts, layers, steps, width):
    if steps%width:
        raise ValueError("partial verification block")
    for start in range(0,steps,width):
        for layer in range(layers):
            yield [layer*experts+e
                   for t in range(start,start+width)
                   for stream in group
                   for e in stream[t][layer]]


def records(name,experts,layers,streams):
    steps=min(32,min(map(len,streams.values()))-4)
    rows=[s[4:4+steps] for s in streams.values()]
    if steps<4 or steps%4:
        raise ValueError("expected common suffix divisible by four")
    for n in range(1,min(16,len(rows))+1):
        totals=Counter()
        groups=len(rows)//n
        for g in range(groups):
            group=rows[g*n:g*n+n]
            target=None
            for width in (1,2,4):
                waves=list(blocks(group,experts,layers,steps,width))
                demand=Counter(key for wave in waves for key in wave)
                if width==1:target=demand
                if demand!=target or demand.total()!=n*steps*layers*8:
                    raise ValueError("changed route demand")
                for cap in (0,8,64):
                    totals[width,cap]+=lru(waves,cap,True)
        for cap in (0,8,64):
            for width in (2,4):
                yield dict(model=name,agents=n,groups=groups,positions=n*steps*groups,
                           slots=cap,block=width,single_reads=totals[1,cap],
                           block_reads=totals[width,cap])


def render(cache):
    rows=[row for source in selections(cache) for row in records(*source)]
    buf=io.StringIO()
    output=csv.DictWriter(buf,list(rows[0]),lineterminator="\n")
    output.writeheader()
    output.writerows(rows)
    return buf.getvalue()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--cache",type=Path,default=Path(".local/traces"))
    parser.add_argument("--out",type=Path,default=Path("build/runs/lookahead.csv"))
    args=parser.parse_args()
    content=render(args.cache)
    args.out.parent.mkdir(exist_ok=True,parents=True)
    if args.out.exists():
        if args.out.read_text()!=content:raise ValueError("output differs from current replay")
    else:
        with args.out.open("x") as f:f.write(content)
    print("model, agents, block width, read ratio (8 slots)")
    for row in csv.DictReader(io.StringIO(content)):
        if row["agents"] in ("1","4","8","12","16") and row["slots"]=="8":
            print(row["model"],row["agents"],row["block"],
                  f'{int(row["block_reads"])/int(row["single_reads"]):.2%}')
