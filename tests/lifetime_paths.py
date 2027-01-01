"""Independently check zero-reload thresholds and concrete slot assignments."""
from __future__ import annotations

import itertools
import json
from pathlib import Path
import random
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
import audit_log
import cache_bound
import lifetime as lt


def demand_order(lanes):
    """Independent exact solver. Try any ready key, including cached ones."""
    positions=tuple(tuple(frozenset(row) for row in lane) for lane in lanes)
    all_keys=frozenset().union(*(row for lane in positions for row in lane))
    best={}
    def visit(todo):
        if not any(todo):
            return 0
        if todo in best:
            return best[todo]
        old=all_keys-frozenset().union(*(row for lane in todo for row in lane))
        # A key is resident exactly when there is both a past and a future
        # occurrence, assuming no reload. Count rows, not token repetitions.
        outstanding=[k for lane in todo for row in lane for k in row]
        live={x for x in outstanding if outstanding.count(x)<counts[x]}
        assert not live & old
        eligible=set().union(*(lane[0] for lane in todo if lane))
        optimum=len(all_keys)
        for k in eligible:
            remaining=[]
            for lane in todo:
                if lane and k in lane[0]:
                    rest=lane[0]-{k}
                    remaining.append((rest,*lane[1:]) if rest else lane[1:])
                else:
                    remaining.append(lane)
            optimum=min(optimum,max(len(live)+int(k not in live),visit(tuple(remaining))))
        best[todo]=optimum
        return optimum
    counts={x:sum(x in row for lane in positions for row in lane) for x in all_keys}
    return visit(positions)


def reachable(lanes,slots,lead=None):
    """Can any order work with this many slots? Forward boolean search.

    Track which current one-row keys have actually had a spare slot,
    independently from the reverse solver's costs and choices.
    """
    from collections import Counter
    uses=Counter(k for chain in lanes for row in chain for k in set(row))
    def states(lane):
        done=set()
        result=[]
        for i,group in enumerate(lane):
            here=set(group)
            later=set().union(*(set(row) for row in lane[i+1:]))
            result.append((done.copy(),here,later,{k for k in here if uses[k]==1}))
            done.update(here)
        return result+[(done,set(),set(),set())]
    X,Y=map(states,lanes)
    queue=[(0,0,False,False)]
    tried=set()
    while queue:
        i,j,x,y=queue.pop()
        if (i,j,x,y) in tried:
            continue
        tried.add((i,j,x,y))
        a,u,r,left=X[i]
        b,v,t,right=Y[j]
        if not (u or v):
            return True
        through=(a|b)&(r|t)
        spare=len(through)<slots
        if not spare and (u&v)-(a|b|r|t):
            continue
        for side,row,paid,need in ((0,u,x,left),(1,v,y,right)):
            if not row or (need and not (paid or spare)):
                continue
            if len((a|b|row)&(r|t))<=slots:
                if side:
                    if lead is None or not u or abs((j+1)-i)<=lead:
                        queue.append((i,j+1,x or spare,False))
                elif lead is None or not v or abs((i+1)-j)<=lead:
                    queue.append((i+1,j,False,y or spare))
    return False


def single_check(lanes,compare_exact=True):
    summary=lt.limits(lanes)
    n=len(lanes)
    if compare_exact:
        optimal=demand_order(lanes)
        assert summary["lower"]<=optimal<=summary["upper"],(lanes,optimal,summary)
    labels,outgoing,incoming=lt.dependencies(lanes)
    for k in labels:
        for v in labels:
            exists=(k!=v and any(any(v in b for b in lane[j+1:])
                                  for lane in lanes for j,row in enumerate(lane) if k in row))
            assert bool(outgoing[labels[k]] & (1<<labels[v])) == exists
            assert bool(incoming[labels[v]] & (1<<labels[k])) == exists
    if n==2:
        low,word=lt.two(*lanes)
        assert summary["lower"]==low==summary["upper"]==lt.replay(*lanes,word)
        assert reachable(lanes,low) and not reachable(lanes,low-1)
        optimal,gap,path=lt.balanced(*lanes)
        assert optimal==low and reachable(lanes,low,gap) and not reachable(lanes,low,gap-1)
        assert lt.lead(path)==gap
        for cap in (1,2):
            width,actual,path=lt.balanced(*lanes,cap)
            assert actual<=cap and lt.lead(path)==actual
            assert reachable(lanes,width,cap) and not reachable(lanes,width-1,cap)
            assert not reachable(lanes,width,actual-1)
        graph=lt.limits(lanes,cells=0)
        assert graph["lower"]<=low<=graph["upper"]
    return summary["exact"]


def reject(fn,*args):
    try:
        fn(*args)
    except ValueError:
        return
    raise AssertionError("bad schedule accepted")


