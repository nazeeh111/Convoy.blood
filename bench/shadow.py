"""CPU replay of a control LRU with delayed materialization.

A routed operation is a tuple of global (layer * experts + id) keys, in
token-major, router-rank order. No lookahead, model or device access.
"""
from __future__ import annotations

import argparse
from collections import Counter,OrderedDict
import csv
from io import StringIO
from itertools import zip_longest
import json
from pathlib import Path

from lifetimes import lower_bound

ROOT=Path(__file__).resolve().parents[1]
POLICIES=("interleaved","shadow","eager","drain")
SUMS=("turns","dispatches","uses","destinations","loads","hits","tag_misses",
      "empty_insertions","late_loads","skips","shared_loads","idle","retirements","eviction_dispatches","control_floor")
PEAKS=("max_visit_gap","max_row_age","max_control_lead")


def need(ok,message):
    if not ok:raise ValueError(message)


def walk(streams,layers,capacity,stagger,policy,stats,audit=None):
    """Yield one event per owner visit. Only the currently visible row participates."""
    n=len(streams)
    need(1<=n<=16 and capacity>0 and layers>0 and all(streams),"invalid dimensions")
    need(policy in POLICIES,"unknown policy")
    shadow=policy in ("shadow","drain")
    share=policy!="interleaved"
    pos=[0]*n
    due=[8*(5*i%layers) if stagger else 0 for i in range(n)]
    ready=[None]*n
    work=[None]*n
    last=[0]*n
    started=[0]*n
    width=[0]*n
    tags=OrderedDict()
    now=cursor=finished=0
    turns=dispatches=uses=destinations=loads=hits=misses=empty=late=skips=shared=idle=retired=0
    max_gap=max_age=max_lead=assists=0
    while finished<n:
        for i,t in enumerate(due):
            if t is None or t>now:continue
            keys=streams[i][pos[i]]
            need(bool(keys),"empty row")
            # Preserve the first occurrence. One use can have several ranks.
            row=dict.fromkeys(keys,1) if len(keys)==len(set(keys)) else dict(Counter(keys))
            width[i]=len(row)
            ready[i]=row
            work[i]=row.copy() if shadow else row
            last[i]=started[i]=now
            due[i]=None
        for offset in range(n):
            owner=(cursor+offset)%n
            if ready[owner]:break
        else:
            following=min(t for t in due if t is not None)
            need(following>now,"no ready work")
            idle+=following-now
            now=following
            continue
        cursor=(owner+1)%n
        row=ready[owner]
        for key in row:
            if key in tags:break
        else:key=next(iter(row))
        turns+=1
        now+=1
        gap=now-last[owner]
        need(0<gap<=n,"cyclic service bound")
        max_gap=max(max_gap,gap)
        last[owner]=now
        target=pos[owner]
        cold=key not in tags
        if cold:
            misses+=1
            if len(tags)==capacity:
                victim,loaded=tags.popitem(last=False)
                if loaded and policy=="drain":
                    assisted=False
                    for i,pending in enumerate(work):
                        if not pending or victim not in pending:continue
                        if audit is not None:
                            for rank,k in enumerate(streams[i][pos[i]]):
                                if k==victim:audit(i,pos[i],rank,k,turns,False)
                        destinations+=pending.pop(victim)
                        uses+=1
                        assisted=True
                    if assisted:
                        assists+=1
                        dispatches+=1
                        hits+=1
            tags[key]=False
        else:tags.move_to_end(key)
        execute=key in work[owner]
        if shadow:del row[key]
        fetch=execute and not tags[key]
        release=[]
        if execute:
            dispatches+=1
            if fetch:
                loads+=1
                late+=int(not cold)
                tags[key]=True
            else:hits+=1
            consumers=0
            for i in (range(n) if share else (owner,)):
                pending=work[i]
                if not pending or key not in pending:continue
                if audit is not None:
                    for rank,k in enumerate(streams[i][pos[i]]):
                        if k==key:audit(i,pos[i],rank,k,turns,fetch)
                destinations+=pending.pop(key)
                consumers+=1
                if not shadow and not pending:release.append(i)
            need(consumers>0,"empty application")
            uses+=consumers
            shared+=int(fetch and consumers>1)
        else:
            skips+=1
            empty+=int(cold)
        if shadow and not row:release.append(owner)
        for i in release:
            need(not work[i] and not ready[i],"premature release")
            age=now-started[i]
            need(age<=n*width[i],"row age bound")
            max_age=max(max_age,age)
            retired+=1
            work[i]=ready[i]=None
            pos[i]+=1
            if pos[i]==len(streams[i]):finished+=1
            else:due[i]=now+((3*i+7*(pos[i]-1)+1)%5 if stagger else 0)
        need(0<=misses-loads==empty-late,"unfunded real load")
        max_lead=max(max_lead,misses-loads)
        yield now,owner,target,key,cold

    need(turns+assists==dispatches+skips and dispatches==hits+loads,"inconsistent counts")
    need(uses==sum(len(set(q)) for s in streams for q in s),"missing use")
    need(destinations==sum(len(q) for s in streams for q in s),"lost rank")
    need(retired==sum(map(len,streams)),"incomplete execution")
    if shadow:need(turns==uses,"missing control visit")
    stats.update(zip(SUMS,(turns,dispatches,uses,destinations,loads,hits,misses,
                           empty,late,skips,shared,idle,retired,assists,0),strict=True))
    stats.update(max_visit_gap=max_gap,max_row_age=max_age,max_control_lead=max_lead)


