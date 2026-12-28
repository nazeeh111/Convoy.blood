"""Rebuild the range experiment tables using raw observations, not saved rates."""
from collections import defaultdict
import argparse
import csv
import io
import json
from pathlib import Path
import statistics

from measure import p95
from ranges import ARMS, read

SCOPES=("engine","server")
LABELS={"interleaved":"Interleaved","convoy":"Share","drain":"Drain","span4":"Span4"}


def require(ok,why):
    if not ok:raise ValueError(why)


def pool(rows):
    rows=sorted(rows,key=lambda r:r["repeat"])
    require([r["repeat"] for r in rows]==list(range(4)), "expected four repeats")
    require(sorted(r["position"] for r in rows)==list(range(4)),"unbalanced order")
    s=[r["stats"] for r in rows]
    samples=[item for r in rows for item in r["samples"]]
    dt=sum(x["elapsed_ns"] for x in s)
    tokens=sum(x["tokens"] for x in samples)
    require(len(samples)==96 and tokens==400,"inconsistent accepted work")
    def total(key):
        values=[x.get(key) for x in s]
        if any(v is None or v<0 for v in values):return None
        return sum(values)
    def per_token(key):
        num=total(key)
        return num/tokens if num is not None else None
    duration=[x["elapsed_ns"] for x in s]
    idle=[r["idle"] for r in rows]
    idle_ops=[i["device_ops"] for i in idle]
    return dict(scope=rows[0]["scope"],agents=rows[0]["agents"],arm=rows[0]["arm"],
                repeats=len(rows),tasks=len(samples),tokens=tokens,tasks_per_hour=len(samples)*3.6e12/dt,
                p95_ms=p95([x["elapsed_ns"] for x in samples])/1e6,
                p95_first_ms=p95([x["first_ns"] for x in samples])/1e6,
                peak_mib=max(x["peak_rss_bytes"] for x in s)/2**20,
                calls_per_token=per_token("pread_calls"),
                process_bytes_per_token=per_token("process_disk_read_bytes"),
                device_ops_per_token=per_token("device_read_ops"),
                device_bytes_per_token=per_token("device_read_bytes"),
                logical_bytes_per_token=per_token("expert_bytes"),
                process_bytes_per_fetch=(total("process_disk_read_bytes")/total("fetches")
                                         if total("process_disk_read_bytes") is not None else None),
                fetches=total("fetches"),ranges=total("read_batches"),
                merged=total("merged_fetches"),assists=total("eviction_assists"),
                shared_decode_reads=total("decode_shared_reads"),
                extra_consumers=total("additional_lanes_on_miss"),
                max_turn_gap=max(x["max_turn_gap"] for x in s),
                max_dispatches_per_turn=max(x["max_dispatches_per_turn"] for x in s),
                read_fraction=total("read_ns")/dt,
                slowest_rate=24*3.6e12/max(duration),fastest_rate=24*3.6e12/min(duration),
                background_ops_per_s=(sum(idle_ops)*1e9/sum(i["duration_ns"] for i in idle)
                                      if all(x is not None and x>=0 for x in idle_ops) else None))


def prepare(path):
    meta,plan,rows=read(path)
    require(len(plan)==len(rows),"incomplete run")
    results=defaultdict(list)
    runs=defaultdict(list)
    for row in rows:
        scope,n,arm=row["scope"],row["agents"],row["arm"]
        results[scope,n,arm].append(row)
        runs[scope,n,row["repeat"]].append(row)
    for block in runs.values():
        require([r["position"] for r in block]==[0,1,2,3],"broken matched block")
        require(all(r["order"]==block[0]["order"] for r in block),"unmatched task order")
        require(len({r["stats"]["rank_outputs"] for r in block})==1,"unmatched rank count")
    cells={key:pool(group) for key,group in results.items()}
    for scope in meta["scopes"]:
        for n in meta["agents"]:
            pairs=set()
            for rep in range(4):
                order=[r["arm"] for r in runs[scope,n,rep]]
                pairs.update(zip(order,order[1:]))
            require(len(pairs)==12,"unbalanced predecessor pairs")
            for arm in ARMS:
                base=results[scope,n,"convoy"]
                trial=results[scope,n,arm]
                cells[scope,n,arm]["wins_vs_share"]=sum(
                    a["stats"]["elapsed_ns"]<b["stats"]["elapsed_ns"]
                    for a,b in zip(trial,base,strict=True))
    return meta,cells


def fmt(x,precision=0):
    return "—" if x is None else f"{x:,.{precision}f}"