def check():
    cases=tight=0
    alphabet=((0,),(1,),(0,1))
    chains=[x for d in (1,2,3) for x in itertools.product(alphabet,repeat=d)]
    for i,a in enumerate(chains):
        for b in chains[:i+1]:
            tight+=single_check((a,b))
            cases+=1
    rng=random.Random(746312)
    for i in range(320):
        n=2+i%3
        keys=rng.randint(2,6)
        lanes=[[tuple(rng.sample(range(keys),rng.randrange(1,min(4,keys+1))))
                for _ in range(rng.randint(1,6-n))] for _ in range(n)]
        tight+=single_check(lanes)
        cases+=1
    print(f"Checked {cases:,} exact minima against key-by-key schedules. {tight:,} tight intervals.",flush=True)
    # Keys shared only in a single pair of active rows still need a slot.
    a,b=[(0,), (0,1), (0,)],[(1,), (0,)]
    assert single_check([a,b])
    reject(lt.execute,[a],[(0,1)])
    reject(lt.execute,[a],[(0,0)])
    reject(lt.replay,a,b,"aaabb")
    reject(lt.replay,a,b,"XAAAB")
    reject(lt.replay,a,b,"ABBA")
    reject(lt.replay,a,b,"ABBBB")
    assert lt.two([(3,3,3)],[(3,)])[0]==1


def verify_width(lanes,slots):
    """Try every possible last-opening choice, with no degree pruning or forced moves."""
    order={}
    seen_by={}
    for lane in lanes:
        past=0
        for row in lane:
            here=0
            for key in row:
                index=order.setdefault(key,len(order))
                seen_by[index]=seen_by.get(index,0) | past
                here |= 1<<index
            past |= here
    all_keys=(1<<len(order))-1
    def frontier(unopened):
        return sum(bool(seen_by[i] & unopened) for i in range(len(order)) if not (unopened>>i)&1)
    memo=set()
    def extension(suffix):
        if len(order)-suffix.bit_count()<slots:
            return True
        if suffix in memo:
            return False
        memo.add(suffix)
        choices=[]
        available=all_keys^suffix
        while available:
            low=available&-available
            available-=low
            size=frontier(suffix|low)
            if size<slots:
                choices.append((size,suffix|low))
        return any(extension(s) for _,s in sorted(choices))
    return extension(0)


def published():
    import lifetime_report as report
    import csv
    files=report.outputs()
    for name,value in files.items():
        assert (report.STORE/name).read_bytes()==value.encode()
    table=list(csv.DictReader((report.STORE/"slots.csv").read_text().splitlines()))
    assert len(table)==272
    loose,refined=0,0
    for i,(source,arch,kind,rows) in enumerate(report.sources()):
        for n in range(1,17):
            row=table[i*16+n-1]
            assert (row["source"],row["arch"],row["precision"],int(row["lanes"]))==(source,arch,kind,n)
            if i>=15:
                assert arch=="qwen3moe" and kind=="F32"
            before=lt.limits(rows[:n],budget=0)
            lo,hi=int(row["lower"]),int(row["upper"])
            assert before["lower"]<=lo<=hi<=before["upper"]
            if i<15:
                assert row["exact"]=="True" and lo==hi
                if not before["exact"]:
                    refined+=1
                    partial=lt.limits(rows[:n],budget=1)
                    assert partial["lower"]<=lo<=partial["upper"]
                    loose+=not partial["exact"]
            assert not verify_width(rows[:n],lo-1)
            assert verify_width(rows[:n],hi)
        print("verified",source,"up to 16 requests",flush=True)
    assert refined and loose
    print("Verified",len(table),"thresholds by independent subset search.",refined,
          "fixture intervals closed by search.",flush=True)
    # An infeasibility argument must cover every feasible next key
    # unless an independently checkable dominance rule applies.
    reject(lt.check_failure,[0b10,0b01],1,{})
    reject(lt.check_failure,[0b10,0b01],1,{3:0})
    reject(lt.check_failure,[0,0],1,{3:None})
    reject(lt.check_failure,[0,0],1,{3:0,2:1,0:None})
    lt.check_failure([0b10,0b01],1,{3:None})
    assert lt.opening_test([0,0],1,0)==(None,0)


def examples():
    rows,shape,_=audit_log.capacity(ROOT)
    lanes=cache_bound.routes(rows,shape["experts"])
    slots,word=lt.two(*lanes)
    assert slots==83 and lt.replay(*lanes,word)==83
    assert reachable(lanes,83) and not reachable(lanes,82)
    for cap,required in ((1,85),(2,84),(3,83)):
        assert reachable(lanes,required,cap) and not reachable(lanes,required-1,cap)
        value,gap,balanced=lt.balanced(*lanes,cap)
        assert value==required and gap==cap and lt.replay(*lanes,balanced)==value
    assert lt.lead(word)==57
    report=lt.limits(lanes)
    assert report["aligned"]==86 and report["individual"]==60 and report["distinct"]==318
    assert report["exact"] and report["lower"]==report["upper"]==83
    assert lt.limits(lanes,cells=0)["lower"]==69
    print("Capacity walk uses 83 slots. No schedule at 82 slots reaches the last row.",flush=True)
    sets=json.loads((ROOT/"results/graphs/deadline-feedback.json").read_text())["references"]
    for name,total,individual,expect,aligned in (("cues",24,17,21,24),("language",23,18,20,22)):
        lanes=cache_bound.routes(sets[name],8)
        report=lt.limits(lanes)
        assert report["individual"]==individual and report["aligned"]==aligned and report["distinct"]==total
        assert report["lower"]==report["upper"]==expect and report["exact"]
        print(name,"16 lanes",expect,"slots required and attained.",flush=True)


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    check()
    examples()
    published()
