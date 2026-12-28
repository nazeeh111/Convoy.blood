"""Matched comparison of cache layouts or scheduling orders at fixed capacity."""
from __future__ import annotations
import argparse
from collections import defaultdict
import csv
import io
import json
import math
import os
from pathlib import Path
import platform
import random
import statistics
import sys

from measure import Counters, MODEL_SHA, digest, engine, guard, http, p95, result, verify
from ranges import MODEL, BASE, configuration

LAYOUTS=("slots","planes")
SCOPES=("engine","server")


def plan(agents,sweep=0):
    arms=("cyclic","sweep") if sweep else LAYOUTS
    for rep in range(4):
        counts=agents.copy()
        random.Random(6101+rep).shuffle(counts)
        for n in counts:
            ids=list(range(24))
            random.Random(8117+n*101+rep).shuffle(ids)
            for scope in (SCOPES if (rep+n)%2==0 else SCOPES[::-1]):
                reverse=(rep in (1,2)) ^ (n%2==0) ^ (scope=="server")
                for arm in (arms[::-1] if reverse else arms):
                    yield scope,n,rep,arm,ids


def command(arm,n,uncached,sweep):
    mode,cmd=configuration("span4",n,uncached)
    cmd.extend(["--cache-layout","planes" if sweep else arm])
    if arm=="sweep":cmd.extend(["--sweep-turns",sweep])
    return mode,cmd


def verify_row(row,case,uncached,sweep=0):
    scope,n,rep,arm,ids=case
    field="owner" if sweep else "layout"
    if (row["scope"],row["agents"],row["repeat"],row[field],row["order"])!=case:
        raise ValueError("unpaired result")
    layout="planes" if sweep else arm
    slack=sweep if arm=="sweep" else 0
    mode,cmd=command(arm,n,uncached,sweep)
    if scope=="server":cmd[1]="serve"
    if row["cmd"]!=list(map(str,cmd)) or row["mode"]!=mode:
        raise ValueError("wrong invocation")
    verify(ids,row["samples"])
    s=row["stats"]
    if not (s["completed"]==24 and s["accepted_tokens"]==100 and s["failures"]==s["rejected"]==s["cancelled"]==0
            and s["max_turn_gap"]<=n+slack and s["max_dispatches_per_turn"]<=8
            and s["cache_bytes"]==4*49152 and s["expert_bytes"]==49152*s["fetches"]
            and s["cache_bands"]==(3 if layout=="planes" else 1)
            and 0<s["widest_read"]<=4 and s["read_batches"]+s["merged_fetches"]==s["fetches"]
            and s["io_segments"]>=s["pread_calls"]>=3*s["read_batches"]
            and s["dispatches"]==s["fetches"]+s["hits"]):
        raise ValueError("numerical, cache, or accounting mismatch")
    if sweep and not (s["turn_gap_limit"]==n+slack and s["sweep_turns"]==slack
                      and 0<=s["urgent_turns"]<=s["owner_turns"]
                      and (slack or not s["urgent_turns"])):
        raise ValueError("incorrect scheduling threshold or service bound")
    if layout=="slots" and (s["contiguous_reads"] or s["io_segments"]<3*s["fetches"]):
        raise ValueError("unexpected destination merge on row slots")
    if layout=="planes" and s["merged_fetches"] and not s["contiguous_reads"]:
        raise ValueError("no range was compacted")
    if not math.isclose(row["tasks_per_hour"],24*3.6e12/s["elapsed_ns"]):
        raise ValueError("incorrect stored rate")


def load(folder,require_complete=True):
    meta=json.loads((folder/"manifest.json").read_text())
    if meta["model"]!=MODEL_SHA or meta["workload"]!=digest("examples/cues.json"):
        raise ValueError("different fixture")
    sweep=meta.get("sweep_turns",0)
    cases=list(plan(meta["agents"],sweep))
    rows=[json.loads(line) for line in (folder/"trials.jsonl").read_text().splitlines()]
    if len(rows)>len(cases) or (require_complete and len(rows)!=len(cases)):
        raise ValueError("wrong trial count")
    for row,case in zip(rows,cases):
        verify_row(row,case,meta["uncached"],sweep)
    for a,b in zip(rows[::2],rows[1::2]):
        if a["stats"]["rank_outputs"]!=b["stats"]["rank_outputs"]:
            raise ValueError("different amount of routed work")
    return meta,cases,rows


