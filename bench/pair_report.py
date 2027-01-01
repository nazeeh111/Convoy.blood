"""Verify and summarize recorded finite-cache bounds without downloading routes."""
from __future__ import annotations

import argparse
import csv
import io
import json
from collections import defaultdict
from itertools import combinations
from pathlib import Path

import checkpoint
import pair_study as study
from cache_bound import require
from pair_cache import project


def read(folder,current=False,routes=None):
    raw=(folder/"runs.json").read_bytes()
    doc=json.loads(raw)
    require(checkpoint.line(doc)==raw,"noncanonical receipt")
    meta=study.metadata()
    require(doc.keys()==meta.keys()|{"runs"} and
            all(doc[k]==v for k,v in meta.items() if k!="sources"),"unexpected experiment")
    require(set(doc["sources"])==set(study.SOURCES) and
            all(len(v)==64 and len(bytes.fromhex(v))==32 for v in doc["sources"].values()),"missing driver")
    if current:
        require(meta["sources"]==doc["sources"],"driver changed since the study")
    cases=list(study.plan())
    rows=doc["runs"]
    require(len(cases)==len(rows),"missing pairs")
    seen={}
    if routes is not None:
        inputs={m:study.traces(routes,m)[0] for m in study.MODELS}
    for case,r in zip(cases,rows,strict=True):
        study.validate(r,case)
        scope,model,start,n=case
        count,depth,e=study.MODELS[model]
        require(start+n<=count and all(v%depth==0 for v in r["rows"]),"incorrect workload size")
        if scope!="whole":
            blocks=5 if scope=="starts" else 32 if model=="olmoe" else 12
            require(r["rows"]==[blocks*depth]*n,"wrong section of recorded routes")
        for value,idx in zip(r["pair"],combinations(range(start,start+n),2),strict=True):
            key=scope,model,idx
            require(seen.setdefault(key,value)==value,"same pair gave different bounds")
        if routes is not None:
            tasks=inputs[model][start:start+n]
            lanes=[study.route(t,e,depth,scope) for t in tasks]
            require(r["packet"]==study.fingerprint(lanes,depth),"different model input")
            require(project(lanes,r["pair"])==r["projection"],"invalid joint pair credit")
    return rows


def table(rows):
    grouped=defaultdict(list)
    for r in rows:
        grouped[r["scope"],r["model"],r["agents"]].append(r)
    totals=("ranks","keys","distinct","baseline","projection","bound","aligned","aligned_lru")
    for (scope,model,n),items in grouped.items():
        combined={k:sum(d[k] for d in items) for k in totals}
        yield dict(scope=scope,model=model,agents=n,cohorts=len(items),
                   tighter=sum(d["bound"]>d["baseline"] for d in items),**combined,
                   open_loads=combined["aligned"]-combined["bound"])


def outputs(rows):
    summary=list(table(rows))
    csv_text=io.StringIO()
    w=csv.DictWriter(csv_text,list(summary[0]),lineterminator="\n")
    w.writeheader()
    w.writerows(summary)
    improved=sum(row["tighter"] for row in summary)
    pairs=sum(len(r["pair"]) for r in rows)
    cells=sum(r["cells"] for r in rows)
    lines=[
        "# How many expert loads can reordering still save?",
        "",
        f"The pair calculation tightened the previous floor in **{improved} of {len(rows)} cohorts**. "
        f"It evaluated {pairs:,} pair grids with {cells:,} cells, including repeated pairs at different "
        "concurrency levels. These are offline bounds on real routes with eight empty slots per cohort. "
        "They contain no timings or physical disk measurements.",
        "",
        "With two OLMoE requests at a time, **at most 235 loads** can be saved over the "
        "aligned optimum across the prompt and first four decoder inputs. The same argument leaves "
        "26,623 loads open on the 16-lane decoder suffixes. Pairwise constraints can be loose with "
        "many simultaneous consumers.",
        "",
        "Each line sums disjoint complete cohorts at the given concurrency. The new floor takes the "
        "strongest bound separately for each cohort before adding. The aligned value is an attainable "
        "upper bound with optimal cache replacement while the requests advance by row. LRU uses the same "
        "aligned order with least-recently-used replacement. The last column is the largest possible "
        "further reduction from the aligned optimum, divided by that optimum.",
        "",
        "| Inputs | Model | Lanes | Tighter | Earlier floor | New floor | Aligned | LRU | Still open |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for row in summary:
        labels=[row["scope"],row["model"],str(row["agents"]),f"{row['tighter']}/{row['cohorts']}"]
        numbers=[f"{row[k]:,}" for k in ("baseline","bound","aligned","aligned_lru")]
        lines.append("| "+" | ".join(labels+numbers+[f"{row['open_loads']/row['aligned']:.2%}"])+" |")
    lines.extend([
        "",
        "Starts includes all prompt rows followed by the first four recorded decoder inputs. Suffix skips "
        "those positions, then uses 32 inputs for OLMoE or 12 for Granite. Whole uses every recorded row, "
        "including unequal endings. Each study keeps the recorded order and the full final prompt layer. "
        "Rows from separate studies overlap. Do not add them together.",
        "",
        "The earlier floor was already stronger for many prompt cohorts. All 16 first-wave OLMoE lanes "
        "include repeated early expert choices. A credit for every pair touching one load does not require "
        "all the choices that maximized those credits to be simultaneously possible.",
        "",
        "[Definitions and proof](../../../docs/load-limits.md) · [Cohort totals](summary.csv) · "
        "[Individual bounds](runs.json) · [Archive revisions](../sources.json)"])
    return {"summary.csv":csv_text.getvalue(),"LIMITS.md":"\n".join(lines)+"\n"}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--check",action="store_true")
    p.add_argument("--current",action="store_true")
    p.add_argument("--routes",type=Path)
    a=p.parse_args()
    report=outputs(read(a.folder,a.current,a.routes))
    for name,data in report.items():
        path=a.folder/name
        if not a.check:
            with path.open("xb") as out:
                out.write(data.encode())
        require(path.read_bytes()==data.encode(),"changed report")
    print(report["LIMITS.md"])
