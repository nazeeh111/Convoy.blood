"""Test one frozen cache decision on later OLMoE positions with real rank order."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
from pathlib import Path

from replay import selections
from sweep_replay import COSTS,pack,simulate

PRIMARY=tuple((16,profile,64,4,d) for profile in ("burst","stagger") for d in (0,32))
OTHER=((1,"stagger",64,4,0),(4,"stagger",64,4,0),(8,"stagger",64,4,0),
       (16,"stagger",8,4,0),(16,"stagger",64,1,0))


class FrequencyMRU:
    def __init__(self,layers,experts):
        self.experts=experts
        self.counts=bytearray(layers*experts)
        self.visits=0

    def index(self,key):
        return key[0]*self.experts+key[1]

    def observe(self,key):
        i=self.index(key)
        self.counts[i]=min(255,self.counts[i]+1)
        self.visits+=1
        if self.visits%len(self.counts)==0:
            self.counts=bytearray(x>>1 for x in self.counts)

    def reserve(self,cache,count):
        # cache runs from oldest to newest. Sort stably by ascending
        # score after reversing it. No future rows participate.
        return sorted(reversed(cache),key=lambda k:self.counts[self.index(k)])[:count]


class Delivery:
    """Reject missing, repeated and misaddressed destination writes."""
    def __init__(self,sequences,layers,top):
        self.sequences=sequences
        self.layers=layers
        self.top=top
        self.seen=[bytearray(len(r)*top) for r in sequences]

    def append(self,event):
        lane,pos,rank,layer,key=event
        if not (0<=lane<len(self.sequences) and 0<=pos<len(self.sequences[lane])
                and 0<=rank<self.top and layer==pos%self.layers
                and self.sequences[lane][pos][rank]==key):
            raise ValueError("wrong destination")
        i=pos*self.top+rank
        if self.seen[lane][i]:raise ValueError("duplicate destination")
        self.seen[lane][i]=1

    def verify(self):
        if any(0 in v for v in self.seen):raise ValueError("missing destination")


def run(cache):
    name,e,l,streams=next(selections(cache))
    if (name,e,l)!=("olmoe",64,16):raise ValueError("unexpected model")
    selected=[i for i,rows in streams.items() if len(rows)>=68][:32]
    if len(selected)!=32:raise ValueError("incomplete holdout")
    # pack excludes the first four steps of its input. Never access the
    # first study's positions 4..35 as demands or as initial history.
    traces=pack({i:streams[i][32:68] for i in selected},e,l)
    if not all(len(t)==32*l for t in traces):raise ValueError("wrong suffix length")
    for n,profile,slots,width,slack in PRIMARY+OTHER:
        for start in range(0,32,n):
            group=traces[start:start+n]
            payload=b"".join(bytes(row) for lane in group for row in lane)
            fingerprint=hashlib.sha256(payload).hexdigest()
            inputs="-".join(str(i) for i in selected[start:start+n])
            for policy in ("lru","frequency_mru"):
                check=Delivery(group,l,8)
                cache_rule=FrequencyMRU(l,e) if policy!="lru" else None
                record=simulate(group,l,COSTS[profile],slots=slots,width=width,slack=slack,
                                replacement=cache_rule,audit=check)
                check.verify()
                if cache_rule and record["hits"]+record["fetches"]!=cache_rule.visits:
                    raise ValueError("counter updates do not match dispatches")
                yield dict(agents=n,profile=profile,slots=slots,width=width,sweep_turns=slack,
                           first=start,requests=inputs,positions="36-67",routes=fingerprint,
                           policy=policy,**record)


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--cache",type=Path,default=Path(".local/traces"))
    ap.add_argument("--out",type=Path,default=Path("results/trace/holdout.csv"))
    a=ap.parse_args()
    buf=io.StringIO()
    writer=None
    for row in run(a.cache):
        if writer is None:
            writer=csv.DictWriter(buf,list(row),lineterminator="\n")
            writer.writeheader()
        writer.writerow(row)
        print(*(row[k] for k in ("agents","profile","slots","width","sweep_turns","first","policy","fetches")),flush=True)
    if a.out.exists():
        if a.out.read_text()!=buf.getvalue():raise ValueError("different result, choose a fresh output")
    else:
        a.out.parent.mkdir(parents=True,exist_ok=True)
        with a.out.open("x") as f:f.write(buf.getvalue())
