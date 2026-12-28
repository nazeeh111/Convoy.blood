"""Replay history-only proposals against observed greedy Granite tokens.

We never invent the router choices of a rejected continuation. The layered
unions for an ordinary verifier are interval-valued. A verifier restricted to
the primary frontier can stop at the first missing rank without these guesses.
"""
from __future__ import annotations
import argparse
from collections import Counter
import csv
from functools import lru_cache
import io
import json
from pathlib import Path
import tarfile

from replay import fetch
from extents import split_runs

LAYERS=24
EXPERTS=32
TOP=8
SPAN=4
BEGIN=4
END=15 # The last observed token is the final next-token label.


def histories(cache):
    records={}
    with tarfile.open(fileobj=fetch(cache,"cache.tar.gz"),mode="r|gz") as archive:
        for entry in archive:
            if (not entry.isfile() or "/repetition-1/traces/" not in entry.name
                    or not entry.name.endswith(".jsonl")):continue
            reader=map(json.loads,archive.extractfile(entry))
            meta=next(reader)
            assert meta["model_id"]=="ibm-granite/granite-3.1-1b-a400m-instruct"
            assert "greedy" in meta["capture_method"]
            tokens={}
            route={}
            for event in reader:
                pos=event["token_position"]
                token=event["token_id"]
                assert tokens.setdefault(pos,token)==token and isinstance(token,int)
                if event["phase"]!="generated":continue
                layer=event["layer"]
                ids=event["selected_experts"]
                assert len(set(ids))==len(ids)==TOP and 0<=min(ids)<=max(ids)<EXPERTS
                assert (pos,layer) not in route
                route[pos,layer]=sum(1<<i for i in ids)
            assert sorted(tokens)==list(range(len(tokens)))
            start=min(p for p,l in route)
            steps=len(tokens)-start
            assert steps>END and len(route)==steps*LAYERS
            order=[tokens[i] for i in range(len(tokens))]
            waves=[tuple(route[p,l] for l in range(LAYERS)) for p in range(start,len(tokens))]
            name=Path(entry.name).stem
            assert name not in records
            records[name]=(order[:start],order[start:],waves)
    assert len(records)==12
    return [records[k] for k in sorted(records)]


def propose(history,minimum,limit):
    """The most recent occurrence of the longest matching suffix, in one lane."""
    if not limit:return []
    view=history[-2048:]
    size=len(view)
    for length in range(min(16,size-1),minimum-1,-1):
        needle=view[-length:]
        for end in range(size-1,length-1,-1):
            if view[end-length:end]==needle:
                return view[end:end+limit]
    return []


def cost(mask,width):
    return sum((length+width-1)//width for length in split_runs(mask))


@lru_cache(maxsize=4096)
def extremes(mask,experts,budget,width):
    """Exact extrema over all supersets adding at most budget distinct keys.

    More keys can REDUCE range count by bridging a gap. The state consists
    of the new IDs already spent and the unfinished run modulo read width.
    """
    if budget==0 or mask.bit_count()==experts:
        value=cost(mask,width)
        return value,value
    state={(0,0):(0,0)}
    for k in range(experts):
        known=(mask>>k)&1
        nxt={}
        for (spent,run),(low,high) in state.items():
            for used in ((1,) if known else (0,1)):
                new=spent+used-known
                if new>budget:continue
                key=(new,(run+1)%width if used else 0)
                add=int(used and run==0)
                old=nxt.get(key,(experts+1,-1))
                nxt[key]=min(old[0],low+add),max(old[1],high+add)
        state=nxt
    return min(x[0] for x in state.values()),max(x[1] for x in state.values())


def unite(union,route):
    for i,mask in enumerate(route):union[i]|=mask


def simulate(group,kind,minimum):
    cursor=[BEGIN]*len(group)
    counters=Counter()
    while min(cursor)<END:
        primary=[0]*LAYERS
        active=[i for i,pos in enumerate(cursor) if pos<END]
        for i in active:unite(primary,group[i][2][cursor[i]])
        known=primary.copy()
        unknown=0
        counters["rounds"]+=1
        for i in active:
            prompt,ids,routes=group[i]
            pos=cursor[i]
            guess=propose(prompt+ids[:pos+1],minimum,min(3,END-pos-1)) if kind!="single" else []
            counters["proposed"]+=len(guess)
            match=0
            for d,tok in enumerate(guess,1):
                if tok!=ids[pos+d]:break
                if kind=="covered" and any(mask&~primary[k] for k,mask in enumerate(routes[pos+d])):
                    counters["blocked_prefixes"]+=1
                    break
                unite(known,routes[pos+d])
                match+=1
            if kind=="full":unknown+=len(guess)-match
            counters["matched"]+=match
            counters["primary_steps"]+=1
            cursor[i]+=match+1
        if kind=="covered" and primary!=known:raise AssertionError("draft introduced a key")
        counters["unobserved_rows"]+=unknown
        for mask in known:
            size=mask.bit_count()
            assert TOP<=size<=EXPERTS
            budget=min(EXPERTS-size,TOP*unknown)
            lo,hi=extremes(mask,EXPERTS,budget,SPAN)
            counters["min_keys"]+=size
            counters["max_keys"]+=size+budget
            counters["min_ranges"]+=lo
            counters["max_ranges"]+=hi
    assert min(cursor)==max(cursor)==END
    assert counters["primary_steps"]+counters["matched"]==len(group)*(END-BEGIN)
    return counters


def run(cache):
    data=histories(cache)
    rows=[]
    for n in range(1,len(data)+1):
        groups=len(data)//n
        for kind,minimum in [("single",0),("full",1),("covered",1),("full",3),("covered",3)]:
            sums=Counter()
            for first in range(0,len(data)-n+1,n):
                sums.update(simulate(data[first:first+n],kind,minimum))
            row=dict(agents=n,groups=groups,policy=kind,min_suffix=minimum,
                     transitions=n*groups*(END-BEGIN))
            for field in ("rounds","primary_steps","proposed","matched","blocked_prefixes","unobserved_rows",
                          "min_keys","max_keys","min_ranges","max_ranges"):
                row[field]=sums[field]
            rows.append(row)
    buf=io.StringIO()
    out=csv.DictWriter(buf,list(rows[0]),lineterminator="\n")
    out.writeheader()
    out.writerows(rows)
    return buf.getvalue()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--cache",type=Path,default=Path(".local/traces"))
    parser.add_argument("--out",type=Path,default=Path("build/runs/draft-replay.csv"))
    args=parser.parse_args()
    data=run(args.cache)
    if args.out.exists():
        if args.out.read_text()!=data:raise ValueError("replay differs")
    else:
        args.out.parent.mkdir(exist_ok=True,parents=True)
        with args.out.open("x") as f:f.write(data)
    for row in csv.DictReader(io.StringIO(data)):
        if row["agents"] in ("1","4","12"):print(*row.values())