def replay(streams,layers,slots,stagger):
    results={p:{} for p in POLICIES}
    def run(policy):
        return walk(streams,layers,slots,stagger,policy,results[policy])
    events=[]
    for a,b,c in zip_longest(run("interleaved"),run("shadow"),run("drain")):
        need(a==b==c,"different reference or cache result")
        events.append(a)
    floor=lower_bound(events,layers,slots,stagger)
    need(results["drain"]["loads"]==floor<=results["shadow"]["loads"],"load optimum differs")
    for _ in run("eager"):pass
    for p in ("interleaved","shadow","drain"):results[p]["control_floor"]=floor
    return results


def swatch(path=ROOT/"results/swatch/recall.json"):
    data=json.loads(path.read_text())
    streams=[]
    for doc in data["reference"]:
        rows=[]
        for layer,route in zip(doc["layers"],doc["routes"],strict=True):
            need(0<=layer<3 and all(0<=e<8 for e in route),"invalid Swatch key")
            rows.append(tuple(8*layer+e for e in route))
        streams.append(rows)
    need(len(streams)==128,"missing Swatch task")
    return streams


def inputs(cache):
    from replay import selections
    from sweep_replay import pack
    yield "swatch",3,swatch()
    for tag,experts,layers,source in selections(cache):
        streams=pack(source,experts,layers)
        yield tag,layers,[[tuple(t%layers*experts+e for e in q) for t,q in enumerate(s)] for s in streams]


def rows(tag,layers,streams):
    for n in (1,2,4,8,min(16,len(streams))):
        for slots in (1,4,8,32):
            for stagger in (False,True):
                profiles={p:Counter() for p in POLICIES}
                cohorts=len(streams)//n
                for i in range(cohorts):
                    group=streams[i*n:(i+1)*n]
                    for p,stats in replay(group,layers,slots,stagger).items():
                        d=profiles[p]
                        for k in SUMS:d[k]+=stats[k]
                        for k in PEAKS:d[k]=max(d[k],stats[k])
                for p,data in profiles.items():
                    # Earlier releases change the lifetime system entirely.
                    if p=="eager":data["control_floor"]=None
                    yield dict(source=tag,agents=n,slots=slots,arrival="staggered" if stagger else "together",
                               cohorts=cohorts,policy=p,**data)


def render(records):
    out=StringIO()
    writer=csv.DictWriter(out,list(records[0]),lineterminator="\n")
    writer.writeheader()
    writer.writerows(records)
    return out.getvalue()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--cache",type=Path,default=ROOT/".local/traces")
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    records=[]
    for tag,layers,streams in inputs(args.cache):
        for row in rows(tag,layers,streams):
            records.append(row)
            if row["slots"]==8 and row["policy"]=="shadow":
                print(tag,row["agents"],row["arrival"],row["loads"],row["tag_misses"],flush=True)
    result=render(records)
    if args.out.is_symlink():raise ValueError("refuse linked output")
    if args.out.exists():
        need(result==args.out.read_text(),"replay differs")
    else:
        with args.out.open("x") as target:target.write(result)
    print(len(records),"profiles")


if __name__=="__main__":
    main()
