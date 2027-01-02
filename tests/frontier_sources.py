"""Recreate the bundled load/lead proofs. Optional input validation uses local traces only."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"bench"))

import frontier
from lead import Demand, certificate, exposure, verify
import pair_study


def marked(d, slots, limit, target, period):
    # Re-scan every gap for each separate certificate. No range updates.
    totals=[]
    for phase in (0,1):
        count=0
        for i in range(period):
            cuts=[2*k+phase for k in range(i,len(d.waves)-limit-1,period) if 2*k+phase]
            floor,gains=verify(d.waves,d.shortest,slots,limit,cuts)
            for v in sorted(gains.values(),reverse=True):
                if floor <= target:
                    break
                floor-=v
                count+=1
        totals.append(count)
    return max(totals)


def check(folder):
    rows=json.loads((ROOT/"results/trace/finite/runs.json").read_text())["runs"]
    expected={"olmoe": (24303,24244,14,33), "olmoe-2": (24773,24714,14,33),
              "granite": (7722,7711,20,22)}
    for name, (baseline, floor, lead, late) in expected.items():
        d, aligned, n, depth, minimum=frontier.bundled(name)
        target=aligned*95//100
        doc=frontier.answer(d,aligned,n,depth,8,target,None,minimum)
        assert aligned==baseline and doc["necessary_lead"]==lead
        limits=doc["bounds"]
        point, = [r for r in limits if r["lead"]==3]
        assert point["minimum_loads"]==floor and point["late_prefixes"]==late
        assert all(x["minimum_loads"]>=y["minimum_loads"] and
                   x["necessary_slots"]>=y["necessary_slots"] for x,y in zip(limits,limits[1:]))
        print(name,aligned,floor,lead,late,point["necessary_slots"],doc["sufficient_slots"],flush=True)
        if not folder:
            continue
        model=name.split("-")[0]
        start=16 if name.endswith("-2") else 0
        samples,layers,experts=pair_study.traces(folder,model)
        assert layers==depth
        lanes=[pair_study.route(t,experts,depth,"suffix") for t in samples[start:start+n]]
        ref,=[r for r in rows if (r["scope"],r["model"],r["start"],r["agents"])==("suffix",model,start,n)]
        assert pair_study.fingerprint(lanes,depth)==ref["packet"]
        full=Demand.collect(lanes)
        assert full.gaps==d.gaps and full.distinct==d.distinct and full.shortest==d.shortest
        assert full.cost(8)==aligned
        for level in range(depth+1):
            assert certificate(full,8,level)==certificate(d,8,level)
        for p in (1,depth-3,depth):
            assert marked(full,8,3,target,p)==exposure(d,8,3,target,p)
        fit=frontier.answer(full,aligned,n,depth,8,target,[0,3],minimum)
        capacity=fit["sufficient_slots"]
        assert full.cost(capacity)<=target<full.cost(capacity-1)
        print(f"verified against all original ranks and replayed the aligned target at {capacity} slots",flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--trace-dir",type=Path)
    check(p.parse_args().trace_dir)
