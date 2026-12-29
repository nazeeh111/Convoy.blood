"""Independent private schedule and lifetime accounting, no trace files needed."""
from collections import Counter
import csv
import json
from itertools import product
from pathlib import Path
import random
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from shadow import walk,swatch,rows,render
from lifetimes import windows,disjoint


def independent(streams,layers,slots,skew):
    # No sharing. The history of references determines hits by stack distance.
    # The last touch is most recent, irrespective of whether bytes were fetched.
    rows=[[[*dict.fromkeys(row)] for row in s] for s in streams]
    index=[0]*len(rows)
    due=[8*((i*5)%layers) if skew else 0 for i in range(len(rows))]
    service=list(range(len(rows)))
    events=[]
    mru=[]
    tick=0
    while service:
        candidates=[i for i in service if due[i]<=tick]
        if not candidates:
            tick+=1
            continue
        i=candidates[0]
        split=service.index(i)
        service=service[split+1:]+service[:split]+[i]
        j=index[i]
        row=rows[i][j]
        key=min(row,key=lambda k:k not in mru)
        tick+=1
        events.append((tick,i,j,key,key not in mru))
        mru=([key]+[k for k in mru if k!=key])[:slots]
        row.remove(key)
        if not row:
            index[i]+=1
            if index[i]==len(rows[i]):service.remove(i)
            elif skew:due[i]=tick+(3*i+7*j+1)%5
    return events


def check_windows(streams,layers,capacity,skew,expected,enumerate_all):
    delivered=[]
    stats={}
    trace=list(walk(streams,layers,capacity,skew,"drain",stats,lambda *e:delivered.append(e)))
    assert trace==expected
    # Determine admission and deadlines without using the lifetime builder.
    first={}
    last={}
    deadline={}
    for clock,i,j,k,_ in expected:
        deadline[i,j,k]=clock
        first[i,j]=min(first.get((i,j),clock),clock)
        last[i,j]=clock
    admitted={}
    for i,j in first:
        if j==0:admitted[i,j]=1+(8*((5*i)%layers) if skew else 0)
        else:admitted[i,j]=last[i,j-1]+1+((3*i+7*(j-1)+1)%5 if skew else 0)
        assert admitted[i,j]<=first[i,j]
    # A set of all uses covered by each individual paid lifetime. At each
    # control turn the old occupant remains available through eviction.
    resident={}
    active={}
    lifetimes={}
    uses={}
    delivered_by_turn={}
    for i,j,rank,key,turn,fetch in delivered:
        assert streams[i][j][rank]==key
        assert admitted[i,j]<=expected[turn-1][0]<=deadline[i,j,key]
        delivered_by_turn.setdefault(turn,set()).add((i,j,key,fetch))
    assert sorted(e[:4] for e in delivered)==sorted((i,j,r,k) for i,s in enumerate(streams)
                                                    for j,row in enumerate(s) for r,k in enumerate(row))
    paid=set()
    victim_work=0
    for t,(clock,i,j,k,cold) in enumerate(expected,1):
        evicted=None
        if cold:
            if len(resident)==capacity:
                evicted=min(resident,key=resident.get)
                del resident[evicted]
            active[k]=t
            lifetimes.setdefault(k,[]).append(t)
        resident[k]=t
        uses.setdefault(k,[]).append((admitted[i,j],clock))
        touched=set()
        for lane,row,key,fetch in delivered_by_turn.get(t,()):
            assert key==k or key==evicted
            born=active[key]
            if key not in touched:
                assert (born not in paid)==fetch
                if key==evicted:
                    assert not fetch
                    victim_work+=1
                paid.add(born)
                touched.add(key)
        if evicted is not None:del active[evicted]
    assert stats["eviction_dispatches"]==victim_work and stats["loads"]==len(paid)
    # Exhaustive tiny version uses explicit eligible owner ticks for every
    # demand and every possible subset of materialized tag lifetimes.
    floor=0
    for k,size,intervals in windows(expected,layers,capacity,skew):
        assert size==len(lifetimes[k]) and len(intervals)==len(uses[k])
        count=disjoint(intervals)
        floor+=count
        if not enumerate_all:continue
        eligible=[set() for _ in uses[k]]
        slots=[]
        owner=-1
        for clock,_,_,key,cold in expected:
            if cold and key==k:owner+=1
            if key==k or k in slots:
                for index,(start,end) in enumerate(uses[k]):
                    if start<=clock<=end:eligible[index].add(owner)
            slots=([key]+[v for v in slots if v!=key])[:capacity]
        assert eligible==[set(range(start,end+1)) for start,end in intervals]
        optimum=min(mask.bit_count() for mask in range(1<<size)
                    if all(any(mask>>number&1 for number in values) for values in eligible))
        assert optimum==count
    assert floor==stats["loads"]
    assert stats["dispatches"]==len({(e[3],e[4]) for e in delivered})
    return stats


