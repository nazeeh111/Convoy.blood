"""Render the crossed kernel and ownership comparison without a model."""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path
from statistics import median

import runtime_matrix as matrix
from report import pooled,display
from swatch_report import csv_table
from swatch_runs import need

SCOPES=("engine","server")


def load(folder):
    audit,cases,demand=matrix.reference()
    meta=json.loads((folder/"manifest.json").read_text())
    need(all(meta[k]==v for k,v in matrix.inputs(audit).items()),"different reference, settings or schema")
    need(meta["system"]=="Darwin" and meta["cpu"]=="arm64","unsupported platform")
    need(all(len(bytes.fromhex(value))==32 for group in ("binaries","sources") for value in meta[group].values()),
         "invalid build or source fingerprint")
    matrix.verify_parity(json.loads((folder/"parity.json").read_text()),meta)
    parts=matrix.records(folder,cases,demand,complete=True)
    raw=[row for _,_,rows in parts for row in rows]
    return meta,raw


def collect(rows):
    groups=defaultdict(list)
    for r in rows:groups[r["scope"],r["arm"],r["agents"]].append(r)
    cells={}
    for scope in SCOPES:
        for n in range(1,17):
            for arm in matrix.arms(scope):
                key=scope,arm,n
                records=groups.pop(key)
                need(sorted(r["repeat"] for r in records)==[0,1,2,3],"incomplete cell")
                need(sorted(s["task"] for r in records for s in r["samples"])==list(range(128)),
                     "different set of histories")
                x=pooled(records)
                x["mode"]=arm
                need(x["completed"]==128 and x["accepted_tokens"]==768,"different cell work")
                for k in ("rank_outputs","neon_vectors","owner_turns","dispatches","hits","read_batches",
                          "pread_calls","additional_lanes"):
                    x[k]=None if arm in matrix.UPSTREAM else sum(r["stats"][k] for r in records)
                x["tile_fraction"]=x["neon_vectors"]/(3*x["rank_outputs"]) if x["rank_outputs"] else None
                cells[key]=x
    need(not groups,"extra trials")
    return cells


def pairings(scope):
    for policy in matrix.POLICIES:
        yield policy+"-neon",policy
    for suffix in ("","-neon"):
        control="interleaved"+suffix
        yield "single"+suffix,control
        yield "grouped"+suffix,control
        yield "grouped"+suffix,"single"+suffix
        for arm in matrix.arms(scope):
            if arm in matrix.UPSTREAM:yield "grouped"+suffix,arm


def pairs(rows,cells):
    records={(r["scope"],r["arm"],r["agents"],r["repeat"]):r for r in rows}
    for scope in SCOPES:
        for a,b in pairings(scope):
            for n in range(1,17):
                x,y=(cells[scope,m,n] for m in (a,b))
                paired=[]
                for i in range(4):
                    u,v=(records[scope,m,n,i] for m in (a,b))
                    need(u["order"]==v["order"] and u["stats"]["accepted_tokens"]==v["stats"]["accepted_tokens"],
                         "unequal tasks or token counts")
                    paired.append((u["stats"]["elapsed_ns"],v["stats"]["elapsed_ns"]))
                candidate_total=sum(p for p,_ in paired)
                control_total=sum(q for _,q in paired)
                omitted=[(control_total-q)/(candidate_total-p)-1 for p,q in paired]
                def change(k):
                    return None if x[k] is None or not y[k] else x[k]/y[k]-1
                yield dict(scope=scope,candidate=a,control=b,agents=n,
                           faster_blocks=sum(p<q for p,q in paired),
                           rate_change=change("tasks_per_hour"),p95_change=change("p95_ms"),
                           load_change=change("fetches"),batch_change=change("read_batches"),
                           peak_change=change("peak_mib"),
                           omit_min_rate=min(omitted),omit_max_rate=max(omitted))


def summarize(comparisons):
    for scope in SCOPES:
        for a,b in pairings(scope):
            subset=[r for r in comparisons if r["scope"]==scope and r["candidate"]==a and r["control"]==b]
            need(len(subset)==16,"incomplete comparison")
            high=[r for r in subset if r["agents"]>=8]
            def pooled_median(key):
                return None if any(r[key] is None for r in high) else median(r[key] for r in high)
            rate,p95=pooled_median("rate_change"),pooled_median("p95_change")
            positive=sum(r["faster_blocks"] for r in high)
            primary=a=="grouped-neon" and b=="grouped"
            yield dict(scope=scope,candidate=a,control=b,wins_1_16=sum(r["rate_change"]>0 for r in subset),
                       median_rate=rate,median_p95=p95,median_loads=pooled_median("load_change"),
                       median_batches=pooled_median("batch_change"),wins_8_16=positive,
                       stable_gains=sum(r["omit_min_rate"]>0 for r in high),
                       stable_losses=sum(r["omit_max_rate"]<0 for r in high),
                       qualifies=(rate>.05 and p95<=0 and positive>18) if primary else None)


def percent(v):
    return "—" if v is None else f"{v:+.1%}"