def change(cells,scope,agents,reference,challenger,metric):
    ratios=[]
    for n in agents:
        x=cells[scope,n,reference][metric]
        y=cells[scope,n,challenger][metric]
        if x is None or y is None or x<=0:return None
        ratios.append(y/x-1)
    return statistics.median(ratios)


def delta_label(x):
    return "—" if x is None else f"{x:+.1%}"


def render(path):
    meta,cells=prepare(path)
    agents=sorted(meta["agents"])
    scopes=meta["scopes"]
    high=[n for n in agents if n>=8]
    uncached=meta["uncached"]
    lines=["# "+("Read ranges with F_NOCACHE" if uncached else "Read ranges with normal file caching"),"",
           f"{len(cells)*4:,} timed runs, {len(cells)*96:,} exact completions and {len(cells)*400:,} accepted tokens. "
           "All policies use four expert slots, zero intentional wait and synchronous computation. "
           "Each point pools four matched runs. See the [design](../../../docs/range-experiment.md), "
           "[raw observations](trials.jsonl) and [artifact digests](manifest.json).","",
           "Share consumes one key for all waiting requests. Drain also finishes pending work on a "
           "resident entry before evicting it. Span4 adds reads of up to four adjacent selected IDs. "
           "One call means one positional read into the cache. Process bytes are OS disk accounting. "
           "SSD operations measure the entire device and include other work.","",
           "## Changes at higher concurrency","",
           f"Median of per-concurrency changes over {', '.join(map(str,high))} agents. "
           "A negative change means fewer calls, fewer process bytes or lower latency. "
           "A positive rate change means more completed tasks per hour.","",
           "| Scope | Comparison | Calls/token | Process B/token | Tasks/h | p95 | Faster matched runs |",
           "| --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    passes=[]
    for scope in scopes:
        for arm,ref in (("drain","convoy"),("span4","drain"),("span4","convoy"),("span4","interleaved")):
            values=[change(cells,scope,high,ref,arm,k) for k in
                    ("calls_per_token","process_bytes_per_token","tasks_per_hour","p95_ms")]
            votes="—"
            if ref=="convoy":
                wins=sum(cells[scope,n,arm]["wins_vs_share"] for n in high)
                votes=f"{wins}/{len(high)*4}"
            if arm=="span4" and ref=="convoy":
                passes.append(None not in values and values[0]<=-.1 and values[1]<=-.1 and values[2]>0 and values[3]<=0)
            lines.append("| "+" | ".join([scope,LABELS[arm]+" vs "+LABELS[ref],
                                           *map(delta_label,values),votes])+" |")
    lines.append("")
    if uncached and high==list(range(8,17)) and set(scopes)==set(SCOPES):
        verdict="met" if all(passes) else "missed"
        lines.append(f"Span4 {verdict} the preselected thresholds against Share for this workload. "
                     "The threshold is a deployment heuristic for the fixture. Four repeats do not "
                     "establish a population effect or a speedup on a larger model.")
        lines.append("")
    files={}
    for scope in scopes:
        out=io.StringIO()
        group=[cells[scope,n,a] for n in agents for a in ARMS]
        w=csv.DictWriter(out,list(group[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(group)
        files[scope+".csv"]=out.getvalue()
        lines.extend([f"## {scope.title()}","",f"[All measurements for this scope]({scope}.csv)","",
                      "| Agents | Policy | Tasks/h | p95 ms | Peak MiB | Calls/token | Process B/token | SSD ops/token |",
                      "| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |"])
        for n in agents:
            if n not in (1,4,8,16):continue
            for arm in ARMS:
                x=cells[scope,n,arm]
                lines.append("| "+" | ".join([str(n),LABELS[arm],fmt(x["tasks_per_hour"]),
                    fmt(x["p95_ms"],1),fmt(x["peak_mib"],1),fmt(x["calls_per_token"],2),
                    fmt(x["process_bytes_per_token"]),fmt(x["device_ops_per_token"],2)])+" |")
        lines.append("")
        for field,label,sign in [("tasks_per_hour","lower throughput",1),("p95_ms","higher p95",-1)]:
            loss=[str(n) for n in agents if sign*cells[scope,n,"span4"][field]<sign*cells[scope,n,"convoy"][field]]
            if loss:lines.append(f"* Span4 had {label} than Share at {', '.join(loss)} agents.")
            else:lines.append(f"* No measured point had {label} with Span4 than with Share.")
        lines.append("")
    files["REPORT.md"]="\n".join(lines)
    return files


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("path",type=Path)
    ap.add_argument("--check",action="store_true")
    args=ap.parse_args()
    for name,data in render(args.path).items():
        f=args.path/name
        if args.check or f.exists():
            require(f.read_text()==data,f"report does not match raw data: {name}")
        else:
            with f.open("x") as out:out.write(data)
        print(f)