def measure(args):
    if args.uncached and sys.platform!="darwin":
        raise ValueError("F_NOCACHE requires Darwin")
    if args.min_free_percent and sys.platform!="darwin":
        raise ValueError("the optional memory-pressure guard requires Darwin")
    if len(set(args.agents))!=len(args.agents) or args.reserve_gib<1:
        raise ValueError("choose unique counts and a positive disk reserve")
    if Path(MODEL).stat().st_size!=1525408 or digest(MODEL)!=MODEL_SHA:
        raise ValueError("expected Cues")
    suffix="dylib" if sys.platform=="darwin" else "so"
    files=["build/convoy",f"build/lib/libconvoy_native.{suffix}",f"build/lib/libconvoy_counters.{suffix}"]
    sources=[f"bench/{name}.py" for name in ("layouts","measure","ranges","wire","sampling")]
    meta=dict(model=MODEL_SHA,workload=digest("examples/cues.json"),agents=args.agents,
              uncached=args.uncached,cpu=platform.machine(),system=platform.system(),os_version=platform.release(),
              mem_bytes=os.sysconf("SC_PAGE_SIZE")*os.sysconf("SC_PHYS_PAGES"),
              device=os.getenv("CONVOY_DEVICE","disk0" if sys.platform=="darwin" else None),
              binaries={f:digest(f) for f in files},sources={f:digest(f) for f in sources})
    if args.sweep_turns:
        meta.update(sweep_turns=args.sweep_turns,reserve_gib=args.reserve_gib,
                    min_free_percent=args.min_free_percent)
    out=args.output
    out.mkdir(exist_ok=True,parents=True)
    guard(out,args.reserve_gib,args.min_free_percent)
    manifest=out/"manifest.json"
    data=out/"trials.jsonl"
    if manifest.exists():
        if json.loads(manifest.read_text())!=meta:raise ValueError("input or artifact drift")
    else:
        if data.exists():raise ValueError("unexpected data before manifest")
        with manifest.open("x") as f:json.dump(meta,f,indent=2);f.write("\n")
    if not data.exists():data.touch(exist_ok=False)
    _,cases,stored=load(out,False)
    counters=Counters()
    with data.open("a") as f:
        for i,case in enumerate(cases[len(stored):],start=len(stored)+1):
            guard(out,args.reserve_gib,args.min_free_percent)
            scope,n,rep,arm,ids=case
            mode,cmd=command(arm,n,args.uncached,args.sweep_turns)
            idle=counters.environment()
            samples,s=engine(cmd,ids) if scope=="engine" else http(cmd,ids,mode,n,counters)
            row=result(scope,mode,n,BASE,rep,ids,s,samples,idle,cmd)
            row["owner" if args.sweep_turns else "layout"]=arm
            verify_row(row,case,args.uncached,args.sweep_turns)
            f.write(json.dumps(row,separators=(",",":"),allow_nan=False)+"\n")
            f.flush()
            os.fsync(f.fileno())
            print(i,len(cases),scope,n,rep,arm,s["io_segments"],round(row["tasks_per_hour"]),flush=True)


def summarize(folder):
    meta,cases,rows=load(folder)
    groups=defaultdict(list)
    field="owner" if meta.get("sweep_turns") else "layout"
    for r in rows:groups[r["scope"],r["agents"],r[field]].append(r)
    results={}
    for key,group in groups.items():
        scope,n,arm=key
        if len(group)!=4 or sorted(x["repeat"] for x in group)!=list(range(4)):
            raise ValueError("incomplete matched block")
        s=[r["stats"] for r in group]
        samples=[q for r in group for q in r["samples"]]
        def total(name):
            vals=[v.get(name) for v in s]
            return sum(vals) if all(x is not None and x>=0 for x in vals) else None
        def ratio(name,denominator):
            value=total(name)
            return value/denominator if value is not None else None
        rate=len(samples)*3.6e12/total("elapsed_ns")
        results[key]=dict(scope=scope,agents=n,**{field:arm},completed=96,tokens=400,
            tasks_per_hour=rate,p95_ms=p95([i["elapsed_ns"] for i in samples])/1e6,
            p95_first_ms=p95([i["first_ns"] for i in samples])/1e6,
            peak_mib=max(x["peak_rss_bytes"] for x in s)/2**20,
            process_bytes_per_token=ratio("process_disk_read_bytes",400),
            device_ops_per_token=ratio("device_read_ops",400),
            device_bytes_per_token=ratio("device_read_bytes",400),
            process_bytes_per_payload_byte=ratio("process_disk_read_bytes",total("expert_bytes")),
            calls_per_token=total("pread_calls")/400,
            segments_per_token=total("io_segments")/400,
            logical_bytes_per_token=total("expert_bytes")/400,
            whole_range_calls=total("contiguous_reads"),fetches=total("fetches"),
            max_turn_gap=max(x["max_turn_gap"] for x in s))
        if field=="owner":
            results[key].update(urgent_turns=total("urgent_turns"),owner_turns=total("owner_turns"),
                                shared_decode_reads=total("decode_shared_reads"),decode_misses=total("decode_misses"),
                                worst_first_dispatch_ms=max(x["max_first_dispatch_ns"] for x in s)/1e6)
    return meta,results,groups


