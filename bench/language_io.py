"""Separate scheduling, requested payload, OS bytes and drive-wide counters.

The only claims about unrelated drive operations concern how much removal
would change a comparison. Nothing is subtracted from a reported counter.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path

from fixtures import digest
from language_runs import ARMS,CONFIG,read,winner
from report import display
from shakespeare import need
from swatch_report import csv_table
from verification import write

METRICS=("device_read_ops","device_read_bytes","process_disk_read_bytes")


def sensitivity(a,ta,b,tb):
    """Fewest readings removed from the higher-rate side to erase its excess."""
    need(ta>0 and tb>0,"denominators must count accepted tokens")
    if a is None or b is None:return ("unknown",None,None)
    need(type(a) is int and type(b) is int and min(a,b)>=0,"invalid operation counts")
    if a*tb==b*ta:return ("tie",0,None)
    if a*tb>b*ta:higher,large,n,small,k="candidate",a,ta,b,tb
    else:higher,large,n,small,k="control",b,tb,a,ta
    minimum=large-(small*n//k)
    need((large-minimum)*k<=small*n<(large-minimum+1)*k,"not the first crossover")
    return higher,minimum,minimum/large


def details(row,expected):
    s=row["stats"]
    value=dict(tokens=s["accepted_tokens"],elapsed=s["elapsed_ns"],matches=row["matches"])
    for key in METRICS:
        z=s.get(key)
        value[key]=z if z is not None and z>=0 else None
    if row["arm"] in CONFIG:
        uses=s["dispatches"]+s["additional_lanes"]
        wanted=sum(expected[i] for i in row["order"])
        need(s["dispatches"]==s["fetches"]+s["hits"],"missing cache outcome")
        value.update(uses=uses,reference_uses=wanted,unmatched_blocks=int(uses!=wanted))
        for k in ("dispatches","additional_lanes","hits","fetches","read_batches","pread_calls","merged_fetches"):
            value[k]=s[k]
    return value


def pool(trials):
    need(len(trials)==4 and all(t.keys()==trials[0].keys() for t in trials),"inconsistent blocks")
    out={}
    for k in trials[0]:
        values=[q[k] for q in trials]
        out[k]=None if None in values else sum(values)
    need(out["tokens"]==2048,"different accepted work")
    return out


def comparisons(groups):
    for scope,arms in ARMS.items():
        for n in range(1,17):
            for a in ("single","grouped"):
                for b in ["interleaved",*(["single"] if a=="grouped" else []),*arms[3:]]:
                    cand=groups[scope,a,n]
                    ctrl=groups[scope,b,n]
                    ta,tb=cand["tokens"],ctrl["tokens"]
                    aa,bb=cand["device_read_ops"],ctrl["device_read_ops"]
                    high,threshold,fraction=sensitivity(aa,ta,bb,tb)
                    def rate(row,k):
                        return row[k]/row["tokens"] if row[k] is not None else None
                    yield dict(scope=scope,candidate=a,control=b,agents=n,
                               candidate_ops=aa,control_ops=bb,candidate_tokens=ta,control_tokens=tb,
                               candidate_ops_per_token=rate(cand,"device_read_ops"),
                               control_ops_per_token=rate(ctrl,"device_read_ops"),
                               candidate_process_B_per_token=rate(cand,"process_disk_read_bytes"),
                               control_process_B_per_token=rate(ctrl,"process_disk_read_bytes"),
                               higher_device_rate=high,ops_needed_to_erase_gap=threshold,
                               fraction_of_higher=fraction)


def explain(groups):
    for scope in ARMS:
        for n in range(1,17):
            control=groups[scope,"interleaved",n]
            need(control["additional_lanes"]==0,"joint work in control")
            for arm in ("single","grouped"):
                x=groups[scope,arm,n]
                saved=control["dispatches"]-x["dispatches"]
                fewer_hits=control["hits"]-x["hits"]
                loads=control["fetches"]-x["fetches"]
                batches=control["read_batches"]-x["read_batches"]
                change=control["uses"]-x["uses"]
                need(saved==change+x["additional_lanes"] and loads==saved-fewer_hits,
                     "inconsistent dispatch, lane or hit counts")
                need(batches==loads+x["merged_fetches"],"inconsistent read groups")
                yield dict(scope=scope,agents=n,candidate=arm,independent_uses=x["reference_uses"],
                           unmatched_control_blocks=control["unmatched_blocks"],
                           unmatched_candidate_blocks=x["unmatched_blocks"],
                           control_uses=control["uses"],candidate_uses=x["uses"],fewer_uses=change,
                           combined_lane_uses=x["additional_lanes"],saved_dispatches=saved,
                           fewer_hits=fewer_hits,saved_loads=loads,saved_payload_bytes=loads*49152,
                           adjacent_groups_combined=x["merged_fetches"],saved_read_batches=batches,
                           fewer_positional_calls=control["pread_calls"]-x["pread_calls"])


def outputs(folder):
    ref=folder.parent/"reference.json"
    meta=json.loads((folder/"manifest.json").read_text())
    need(meta["reference"]==digest(ref),"changed reference")
    doc=json.loads(ref.read_text())
    dev=read(folder,True,doc["dev"]["routes"])[2]
    oracle=doc["test"]["routes"]
    expected=[sum(len(set(wave)) for wave in q["routes"]) for q in oracle]
    raw=read(folder,False,oracle,winner(dev))[2]
    members=defaultdict(list)
    for r in raw:
        members[r["scope"],r["arm"],r["agents"]].append(details(r,expected))
    groups={key:pool(series) for key,series in members.items()}
    balance=list(explain(groups))
    noise=list(comparisons(groups))
    need(len(groups)==144 and len(balance)==64 and len(noise)==192,"missing comparison")
    misses=sum(x.get("unmatched_blocks",0) for x in groups.values())
    lines=["# When does sharing work avoid a read?","",
           "This analysis covers the same [timed continuations](REPORT.md). All deltas in the first "
           "table subtract the selected policy from the interleaved control. A negative number means "
           "the selected policy did more of that work. Summing over all four blocks avoids averaging "
           "different denominators.","",
           "[Read accounting at all counts](balance.csv) · [Drive sensitivity for all comparisons](drive.csv)","",
           "## Follow the work through the cache","",
           "A lane can use an expert once for many positions of a single prefill chunk. A dispatch can "
           "serve several lanes. Every dispatch is a hit or a load. Saved dispatches minus forgone hits "
           "therefore equals saved logical loads. Combining adjacent experts can save another read batch "
           "without removing any of the required payload. Each batch needs at least three positional "
           "calls because the gate, up and down matrices occupy separate parts of the file.","",
           f"Independent routes imply {sum(expected):,} lane uses across 64 prompts. Of 384 local timed "
           f"trials, {misses} differed from their independent total. Matching a count cannot prove that the "
           "keys or their order match. The [instrumented runs](../QUALITY.md) compare those directly.","",
           "| Scope | Agents | Policy | Saved dispatches | Forgone hits | Saved loads | Saved batches | Fewer calls |",
           "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |"]
    for r in balance:
        if r["agents"] not in (1,8,16):continue
        vals=[r["scope"],str(r["agents"]),r["candidate"]]+[f"{r[k]:,}" for k in (
            "saved_dispatches","fewer_hits","saved_loads","saved_read_batches","fewer_positional_calls")]
        lines.append("| "+" | ".join(vals)+" |")
    lines.extend(["","## How sensitive is the order of the drive counters?","",
        "Physical operations cover the **entire device**. For each comparison, imagine removing unrelated "
        "operations only from the side with the larger count per accepted token. What is the smallest "
        "number that would make its adjusted rate no higher than the other side's observed rate? "
        "With 2,048 tokens on both sides, the answer is the absolute difference in operation counts. "
        "The percentage divides that integer by the larger count. Device-wide ties have no percentage.","",
        "This is a sensitivity calculation. There is no estimate of which operations were unrelated. "
        "The pre-run sample was not subtracted. Without an independent cap on background activity, "
        "these counters cannot establish a per-process physical I/O advantage.","",
        "| Scope at 16 agents | Grouped vs | Grouped ops/token | Control ops/token | Higher | Reads to erase gap | Share |",
        "| --- | --- | ---: | ---: | --- | ---: | ---: |"])
    for r in noise:
        if r["agents"]!=16 or r["candidate"]!="grouped":continue
        pct=r["fraction_of_higher"]
        vals=[r["scope"],r["control"],display(r["candidate_ops_per_token"]),display(r["control_ops_per_token"]),
              r["higher_device_rate"].replace("candidate","grouped").replace("control",r["control"]),
              display(r["ops_needed_to_erase_gap"],0),"—" if pct is None else f"{pct:.2%}"]
        lines.append("| "+" | ".join(vals)+" |")
    lines.extend(["","OS process bytes and logical expert payload are reported separately. The OS can "
                  "serve a logical read from cache, charge readahead to the process or combine requests. "
                  "These values do not convert directly to SSD operations.",""])
    return {"IO.md":"\n".join(lines),"drive.csv":csv_table(noise),"balance.csv":csv_table(balance)}


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("--check",action="store_true")
    a=p.parse_args()
    for name,text in outputs(a.folder).items():
        if a.check:need((a.folder/name).read_text()==text,"different I/O report")
        else:write(a.folder/name,text)
        print(name,len(text))
