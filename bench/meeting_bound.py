"""Cold expert reads with causal request order and bounded token offsets.

A row is a layer of one generated position. Its top-k ranks may execute in
any order, but a request cannot reveal the next row before this one finishes.
All routes are fixed. No weights survive a dispatch. This is an offline model
of possible payload reuse, without storage, compute or latency assumptions.
"""
from __future__ import annotations

import argparse
import csv
import io
import itertools
from pathlib import Path
from typing import NamedTuple

from extents import pack
from replay import selections

WINDOWS=(0,1,2,4)
COUNTS=(1,2,4,8,12,16)


class Answer(NamedTuple):
    reads:int
    saved:int
    path:str
    states:int


def cluster(times,window):
    """Minimum groups for one key, ignoring order constraints between keys.

    Each sorted pair is (generated position, lane). A group has at most
    one item per lane and can span no more than window positions.
    """
    if window<0:
        raise ValueError("negative window")
    ends=[]
    last={}
    head=0
    for t,lane in times:
        while head<len(ends) and ends[head]<t:
            head+=1
        # Assign this occurrence to the earliest group that has not
        # already served its lane. A new group is anchored at t.
        j=max(head,last.get(lane,-1)+1)
        if j==len(ends):
            ends.append(t+window)
        last[lane]=j
    return len(ends)


def histories(group,layers,experts):
    events=[[] for _ in range(layers*experts)]
    for pos,rows in enumerate(zip(*group,strict=True)):
        layer=pos%layers
        token=pos//layers
        for lane,mask in enumerate(rows):
            while mask:
                bit=mask & -mask
                key=layer*experts+bit.bit_length()-1
                events[key].append((token,lane))
                mask^=bit
    return events


def replay_path(left,right,layers,window,answer):
    """Execute an optimizer witness. Charge the solo rows skipped by jumps."""
    i=j=0
    a,b=left[0],right[0]
    reads=saved=0
    for move in answer.path+".":
        if i%layers!=j%layers or abs(i-j)>window*layers:
            raise ValueError("not a legal meeting")
        overlap=a&b
        saved+=overlap.bit_count()
        reads+=overlap.bit_count()
        a^=overlap
        b^=overlap
        if move==".":
            reads+=a.bit_count()+b.bit_count()
            reads+=sum(x.bit_count() for x in left[i+1:])
            reads+=sum(x.bit_count() for x in right[j+1:])
            break
        if move not in "DAB":
            raise ValueError("unknown move")
        if move in "DA":
            step=layers if move=="A" else 1
            reads+=a.bit_count()+sum(x.bit_count() for x in left[i+1:i+step])
            i+=step
            a=left[i]
        if move in "DB":
            step=layers if move=="B" else 1
            reads+=b.bit_count()+sum(x.bit_count() for x in right[j+1:j+step])
            j+=step
            b=right[j]
    if (reads,saved)!=(answer.reads,answer.saved):
        raise ValueError("witness does not realize the reported objective")


def maximize(left,right,layers,window,credit=None):
    """Maximize shared credit. A key must have equal nonnegative credit
    at any two positions eligible to meet. The default gives one per key.
    """
    n=len(left)
    if not n or n!=len(right) or layers<1 or n%layers or window<0:
        raise ValueError("expected equal nonempty traces of complete tokens")
    span=window*layers
    states={(0,0):{(left[0],right[0]):(0,"")}}
    best=-1
    moves=""
    visited=0

    def put(i,j,a,b,score,path):
        layer=states.setdefault((i,j),{})
        if score>layer.get((a,b),(-1,None))[0]:
            layer[a,b]=score,path

    for i in range(n):
        for j in range(max(i%layers,i-span),min(n,i+span+1),layers):
            frontier=states.pop((i,j),{})
            for (a,b),(score,path) in frontier.items():
                visited+=1
                common=a&b
                score+=common.bit_count() if credit is None else credit(i,common)
                if score>best:
                    best,moves=score,path
                # D advances both rows. A and B advance one side a token
                # while the other retains just its unfinished ranks.
                if i+1<n and j+1<n:
                    put(i+1,j+1,left[i+1],right[j+1],score,path+"D")
                if i+layers<n and i+layers-j<=span:
                    put(i+layers,j,left[i+layers],b^common,score,path+"A")
                if j+layers<n and j+layers-i<=span:
                    put(i,j+layers,a^common,right[j+layers],score,path+"B")
    if states or best<0:
        raise ValueError("incomplete frontier traversal")
    return best,moves,visited