def check(streams,layers,capacity,skew,enumerate_all=False):
    expected=independent(streams,layers,capacity,skew)
    ranks=sorted((i,j,r,k) for i,s in enumerate(streams) for j,row in enumerate(s) for r,k in enumerate(row))
    summaries={}
    for policy in ("interleaved","shadow","eager"):
        deliveries=[]
        totals={}
        def delivered(*entry):deliveries.append(entry)
        events=list(walk(streams,layers,capacity,skew,policy,totals,delivered))
        if policy!="eager":assert events==expected
        assert sorted(row[:4] for row in deliveries)==ranks
        assert all(key==events[turn-1][3] for i,j,r,key,turn,fetch in deliveries)
        assert totals["uses"]==len({(i,j,k) for i,j,r,k in ranks})
        assert totals["destinations"]==len(ranks)
        assert totals["max_visit_gap"]<=len(streams)
        assert totals["max_row_age"]<=len(streams)*max(len(set(row)) for s in streams for row in s)
        assert totals["loads"]==len({t for i,j,r,k,t,f in deliveries if f})
        assert totals["dispatches"]==len({t for i,j,r,k,t,f in deliveries})
        assert totals["dispatches"]+totals["skips"]==len(events)
        assert totals["tag_misses"]==sum(int(e[-1]) for e in events)
        if policy!="shadow":
            assert totals["loads"]==totals["tag_misses"]
            assert totals["late_loads"]==totals["skips"]==totals["empty_insertions"]==0
        else:
            # Every interval containing numeric work gets a read on exactly
            # its first use. A stale slot must never be treated as a hit.
            born={}
            paid=set()
            used={t for i,j,r,k,t,f in deliveries}
            fetched={t for i,j,r,k,t,f in deliveries if f}
            private={(i,j,k) for i,j,r,k in ranks}
            grouped={}
            for i,j,r,k,t,f in deliveries:grouped.setdefault(t,set()).add((i,j,k))
            for t,(_,i,j,k,cold) in enumerate(expected,1):
                if cold:born[k]=t
                assert (t in used)==((i,j,k) in private)
                if t in used:
                    assert (t in fetched)==(born[k] not in paid)
                    paid.add(born[k])
                    private.difference_update(grouped[t])
            assert not private
            assert totals["late_loads"]==sum(not expected[t-1][-1] for t in fetched)
            assert totals["empty_insertions"]==sum(e[-1] and t not in used for t,e in enumerate(expected,1))
            assert totals["loads"]==len(paid)
        summaries[policy]=totals
    summaries["drain"]=check_windows(streams,layers,capacity,skew,expected,enumerate_all)
    assert summaries["drain"]["loads"]<=summaries["shadow"]["loads"]
    return summaries


def capacity_checks():
    # This check uses two recorded router traces from a real capacity run.
    # The 36.23 GB model is neither regenerated nor read.
    folder=ROOT/"results/capacity"
    oracle=json.loads((folder/"independent.json").read_text())["reference"]
    streams=[[tuple(224*layer+id for id in ids)
              for layer,ids in zip(q["layers"],q["routes"],strict=True)] for q in oracle]
    assert sum(len(set(q)) for seq in streams for q in seq)==571
    assert sum(len(set(x+y)) for x,y in zip(*streams,strict=True))==450
    for stagger,counts in ((False,[566,564,560,494]),(True,[571,571,571,526])):
        for size,private in zip((1,4,8,32),counts,strict=True):
            results=check(streams,28,size,stagger)
            assert results["shadow"]["loads"]==results["interleaved"]["loads"]==private
            assert results["drain"]["loads"]==private-(2 if not stagger and size in (4,32) else 0)
            assert all(z["destinations"]==714 for z in results.values())
    print("two capacity traces, 714 ranks, four slot budgets, two arrival profiles")


