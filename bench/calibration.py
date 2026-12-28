"""Measure how sensitive the selected settings are to calibration noise."""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import io
import json
from pathlib import Path
import statistics

from report import BACKENDS,check_run

BLOCKS=((1,0),(1,1),(8,0),(8,1))


def choices(rows):
    trials=defaultdict(dict)
    for row in rows:
        key=row["tuning"]
        slot=(row["agents"],row["repeat"])
        if slot in trials[key]:
            raise ValueError("duplicate calibration block")
        trials[key][slot]=row["tasks_per_hour"]
    if not trials or any(set(v)!=set(BLOCKS) for v in trials.values()):
        raise ValueError("missing or unexpected calibration block")

    def scores(skip):
        return {key:statistics.geometric_mean(value for block,value in items.items() if block!=skip)
                for key,items in trials.items()}

    full=scores(None)
    winner=max(full,key=full.get)
    competitors=[s for k,s in full.items() if k!=winner]
    if not competitors:raise ValueError("only one calibration setting")
    alternatives=[]
    for block in BLOCKS:
        left=scores(block)
        alternatives.append(max(left,key=left.get))
    return dict(candidates=len(full),selected=winner,lead=full[winner]/max(competitors)-1,
                unchanged=alternatives.count(winner),
                **{f"drop_{n}_{i+1}":k for (n,i),k in zip(BLOCKS,alternatives,strict=True)})


def outputs(folder):
    _,rows=check_run(folder/"tuning.jsonl",calibration=True)
    observed=defaultdict(set)
    with (folder/"main.jsonl").open() as f:
        for line in f:
            row=json.loads(line)
            observed[row["scope"],row["mode"]].add(row["tuning"])
    results=[]
    for scope,modes in BACKENDS.items():
        for mode in modes:
            cal=[r for r in rows if r["scope"]==scope and r["mode"]==mode]
            item=choices(cal)
            if observed[scope,mode]!={item["selected"]}:
                raise ValueError("measured configurations differ from the chosen winner")
            results.append(dict(scope=scope,mode=mode,**item))
    buffer=io.StringIO()
    writer=csv.DictWriter(buffer,list(results[0]),lineterminator="\n")
    writer.writeheader()
    writer.writerows(results)
    stable=sum(r["unchanged"]==4 for r in results)
    lines=["# How stable was the tuning choice?","",
           f"**{stable} of 7** settings stayed the same in all four reduced comparisons. "
           "Each candidate ran twice at one agent and twice at eight, on the eight calibration cues. "
           "The full choice maximizes the geometric mean task rate across these four blocks. "
           "Lead is the relative advantage over the second-ranked candidate on that score.","",
           "Drop the same block for every candidate in turn, then select again. A heading such as "
           "1 / 2 means dropping the second run at one agent. This is a sensitivity check, not a confidence interval. "
           "The [timed measurements](REPORT.md) use the original full choices throughout. "
           "No alternative was selected using evaluation answers.","",
           "| Scope | Implementation | Choices | Selected | Lead | Same |",
           "| --- | --- | ---: | --- | ---: | ---: |"]
    for r in results:
        lines.append(f"| {r['scope']} | {r['mode']} | {r['candidates']} | `{r['selected']}` | "
                     f"{r['lead']:+.1%} | {r['unchanged']}/4 |")
    lines.extend(["","## Choice after leaving out a block","",
                  "| Scope | Implementation | 1 / 1 | 1 / 2 | 8 / 1 | 8 / 2 |",
                  "| --- | --- | --- | --- | --- | --- |"])
    for r in results:
        items=[r[f"drop_{n}_{rep+1}"] for n,rep in BLOCKS]
        lines.append(f"| {r['scope']} | {r['mode']} | "+" | ".join(f"`{s}`" for s in items)+" |")
    lines.extend(["","[Candidate timings](tuning.jsonl) · [Numeric table](calibration.csv) · "
                  "[Separate sensitivity of the timed results](SENSITIVITY.md)",""])
    return {"CALIBRATION.md":"\n".join(lines),"calibration.csv":buffer.getvalue()}


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("--check",action="store_true")
    a=p.parse_args()
    for name,content in outputs(a.folder).items():
        f=a.folder/name
        if a.check or f.exists():
            if f.read_text()!=content:raise ValueError("different contents at "+str(f))
        else:
            with f.open("x") as out:out.write(content)
        if name.endswith(".md"):print(content,end="")