def two(left,right,layers,window):
    """Exact optimum for two requests, or two internally aligned cohorts."""
    best,moves,visited=maximize(left,right,layers,window)
    total=sum(x.bit_count() for x in itertools.chain(left,right))
    answer=Answer(total-best,best,moves,visited)
    replay_path(left,right,layers,window,answer)
    return answer


def union(sequences):
    combined=[0]*len(sequences[0])
    for sequence in sequences:
        for i,x in enumerate(sequence):
            combined[i]|=x
    return combined


def partitions(n):
    """Two balanced cuts plus each lane against all others, without complements."""
    indexes=set(range(n))
    seen=set()
    for subset in [set(range(n//2)),set(range(0,n,2)),*({i} for i in range(n))]:
        if 0 not in subset:subset=indexes-subset
        cut=tuple(sorted(subset))
        if len(subset)==n or cut in seen:continue
        seen.add(cut)
        yield cut


def cohort(group,layers,experts):
    n=len(group)
    aligned=sum(m.bit_count() for m in union(group))
    events=histories(group,layers,experts)
    demand=sum(map(len,events))
    cuts=[]
    for cut in partitions(n):
        a=union([group[i] for i in cut])
        b=union([group[i] for i in range(n) if i not in cut])
        cuts.append((a,b))
    previous_low=previous_high=aligned
    for window in WINDOWS:
        low=sum(cluster(times,window) for times in events)
        high=aligned
        jump_count=state_count=0
        for a,b in cuts:
            solution=two(a,b,layers,window)
            state_count+=solution.states
            if solution.reads<high:
                high=solution.reads
                jump_count=solution.path.count("A")+solution.path.count("B")
        if not (low<=high<=previous_high and low<=previous_low and
                (window or low==high==aligned)):
            raise ValueError("inconsistent bounds")
        previous_low,previous_high=low,high
        yield dict(agents=n,window=window,demand=demand,aligned=aligned,relaxed=low,
                   feasible=high,partitions=len(cuts),states=state_count,
                   jumps=jump_count,improved=int(high<aligned))


def run(name,experts,layers,streams):
    seq,steps=pack(streams,experts,layers)
    for n in COUNTS:
        if n>len(seq):continue
        groups=[list(cohort(seq[i:i+n],layers,experts)) for i in range(0,len(seq)-n+1,n)]
        for instances in zip(*groups,strict=True):
            acc={k:sum(r[k] for r in instances) for k in
                 ("demand","aligned","relaxed","feasible","partitions","states","jumps","improved")}
            yield dict(model=name,agents=n,window=instances[0]["window"],groups=len(groups),
                       tokens=steps*n*len(groups),**acc)


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--cache",type=Path,default=Path(".local/traces"))
    ap.add_argument("--out",type=Path,default=Path("results/trace/meetings.csv"))
    a=ap.parse_args()
    buf=io.StringIO()
    writer=None
    for source in selections(a.cache):
        for rec in run(*source):
            if writer is None:
                writer=csv.DictWriter(buf,list(rec),lineterminator="\n")
                writer.writeheader()
            writer.writerow(rec)
            print(*(rec[k] for k in ("model","agents","window","aligned","feasible","relaxed")),flush=True)
    if a.out.exists():
        if a.out.read_text()!=buf.getvalue():raise ValueError("different result, use a fresh output")
    else:
        a.out.parent.mkdir(exist_ok=True,parents=True)
        with a.out.open("x") as f:f.write(buf.getvalue())
