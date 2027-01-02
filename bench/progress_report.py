"""Reconcile dispatch evidence and compare progress order with all fixed controls."""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path

import progress_study as study
from read_audit import require
from fixtures import digest
from routed_report import aggregate, validate_record

FOLDER=study.ROOT/"results/trace/frontier"
SCORES=("elapsed","p95","slowest","last_prompt")
FIXED=[k for k,v in study.ARMS.items() if not v["adaptive"]]


def validate(row, case):
    study.validate(row, case)
    # Restore the two constant columns omitted from this receipt. Reuse
    # the older independent timing and sharing checks with the same fixed
    # width and grace. Owner order itself is checked by the event replay.
    _,ref,policy=case
    checked=dict(row,positions=ref["positions"],prompt=ref["prompt"])
    del checked["suite"]
    label=policy.replace("progress-", "deadline-")
    checked["policy"]=label
    validate_record(checked, tuple(ref[k] for k in study.WAVE)+(label,))
    releases=sum((1+x-y)*(16 if row["model"]=="olmoe" else 24)
                 for x,y in zip(ref["positions"],ref["prompt"],strict=True) if x)
    idle=row["records"]-releases-row["ranks"]-row["loads"]-row["hits"]-row["batches"]-row["waits"]
    require(idle>=0 and bool(idle)==bool(row["idle_ns"]),"wrong idle event count")


def summary(folder):
    new=json.loads((folder/"progress.json").read_bytes())
    old={s:json.loads((study.REFERENCE/(s+".json")).read_bytes())["trials"] for s in ("whole","starts")}
    require(new["references"]=={s:digest(study.REFERENCE/(s+".json")) for s in old}
            and new["schema"]==1 and len(new["trials"])==156, "missing paired reference")
    grid=defaultdict(list)
    for suite,rows in old.items():
        for r in rows:
            name="nearby" if r["policy"]=="adaptive" else r["policy"]
            grid[suite,r["model"],r["profile"],name].append(r)
    for case,row in zip(study.grid(),new["trials"],strict=True):
        validate(row,case)
        grid[row["suite"],row["model"],row["profile"],row["policy"]].append(row)
    result=defaultdict(dict)
    for (suite,model,profile,name),rows in grid.items():
        require([r["offset"] for r in rows]==([0,16,32] if model=="olmoe" else [0]),"unpaired cohort")
        result[suite,model,profile][name]=aggregate(rows)
    proof=[]
    for name,policy in (("whole","nearby"),("advanced","adaptive")):
        doc=json.loads((folder/(name+".json")).read_text())
        require(doc["base"]==new["references"]["whole"],"changed full-workload source")
        if policy=="adaptive":
            require(doc["binary"]==new["controller"],"changed progress executable")
        for a,r in zip(doc["runs"],old["whole"],strict=True):
            ref,=[q for q in grid["whole",r["model"],"startup",policy] if q["offset"]==r["offset"]]
            require(a["events"]==ref["events"] and a["loads"]==ref["loads"] and
                    a["name"]==ref["model"] and a["first"]==ref["offset"]+1 and
                    a["tasks"]==ref["tasks"] and a["positions"]==max(
                        (1+x-y)*(16 if a["name"]=="olmoe" else 24)
                        for x,y in zip(r["positions"],r["prompt"],strict=True)),
                    "different rank or service stream")
            require(a["floor"]<=a["scalar"]<=a["grouped"]<=a["loads"] and
                    a["floor"]<=a["aligned"] and 0<=a["over_three"]<a["positions"]
                    and 0<=a["peak_lead"]<a["positions"],"impossible decomposition")
            proof.append(a)
    require(all(x["aligned"]==y["aligned"] for x,y in zip(proof[:4],proof[4:],strict=True)),
            "different aligned work")
    return result,proof,new["trials"]