def published():
    # Cross-check aligned private-turn sharing against the much earlier
    # per-wave union replay. Fixed top-8 rows finish in the same cycle.
    folder=ROOT/"results/trace"
    union=Counter()
    with (folder/"waves.csv").open() as f:
        for x in csv.DictReader(f):
            if x["skew"]=="0" and x["slots"]=="0":
                union[x["model"],x["agents"]]+=int(x["union"])
    matched=references=destinations=groups=0
    grid={}
    with (folder/"shadow.csv").open() as f:
        for x in csv.DictReader(f):
            tag,n,slots,a,p=(x[k] for k in ("source","agents","slots","arrival","policy"))
            key=(tag,int(n),int(slots),a,p)
            assert key not in grid
            load=int(x["loads"])
            grid[key]=load
            destinations+=int(x["destinations"])
            if p=="interleaved":
                references+=int(x["turns"])
                groups+=int(x["cohorts"])
            if (tag,n) in union and a=="together" and p in ("shadow","drain"):
                assert union[tag,n]==load==int(x["control_floor"])==int(x["dispatches"])
                matched+=1
    assert (len(grid),matched,references,destinations,groups)==(480,80,6944648,32448512,2720)
    failed=[]
    for tag,n in (("olmoe",16),("granite",12)):
        for arrival in ("together","staggered"):
            key=(tag,n,8,arrival)
            private=grid[key+("interleaved",)]
            if grid[key+("shadow",)]*10>private*9:
                failed.append(key)
                assert grid[key+("drain",)]*10>private*9
    assert failed==[("granite",12,8,"staggered")]
    original=(folder/"shadow.csv").read_text().splitlines(keepends=True)
    saved="".join(line for i,line in enumerate(original) if i==0 or line.startswith("swatch,"))
    assert saved==render(list(rows("swatch",3,swatch())))
    print("80 aligned comparisons independently reproduced and 160 Swatch profiles replayed")


def main():
    # Lane 2 borrows key zero on turn 1. Lane 1 evicts it on turn 2.
    # Lane 2 creates an empty tag on turn 3. Lane 0 needs real bytes on turn 4.
    tiny=[[(0,),(0,)],[(1,)],[(0,)]]
    tiny_runs=check(tiny,1,1,False,True)
    case=tiny_runs["shadow"]
    assert (case["loads"],case["late_loads"],case["empty_insertions"],case["skips"])==(3,1,1,1)
    assert tiny_runs["drain"]["loads"]==2 and tiny_runs["drain"]["eviction_dispatches"]==1
    count=0
    choices=((0,),(1,),(0,1),(1,0),(1,1,0))
    for a,b,c,d in product(choices,repeat=4):
        for capacity,skew in product((1,2),(False,True)):
            check([[a,b],[c,d]],2,capacity,skew,True)
            count+=1
    rng=random.Random(27146)
    for _ in range(160):
        n=rng.randint(1,16)
        l=rng.randint(1,6)
        streams=[[tuple(9*(j%l)+rng.randrange(9) for _ in range(rng.randint(1,12)))
                  for j in range(rng.randint(1,8))] for i in range(n)]
        check(streams,l,rng.randint(1,16),rng.choice([False,True]))
    sample=check(swatch()[:16],3,4,True)
    assert sample["shadow"]["loads"]<sample["interleaved"]["loads"]<sample["eager"]["loads"]
    assert sample["shadow"]["late_loads"]>0
    assert sample["drain"]["loads"]<sample["shadow"]["loads"]
    print(count,"exhaustive cases, 160 variable workloads, 4,512 Swatch rank destinations per policy")
    capacity_checks()
    published()


if __name__=="__main__":main()