def outputs(folder):
    meta,raw=load(folder)
    cells=collect(raw)
    comparisons=list(pairs(raw,cells))
    summaries=list(summarize(comparisons))
    primary=[r for r in summaries if r["qualifies"] is not None]
    need(len(primary)==2,"primary comparison missing")
    passed=all(r["qualifies"] for r in primary)
    tasks=sum(c["completed"] for c in cells.values())
    active=[r["idle"]["device_ops"]*1e9/r["idle"]["duration_ns"] for r in raw
            if r["idle"]["device_ops"] is not None]
    drive=f"{median(active):,.0f}" if len(active)==len(raw) else "unavailable"
    decision=("Both scopes met the predeclared criteria for grouped reads with NEON." if passed else
              "The grouped NEON configuration missed the requirements for a recommendation across both scopes.")
    prior=json.loads((matrix.TUNING/"manifest.json").read_text())
    identical=all(meta["binaries"][k]==prior["binaries"][k] for k in
                  ("build/llama-batch","build/llama-server-fd","build/ollama-fd"))
    files={"comparisons.csv":csv_table(comparisons),"summary.csv":csv_table(summaries)}
    lines=["# Shared execution with and without the register tile","",f"**{decision}**",
           "",f"All {tasks:,} timed answers in {len(raw):,} trials matched the independent greedy targets. "
           f"These are repeated measurements on 128 histories over {len(cells)} cells. "
           "Each cell used four different 32-history blocks. Every history returned six correct characters.",
           "","[Design](../../docs/runtime-comparison.md) · [Untimed route checks](parity.json) · "
           "[Build and sample fields](manifest.json) · "
           "[Every paired comparison](comparisons.csv) · [Summary](summary.csv) · "
           + " · ".join(f"[Block {i}](block{i}.jsonl)" for i in range(1,5)),"",
           "## Primary result at 8–16 agents","",
           "Both arms share ready work, serve victims before eviction and group up to four adjacent experts. "
           "The only command difference is the F32 NEON flag. Rates and p95 are median relative changes over "
           "nine agent counts. Wins compare durations on the same block. Stable gains require a higher rate "
           "after each possible single-block omission at the same count.","",
           "| Scope | Task rate | p95 | Logical loads | Faster blocks | Stable gains | Pass |",
           "| --- | ---: | ---: | ---: | ---: | ---: | --- |"]
    for r in primary:
        lines.append(f"| {r['scope']} | {percent(r['median_rate'])} | {percent(r['median_p95'])} | "
                     f"{percent(r['median_loads'])} | {r['wins_8_16']}/36 | {r['stable_gains']}/9 | "
                     +("yes" if r["qualifies"] else "no")+" |")
    lines.extend(["","Positive rates and negative p95 favor the tile. The decision requires over 5% higher "
                  "median rate, no increase in median p95 and at least 19 of 36 paired wins for each scope.",
                  "","## All matched effects at 8–16 agents","",
                  "A suffix of `-neon` enables register reuse for eligible F32 projections. Interleaved execution "
                  "can also use the tile on a multi-position prefill inside one request. The single policy shares "
                  "one key at a time. Grouped adds eviction assistance and adjacent reads. Every offload policy uses "
                  "four 48 KiB slots, no grace and synchronous compute. Changes in graph readiness can change "
                  "the order of cache accesses even when only a compute flag changes.","",
                  "| Scope | Candidate | Control | Rate | p95 | Loads | Batches | Faster blocks |",
                  "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |"])
    for r in summaries:
        lines.append(f"| {r['scope']} | {r['candidate']} | {r['control']} | {percent(r['median_rate'])} | "
                     f"{percent(r['median_p95'])} | {percent(r['median_loads'])} | {percent(r['median_batches'])} | "
                     f"{r['wins_8_16']}/36 |")
    lines.extend(["","## Per-request measurements","",
        f"Hardware was {meta['cpu']} {meta['system']} {meta['os_version']} with {meta['mem_bytes']/2**30:g} GiB RAM. "
        "The 1.5 MB checkpoint fits in RAM. The CPU engines use pre-rendered ChatML. Servers accept the same "
        "three messages over connected HTTP sockets. The upstream controls use the "
        "[frozen development settings](../swatch/performance/calibration.csv). "
        +("All three upstream binaries matched the calibration hashes." if identical else
          "The local upstream build differs from the calibration hashes."),"",
        "Rates pool wall times, p95 uses nearest rank over individual requests and RSS shows the largest observed "
        "peak. Ollama uses a sampled server and runner sum. A dash indicates an unavailable metric. "
        "The tile column counts projections executed by the tile as a fraction of all three projections per routed rank.","",
        f"Median physical drive reads per second just before a trial were {drive}. "
        "**SSD operations include unrelated processes.** The table divides them by accepted non-EOS tokens. "
        "Process disk bytes follow OS accounting and can be zero even when the expert loader runs. "
        "Block sensitivity does not establish a confidence interval."])
    for scope in SCOPES:
        subset=[cells[scope,a,n] for n in range(1,17) for a in matrix.arms(scope)]
        files[scope+".csv"]=csv_table(subset)
        lines.extend(["",f"### {scope.title()} at 16 agents","",f"[All 16 counts]({scope}.csv)","",
                      "| Configuration | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Loads | Tile |",
                      "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"])
        for c in subset:
            if c["agents"]!=16:continue
            values=[c["mode"],display(c["tasks_per_hour"],0),display(c["p95_ms"]),display(c["peak_mib"],1),
                    display(c["device_read_ops_per_token"]),display(c["process_disk_bytes_per_token"],1),
                    display(c["fetches"],0),"—" if c["tile_fraction"] is None else f"{c['tile_fraction']:.1%}"]
            lines.append("| "+" | ".join(values)+" |")
    files["REPORT.md"]="\n".join(lines)+"\n"
    return files


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("--check",action="store_true")
    a=p.parse_args()
    for name,value in outputs(a.folder).items():
        target=a.folder/name
        need(not target.is_symlink(),"refuse linked output")
        if a.check or target.exists():need(target.read_text()==value,"report differs at "+name)
        else:
            with target.open("x") as f:f.write(value)
        print(name,len(value))
