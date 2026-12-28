"""Check work conservation and compare bounded ordering on the frozen replay."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def validate(path):
    sources = json.loads((ROOT/"results/trace/sources.json").read_text())["traces"]
    costs = {"stagger":(8,16),"burst":(8,16),"cheap":(1,0),"slow_graph":(8,16)}
    controls = [(8,1,0,"interleaved"),(8,4,0,"convoy"),(8,4,32,"convoy")]
    extra = [(8,4,8,"convoy"),(8,4,128,"convoy")]
    extra += [(slots,width,d,"convoy") for slots,width in ((8,1),(64,4)) for d in (0,32)]
    expected = {(m,n,p,c,w,d,mode) for m,v in sources.items()
                for n in (1,4,8,12,16) if n<=len(v["order"])
                for p in costs for c,w,d,mode in controls+(extra if p=="stagger" else [])}
    rows = {}
    with path.open() as f:
        for record in csv.DictReader(f):
            r = {k:(s if k in ("model","profile","mode") else int(s)) for k,s in record.items()}
            key = tuple(r[k] for k in ("model","agents","profile","slots","width","sweep_turns","mode"))
            require(key in expected,"duplicate or extra configuration")
            expected.remove(key)
            m,n,p,c,w,d,mode = key
            source = sources[m]
            k = source["layers"]
            groups = len(source["order"])//n
            tokens = n*groups*min(32,min(source["decode_steps"])-4)
            ranks = tokens*8*k
            require(r["groups"]==groups and r["tokens"]==tokens and r["ranks"]==ranks,
                    "different work or partial cohort")
            require(0<r["ranges"]<=r["fetches"]<=w*r["ranges"] and
                    0<=r["assists"]<=r["hits"]==r["turns"]+r["assists"]-r["ranges"],
                    "invalid transfer accounting")
            require(r["fetches"]+r["hits"]<=ranks and
                    0<=r["shared_misses"]<=min(r["fetches"],ranks-r["hits"]-r["fetches"]),
                    "invented sharing")
            require(1<=r["max_turn_gap"]<=n+d and 0<=r["forced"]<=r["turns"] and
                    (d>0 or r["forced"]==0),"service bound exceeded")
            setup,payload = costs[p]
            require(r["elapsed_units"]>=ranks+r["ranges"]*setup+r["fetches"]*payload,
                    "simulated time omits required work")
            require(0<=r["max_first_wait"]<=r["slowest_units"]<=r["elapsed_units"] and
                    r["slowest_units"]<=r["sum_completion_units"]<=n*r["elapsed_units"],
                    "impossible completion time")
            if mode=="interleaved" or n==1:
                require(r["fetches"]+r["hits"]==ranks and r["shared_misses"]==0,"unexpected fanout")
            rows[key] = r
    require(not expected,"missing configurations")
    for (m,n,p,c,w,d,mode),r in rows.items():
        if n==1 and d:
            require({k:v for k,v in r.items() if k!="sweep_turns"}==
                    {k:v for k,v in rows[m,n,p,c,w,0,mode].items() if k!="sweep_turns"},
                    "owner policy changed the solitary lane")
    return rows


def report(path):
    rows = validate(path)
    def pair(m,n,p="stagger",c=8,w=4,d=32):
        return rows[m,n,p,c,w,0,"convoy"],rows[m,n,p,c,w,d,"convoy"]
    def changes(a,b):
        return [f"{b[k]/a[k]-1:+.1%}" for k in ("fetches","ranges","elapsed_units","slowest_units")]
    lines=["# Layer order under asynchronous arrivals","",
           f"All {len(rows)} configurations use recorded top-k routes and simulated timing. "
           "They compare scheduling decisions, with no weights, model quality or SSD measurements. "
           "Lower counts or durations favor layer order. One range refers to one matrix. "
           "See [the design and service bound](../../docs/sweep.md) and [all counters](sweep.csv).","",
           "## Primary staggered comparison","",
           "Both policies have eight slots and a four-expert span. The challenger permits 32 turns before "
           "a parked row becomes urgent. The slowest column compares the largest modeled request duration "
           "over all disjoint groups at that setting. Gap is the largest number of owner turns between "
           "opportunities that actually serve a parked request.","",
           "| Model | Lanes | Cyclic fetches | Sweep fetches | Fetches | Ranges | Elapsed units | Slowest | Gap, cyclic → sweep |",
           "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for m,limit in (("olmoe",16),("granite",12)):
        for n in (1,4,8,12,16):
            if n>limit:
                continue
            a,b = pair(m,n)
            lines.append("| "+" | ".join([m,str(n),f"{a['fetches']:,}",f"{b['fetches']:,}",
                         *changes(a,b),f"{a['max_turn_gap']} → {b['max_turn_gap']}"])+" |")
    proceed = all(b[k]<a[k] for a,b in (pair("olmoe",16),pair("granite",12))
                  for k in ("fetches","elapsed_units"))
    lines+=["",("The predeclared condition for a live experiment passed." if proceed else
                "The predeclared condition for a live experiment failed."),
            "The condition compares payload load count and modeled elapsed work at each model's largest "
            "concurrency. The four-lane comparison can behave differently.","",
            "## Sensitivity at the maximum concurrency","",
            "Each row compares against a cyclic owner with matching slots, width and delay profile. "
            "The last column counts turns where the age rule took precedence, even if both rules would "
            "have selected the same request.","",
            "| Model | Profile | Slots | Width | Urgent after | Fetches | Ranges | Elapsed units | Slowest | Urgent turns |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for m,n in (("olmoe",16),("granite",12)):
        settings=[(p,8,4,32) for p in ("burst","stagger","cheap","slow_graph")]
        settings += [("stagger",8,4,d) for d in (8,128)]
        settings += [("stagger",8,1,32),("stagger",64,4,32)]
        for p,c,w,d in settings:
            a,b = pair(m,n,p,c,w,d)
            lines.append("| "+" | ".join([m,p,str(c),str(w),str(d),*changes(a,b),
                         f"{b['forced']/b['turns']:.1%}"])+" |")
    lines+=["","A lower count of reads in this model does not establish a real throughput or latency "
            "improvement. Arrival delays, transfer and compute weights are assumptions. "
            "The replay excludes the cost of selecting an owner.",""]
    return "\n".join(lines)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("input",type=Path)
    parser.add_argument("--out",type=Path)
    a=parser.parse_args()
    rendered=report(a.input)
    if a.out:
        if a.out.exists():
            require(a.out.read_text()==rendered,"different report, choose a new output")
        else:
            with a.out.open("x") as f:f.write(rendered)
    else:
        print(rendered)