def outputs(folder):
    meta,cells,groups=summarize(folder)
    if meta.get("sweep_turns"):
        from order_report import render
        return render(meta,cells,groups)
    counts=meta["agents"]
    high=[n for n in counts if n>=8]
    def fmt(x,d=0):
        return "—" if x is None else f"{x:,.{d}f}"
    def comparison(scope,key):
        pairs=[(cells[scope,n,"slots"][key],cells[scope,n,"planes"][key]) for n in high]
        if not pairs or any(not base or value is None for base,value in pairs):return "—"
        return f"{statistics.median(y/x-1 for x,y in pairs):+.1%}"
    lines=["# Cache layout comparison","",
           "Both configurations use four slots, a four-expert read limit, zero intentional delay "
           "and synchronous execution. Only the placement of weight slices in RAM differs. "
           +("The run requested F_NOCACHE." if meta["uncached"] else "The run used normal file caching."),"",
           f"Each cell pools four permutations of 24 tasks. Across both scopes all {len(cells)*96:,} "
           "responses matched their targets. Device operation counts include other activity on the same SSD. "
           "Process bytes and logical expert payloads are separate counters. "
           "A dash means that an observation was unavailable or a zero denominator prevented comparison.","",
           "## Tensor planes relative to ordinary slots","",
           "Median of per-concurrency changes at "+", ".join(map(str,high))+" agents. "
           "Matched wins compare completion rates on the same prompt order within each repeat.","",
           "| Scope | Destination segments/token | Process B/payload B | Process B/token | Tasks/h | p95 | Matched wins |",
           "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    files={}
    for scope in SCOPES:
        wins=sum(a["stats"]["elapsed_ns"]<b["stats"]["elapsed_ns"] for n in high
                 for a,b in zip(groups[scope,n,"planes"],groups[scope,n,"slots"],strict=True))
        changes=[comparison(scope,k) for k in ("segments_per_token","process_bytes_per_payload_byte",
                                               "process_bytes_per_token","tasks_per_hour","p95_ms")]
        lines.append("| "+" | ".join([scope,*changes,f"{wins}/{4*len(high)}"])+" |")
    for scope in SCOPES:
        values=[cells[scope,n,k] for n in counts for k in LAYOUTS]
        buf=io.StringIO()
        writer=csv.DictWriter(buf,list(values[0]),lineterminator="\n")
        writer.writeheader()
        writer.writerows(values)
        files[scope+".csv"]=buf.getvalue()
        lines.extend(["",f"## {scope.title()}","",f"[Complete results]({scope}.csv)","",
            "| Agents | Layout | Tasks/h | p95 ms | Peak MiB | Process B/token | SSD ops/token | B/payload B |",
            "| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |"])
        for item in values:
            if item["agents"] in (1,4,8,16):
                lines.append("| "+" | ".join([str(item["agents"]),item["layout"],fmt(item["tasks_per_hour"]),
                     fmt(item["p95_ms"],1),fmt(item["peak_mib"],1),fmt(item["process_bytes_per_token"]),
                     fmt(item["device_ops_per_token"],2),fmt(item["process_bytes_per_payload_byte"],3)])+" |")
        losses=[n for n in counts if cells[scope,n,"slots"]["tasks_per_hour"]>cells[scope,n,"planes"]["tasks_per_hour"]]
        if losses:lines+=["","The plane layout had lower throughput at these agent counts — "+", ".join(map(str,losses))+"."]
    files["REPORT.md"]="\n".join(lines)+"\n"
    return files


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    parser.add_argument("--agents",type=int,nargs="+",default=list(range(1,17)),choices=range(1,17))
    parser.add_argument("--uncached",action="store_true")
    parser.add_argument("--sweep-turns",type=int,default=0,help="compare owners on tensor planes")
    parser.add_argument("--reserve-gib",type=int,default=2)
    parser.add_argument("--min-free-percent",type=int,default=0,choices=range(101))
    parser.add_argument("--check",action="store_true")
    args=parser.parse_args()
    if not 0<=args.sweep_turns<=4096:parser.error("expected 0 to 4096 turns")
    if not args.check:measure(args)
    for name,data in outputs(args.output).items():
        dest=args.output/name
        if dest.exists() or args.check:
            if dest.read_text()!=data:raise ValueError("stale report")
        else:
            with dest.open("x") as f:f.write(data)
        print(dest)
