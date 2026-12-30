"""Summarize a completed or interrupted capacity sweep, including missing cells.

Only exact reproductions earn credit in the task rate. Timing, peak memory
and I/O still cover every measured request. Device counters include other
processes. Do not mix this report with the separate Cues tuning study.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import io
import json
from pathlib import Path

from capacity import BACKENDS, LIMIT, PROMPTS, validate_reference, read_prefix
import capacity_tuning as auto
from measure import INPUTS, MODEL_SHA, digest, p95


def read(folder,uncached):
    path=folder/("nocache.jsonl" if uncached else "sweep.jsonl")
    meta=json.loads(path.with_suffix(".manifest.json").read_text())
    ref=folder/"reference.json"
    if meta["reference"]!=digest(ref):
        raise ValueError("reference contents changed")
    oracle=json.loads(ref.read_text())
    expected=[q+":" for q,_ in INPUTS[:16]] if meta["cue_check"] else PROMPTS
    if (oracle["prompts"]!=expected or meta["limit"]!=oracle["limit"] or meta["limit"]!=LIMIT or
        meta["model"]!=oracle["model"] or meta["uncached"]!=uncached):
        raise ValueError("reference and manifest differ")
    if meta["cue_check"] and meta["model"]!=MODEL_SHA:
        raise ValueError("wrong cue fixture")
    validate_reference(oracle["samples"])
    if "calibration" in meta:auto.verify(folder,meta,read_prefix,validate_reference)
    plan=meta["plan"]
    if not plan or len({tuple(c[:4]) for c in plan})!=len(plan):
        raise ValueError("invalid plan length or duplicate trial")
    for case in plan:
        scope,mode,n,rep,_=case
        if mode not in BACKENDS[scope] or not 1<=n<=16 or rep<0:
            raise ValueError("invalid trial")
    jobs=[(case,list(range(case[2]))) for case in plan]
    observed=read_prefix(path,jobs,oracle["samples"],meta)
    return meta,observed


def aggregate(meta,rows):
    cells=defaultdict(list)
    for i,(scope,mode,n,rep,key) in enumerate(meta["plan"]):
        cells[scope,mode,n,key].append(rows[i] if i<len(rows) else None)
    for (scope,mode,n,key),group in sorted(cells.items(),key=lambda p:(p[0][0],p[0][2],p[0][1])):
        used=[r for r in group if r is not None]
        requests=[sample for r in used for sample in r["samples"]]
        good=sum(int(sample["matched"]) for sample in requests)
        tokens=sum(sample["tokens"] for sample in requests)
        counters=[r["stats"] for r in used]
        elapsed=sum(s["elapsed_ns"] for s in counters)
        def per_token(name):
            values=[s.get(name) for s in counters]
            return sum(values)/tokens if tokens and all(x is not None and x>=0 for x in values) else None
        peaks=[s.get("peak_rss_bytes") for s in counters]
        peak=max(peaks)/2**20 if peaks and all(x is not None and x>0 for x in peaks) else None
        def latency(name):
            return p95([r[name] for r in requests])/1e6 if requests else None
        state="complete" if len(used)==len(group) else ("partial" if used else "missing")
        if good!=len(requests):
            state+=" with mismatch"
        yield dict(scope=scope,agents=n,mode=mode,tuning=key,status=state,
                   planned=len(group),trials=len(used),responses=len(requests),exact_tasks=good,
                   completed_per_hour=len(requests)*3.6e12/elapsed if elapsed else None,
                   accepted_tokens=tokens,tasks_per_hour=good*3.6e12/elapsed if elapsed else None,
                   p95_ms=latency("elapsed_ns"),p95_first_ms=latency("first_ns"),peak_mib=peak,
                   device_read_ops_per_token=per_token("device_read_ops"),
                   device_read_bytes_per_token=per_token("device_read_bytes"),
                   process_disk_bytes_per_token=per_token("process_disk_read_bytes"),
                   logical_bytes_per_token=per_token("expert_bytes"))


def outputs(folder,uncached):
    meta,rows=read(folder,uncached)
    cells=list(aggregate(meta,rows))
    done=len(rows)
    planned=len(meta["plan"])
    lines=["# Capacity harness results","",
           "**Cues integration check only.** The complete model fits in memory." if meta["cue_check"] else
           "This experiment checks short greedy suffixes against a separate one-lane reference.",
           "",f"{done} of {planned} planned measurements have records. Each task requests up to {LIMIT} "
           "tokens. At N agents a trial launches the first N distinct prompts once each. "
           "Compare modes at the same N. The task mix changes with concurrency.","",
           f"GGUF size {meta['model_bytes']:,} bytes. Host memory {meta['mem_bytes']/2**30:g} GiB. "
           f"Checkpoint SHA-256 `{meta['model']}`. "
           +("The two offload arms requested F_NOCACHE." if uncached else "Normal file caching was enabled."),"",
           "Only matching suffixes count toward exact tasks per hour. The time denominator, nearest-rank p95, "
           "peak RSS and accepted token count include all measured work, including mismatches. SSD reads are "
           "device-wide. Process bytes are a different OS counter. Ollama peak RSS samples the server and "
           "runner together. A dash means no observation. A missing row has no result, never a zero rate.",""]
    if "calibration" in meta:
        calibration=auto.paths(folder,uncached)
        tasks=json.loads(calibration["manifest"].read_text())["plan"]
        lines.extend(["## Separate calibration","",
                      f"Selection used {len(tasks)} trials and {sum(c[2] for c in tasks)} requests. "
                      "All candidates see the same development prompts in each block. "
                      "The one-lane stock engine reproduced the reference on all 24 inputs. "
                      "Only the 16 evaluation prompts appear in the measurements below.","",
                      "| Scope | Backend | Frozen setting |","| --- | --- | --- |"])
        choice=json.loads(calibration["selection"].read_text())
        for scope in sorted(choice):
            for name,key in sorted(choice[scope].items()):lines.append(f"| {scope} | {name} | {key} |")
        lines.append("")
    files={}
    def fmt(x,n=1):
        return "—" if x is None else f"{x:,.{n}f}"
    for scope in ("engine","server"):
        subset=[c for c in cells if c["scope"]==scope]
        if not subset:continue
        f=io.StringIO()
        writer=csv.DictWriter(f,list(subset[0]),lineterminator="\n")
        writer.writeheader()
        writer.writerows(subset)
        files[scope+".csv"]=f.getvalue()
        lines+=["## "+scope.title(),"",f"[All counters]({scope}.csv)","",
                "| Agents | Mode | Status | Exact / returned | Completed/h | Exact tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token |",
                "| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
        for c in subset:
            fraction=f"{c['exact_tasks']}/{c['responses']}" if c["responses"] else "—"
            lines.append("| "+" | ".join([str(c["agents"]),c["mode"],c["status"],fraction,
                        fmt(c["completed_per_hour"],0),fmt(c["tasks_per_hour"],0),fmt(c["p95_ms"]),fmt(c["peak_mib"]),
                        fmt(c["device_read_ops_per_token"],2),fmt(c["process_disk_bytes_per_token"])])+" |")
        lines.append("")
    files["REPORT.md"]="\n".join(lines)
    return files


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("--uncached",action="store_true")
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--check",action="store_true")
    args=p.parse_args()
    reports=outputs(args.folder,args.uncached)
    if not args.check:args.out.mkdir(exist_ok=True,parents=True)
    for name,text in reports.items():
        dst=args.out/name
        if dst.exists() or args.check:
            if dst.read_text()!=text:raise ValueError("report differs, choose a fresh output path")
        else:
            with dst.open("x") as f:f.write(text)
        print(dst)