def report(folder):
    grid,proof,trials=summary(folder)
    raw=json.loads((folder/"progress.json").read_text())
    native=raw.get("native_prefix",len(trials))
    require(type(native) is int and 12<=native<=len(trials),"invalid verification count")
    coverage=(f"The compiled Blood scheduler matched its independent model on "
              f"**{sum(t['records'] for t in trials[:native]):,} events** in {native} additional runs. ")
    if native<len(trials):
        coverage+=(f"The disk reserve stopped collection after row {native}. The final {len(trials)-native} "
                   "short runs are CPU predictions only. All full histories were verified in Blood. ")
    lines=["# What if the least advanced eligible request goes first?", "",
           "Replay every prompt and generated input from the two pinned pretrained route sources. "
           "Each wave starts with eight empty slots. "+coverage+
           "These are synthetic clocks with actual expert selections. No weights, logits, SSD or HTTP times enter this table.", "",
           "## Full uneven histories", "",
           "Compare the previous immediate grouping policy (Nearby) with the same feedback and progress priority "
           "(Progress). The two fixed controls use width four and zero grace. "
           "The full-history comparison uses the cost-per-read scenario and does not search for the best fixed width. "
           "Lower is better for all times. The total sums waves. Request latencies start at each request's own arrival.", "",
           "| Model | Policy | Loads | Batches | Total ms | p95 ms | Worst ms | Last prompt ms |",
           "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for model in study.work.MODELS:
        arms=grid["whole",model,"startup"]
        for key,label in (("nearby","Nearby"),("adaptive","Progress"),("deadline-4-0","Fixed nearby"),
                          ("progress-4-0","Fixed progress")):
            a=arms[key]
            times=" | ".join(f"{a[k]/1e6:,.2f}" for k in SCORES)
            lines.append(f"| {model} | {label} | {a['loads']:,} | {a['batches']:,} | {times} |")
    lines += ["","### How the dispatches changed", "",
              "The [order audit](../../../docs/frontier.md) rescored the exact dispatch streams. "
              "Each pair below shows Nearby → Progress. Perfect group replacement keeps simultaneous residency. "
              "Perfect scalar replacement keeps the key order alone. Alignment is the same for both.", "",
              "| Model and first request | Peak lead | Prefixes over three | Grouped optimum | Scalar optimum | Aligned |",
              "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for a,b in zip(proof[:4],proof[4:],strict=True):
        parts=" | ".join(f"{a[k]:,} → {b[k]:,}" for k in ("peak_lead","over_three","grouped","scalar"))
        lines.append(f"| {a['name']} {a['first']} | {parts} | {a['aligned']:,} |")
    lines+=["","## Prompt and first four decoder inputs", "",
            "Compare adaptive progress with cyclic, nearby and progress fixed orders at widths one through four "
            "and wait ceilings of 0 and 100 μs. Each metric uses its own best of 24 fixed controls. "
            "The final column compares total time with the earlier immediate grouping policy. Negative is better.", "",
            "| Model | Price | Total vs fixed | p95 vs fixed | Worst vs fixed | Last prompt vs fixed | Total vs Nearby |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    wins=0
    for price in study.work.PROFILES:
        for model in study.work.MODELS:
            arms=grid["starts",model,price]
            require(set(arms)==set(FIXED)|{"adaptive","nearby","stall-only"} and len(FIXED)==24,"incomplete controls")
            a=arms["adaptive"]
            changes=[a[k]/min(arms[key][k] for key in FIXED)-1 for k in SCORES]
            wins+=int(changes[0]<0 and max(changes[1:3])<=0)
            changes.append(a["elapsed"]/arms["nearby"]["elapsed"]-1)
            lines.append(f"| {model} | {price} | "+" | ".join(f"{v:+.2%}" for v in changes)+" |")
    lines+=["", f"Progress won **{wins} of 8** comparisons against the fixed winners on total time without a p95 "
            "or maximum regression. The short and full studies share input positions. Do not pool them. "
            "These traces informed the policy design. Independent replication remains open.", "",
            "[Protocol and losses](../../../docs/progress.md) · [New controls](progress.json) · "
            "[Earlier controls](../prompts/COMPARISON.md) · [Earlier order](whole.json) · [New order](advanced.json)", ""]
    return "\n".join(lines)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",nargs="?",type=Path,default=FOLDER)
    p.add_argument("--check",action="store_true")
    o=p.parse_args()
    text=report(o.folder)
    if o.check:
        require((o.folder/"PROGRESS.md").read_text()==text,"changed comparison")
    else:
        print(text,end="")
