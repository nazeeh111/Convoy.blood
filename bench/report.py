"""Validate and pool completed runs. Pure standard library, no weights needed."""
from __future__ import annotations
import argparse
from collections import defaultdict
import csv
import io
import json
import math
from pathlib import Path
import statistics

import chat_workload
from fixtures import F32, Q4, checkpoint
from measure import args_for, candidates, digest, p95, result, settings, verify

FIELDS = ("scope", "mode", "agents", "tuning", "repeat", "order")
BACKENDS = {
    "engine": ("convoy", "interleaved", "llama-batch"),
    "server": ("convoy", "interleaved", "llama-server", "ollama"),
}
ROOT = Path(__file__).resolve().parents[1]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check_run(path, *, calibration=False):
    """Rebuild the advertised rates from the raw, per-request observations."""
    receipt = json.loads(path.with_suffix(".manifest.json").read_text())
    model=checkpoint(receipt["model"])
    chat=bool(receipt.get("chat"))
    if chat:require(receipt.get("range_tuning") and len(receipt["chat"])==64,"unexpected chat manifest")
    if model==Q4:
        require(receipt.get("range_tuning") and receipt.get("converter"),"incomplete quantized receipt")
    require(receipt["workload"] == digest(ROOT/"examples/cues.json"), "workload changed")
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    require(len(rows) == len(receipt["plan"]) > 0, "missing or extra measurements")
    cells = set()
    orders = {}
    for row, case in zip(rows, receipt["plan"], strict=True):
        scope, mode, n, key, rep, ids = case
        require([row[f] for f in FIELDS] == case, "measurement plan changed")
        require(mode in BACKENDS[scope] and 1 <= n <= 16, "unexpected backend or concurrency")
        require(tuple(case[:5]) not in cells, "duplicate run")
        cells.add(tuple(case[:5]))
        require(orders.setdefault((n,rep), ids) == ids, "implementations ran different task orders")
        require(sorted(ids) == (list(range(24,32)) if calibration else list(range(len(ids)))),
                "unexpected evaluation partition")
        if receipt.get("range_tuning"):
            require(key in candidates(mode,True,chat=chat),"unscheduled tuning candidate")
            argv=args_for(mode,n,settings(mode,key),model.label,receipt["uncached"],chat=chat,scope=scope)
            if scope=="server" and mode in ("convoy","interleaved"):argv[1]="serve"
            require(row["cmd"]==list(map(str,argv)), "wrong invocation")
        stats = row["stats"]
        samples = row["samples"]
        verify(ids,samples,chat=chat)
        if chat:chat_workload.verify_stats(scope,mode,n,stats,samples,row["cmd"])
        require(len(ids) == stats["completed"] >= n, "missing completed task")
        require(sum(s["tokens"] for s in samples) == stats["accepted_tokens"], "token total changed")
        require(not any(stats.get(k,0) for k in ("failures","cancelled","rejected")), "failed task")
        if mode in ("convoy","interleaved"):
            require(stats["max_turn_gap"] <= n, "cyclic service bound exceeded")
            require(stats["dispatches"] == stats["hits"]+stats["fetches"], "inconsistent dispatches")
            batches=stats.get("read_batches",stats["fetches"])
            require(stats["pread_calls"] >= 3*batches, "missing matrix reads")
            if receipt.get("range_tuning"):
                limit=4 if "--read-span" in row["cmd"] else 1
                require(stats["cache_bytes"]==4*model.stride and stats["expert_bytes"]==model.stride*stats["fetches"],
                        "unexpected cache budget or payload")
                require(stats["cache_bands"]==(3 if "--cache-layout" in row["cmd"] else 1),
                        "unexpected cache layout")
                require(0<stats["widest_read"]<=limit and stats["io_segments"]>=stats["pread_calls"] and
                        stats["max_dispatches_per_turn"]<=2*limit and
                        batches+stats["merged_fetches"]==stats["fetches"]<=limit*batches,
                        "invalid grouping or scheduling counters")
            if mode == "interleaved" or n == 1:
                require(stats["additional_lanes"] == 0, "unexpected shared work")
        if mode == "ollama":
            require(stats.get("rss_processes")==2 and stats.get("version")=="0.40.22",
                    "missing Ollama child or wrong version")
        rebuilt = result(*case,stats,samples,row["idle"],row["cmd"])
        for field, value in rebuilt.items():
            if isinstance(value,float):
                require(math.isfinite(value) and math.isclose(row[field],value,rel_tol=1e-10),
                        f"derived {field} changed")
            elif value is None:
                require(row[field] is None, f"synthetic data in {field}")
    return receipt,rows


def pooled(rows):
    """Weight rates by total time, latencies by requests, I/O by tokens."""
    scope,mode,n = (rows[0][k] for k in ("scope","mode","agents"))
    keys = {r["tuning"] for r in rows}
    require(len(keys)==1, "different configurations in a reported cell")
    data = [r["stats"] for r in rows]
    requests = [s for r in rows for s in r["samples"]]
    tokens = sum(d["accepted_tokens"] for d in data)
    seconds = sum(d["elapsed_ns"] for d in data)/1e9
    def total(k):
        vals = [d.get(k) for d in data]
        return sum(vals) if all(x is not None and x>=0 for x in vals) else None
    def rate(k):
        numerator = total(k)
        return numerator/tokens if numerator is not None else None
    def peak(k):
        vals = [d.get(k) for d in data]
        return max(vals)/2**20 if all(v is not None and v>0 for v in vals) else None
    idle = [r["idle"] for r in rows]
    idle_ops = [r["device_ops"] for r in idle]
    background = (sum(idle_ops)*1e9/sum(r["duration_ns"] for r in idle)
                  if all(x is not None and x>=0 for x in idle_ops) else None)
    cell=dict(agents=n,mode=mode,tuning=next(iter(keys)),trials=len(rows),
                completed=len(requests),accepted_tokens=tokens,seconds=seconds,
                tasks_per_hour=len(requests)*3600/seconds,
                p95_ms=p95([s["elapsed_ns"] for s in requests])/1e6,
                p95_first_ms=p95([s["first_ns"] for s in requests])/1e6,
                peak_mib=peak("peak_rss_bytes"),
                peak_method="sampled server + runner" if mode=="ollama" else "process high-water",
                peak_sampled_mib=peak("sampled_rss_bytes"),
                device_read_ops_per_token=rate("device_read_ops"),
                device_read_bytes_per_token=rate("device_read_bytes"),
                process_disk_bytes_per_token=rate("process_disk_read_bytes"),
                logical_expert_bytes_per_token=rate("expert_bytes"),
                fetches=total("fetches"),shared_decode_reads=total("decode_shared_reads"),
                decode_misses=total("decode_misses"),extra_lanes_on_miss=total("additional_lanes_on_miss"),
                idle_device_ops_per_sec=background,
                slowest_trial_tasks_per_hour=min(r["tasks_per_hour"] for r in rows),
                fastest_trial_tasks_per_hour=max(r["tasks_per_hour"] for r in rows))
    if any("cached" in s for s in requests):
        cell.update(prompt_tokens=sum(s["prefill"] for s in requests),
                    cached_prompt_tokens=sum(s["cached"] for s in requests),
                    reported_eval_count=sum(s["reported_eval"] for s in requests),
                    peak_active_requests=max((s.get("peak_active_requests",0) for s in data),default=0) or None,
                    max_decoders_on_miss=max((s.get("max_decoders_on_miss",0) for s in data),default=0)
                        if mode in ("convoy","interleaved") else None)
    return cell


def aggregate(rows, *, require_all=True):
    grouped = defaultdict(list)
    for r in rows:
        grouped[r["scope"],r["mode"],r["agents"]].append(r)
    result = {}
    repeats = {r["repeat"] for r in rows}
    require(repeats==set(range(len(repeats))),"nonconsecutive repeats")
    for scope, modes in BACKENDS.items():
        result[scope] = []
        for n in range(1,17):
            for mode in modes:
                group = grouped.get((scope,mode,n))
                if not group and not require_all:
                    continue
                require(group,f"missing {scope} {mode} {n}")
                require(len(group)==len(repeats) and {r["repeat"] for r in group}==repeats,
                        f"missing or duplicate repetition at {scope} {mode} {n}")
                result[scope].append(pooled(group))
    return result


def display(value, digits=2):
    return "—" if value is None else f"{value:,.{digits}f}"


def markdown(cells,receipt):
    count=sum(r["completed"] for rows in cells.values() for r in rows)
    trials=sum(r["trials"] for rows in cells.values() for r in rows)
    with_ollama=any(r["mode"]=="ollama" for r in cells["server"])
    model=checkpoint(receipt["model"])
    size="1.5 MB" if model==F32 else "511,616-byte"
    precision="" if model==F32 else " with Q4_0 experts"
    lines=["# Cues CPU measurements","",
           f"{count:,} checked responses across {trials} timed runs on {receipt['cpu']} {receipt['system']} "
           f"{receipt['os_version']} with {receipt['mem_bytes']/2**30:g} GiB RAM. "
           "Every response matched its target, prompt length and accepted byte-token count. "
           f"Cues is a {size} locally trained memorization fixture{precision}. Its weights fit in memory.","",
           "The CSV files include every concurrency, pooled p95 to first text, raw trial ranges, "
           "the selected settings and physical read counters. Rates divide completed requests by "
           "total elapsed time. Latencies use nearest rank on all requests in the cell. "
           "Peak memory is the largest trial RSS." +
           (" Ollama uses the sampled sum of the Go server and runner, which can miss short peaks "
            "and double-count shared pages." if with_ollama else " This sweep has no Ollama measurements."),"",
           "**Device-wide I/O includes every process on the physical drive.** "
           "The 100 ms pre-run observations in the CSVs measure background traffic. "
           "Unrelated reads can overwhelm these short trials. The process byte counter and logical "
           "expert fetches answer separate questions. A dash means unavailable or inapplicable.",""]
    if receipt.get("chat"):
        lines[0]="# Cues chat on CPU"
        lines.extend(["Each server received one user message per request. Convoy and Ollama used "
                      "`/api/chat`. The llama.cpp server used `/v1/chat/completions`. The direct engines "
                      "received matching, already formatted ChatML. The [study design](../../docs/chat-benchmark.md) "
                      "explains timing, EOS accounting, prompt caching and the tuning grid.","",
                      "The following counts pool all server concurrency levels. The accepted token denominator "
                      "excludes EOS. The two upstream servers include EOS in their own evaluation counts. "
                      "Prefix reuse concerns prompt tokens. A shared expert load concerns immutable weights.","",
                      "| Server | Input tokens | Cached input tokens | Reported output count | Accepted tokens |",
                      "| --- | ---: | ---: | ---: | ---: |"])
        for mode in BACKENDS["server"]:
            matching=[r for r in cells["server"] if r["mode"]==mode]
            if not matching:continue
            keys=("prompt_tokens","cached_prompt_tokens","reported_eval_count","accepted_tokens")
            lines.append("| "+mode+" | "+" | ".join(f"{sum(c[k] for c in matching):,}" for k in keys)+" |")
        lines.append("")
    if receipt.get("range_tuning"):
        lines.extend([f"Each offload arm used four {model.stride/1024:g} KiB expert slots. Calibration chose settings for "
                      "each scope separately on eight other prompts at one and eight agents. "
                      "The benchmark fixes each winner for all 16 concurrency levels. "
                      "See [the tuning records](tuning.jsonl) and [the protocol](../../docs/benchmark.md).","",
                      "| Scope | Implementation | Chosen setting |","| --- | --- | --- |"])
        for scope,rows in cells.items():
            for mode in BACKENDS[scope]:
                chosen={r["tuning"] for r in rows if r["mode"]==mode}
                if chosen:
                    require(len(chosen)==1,"setting varies with concurrency")
                    lines.append(f"| {scope} | {mode} | `{next(iter(chosen))}` |")
        lines.append("")
    if receipt.get("uncached"):
        detail="" if receipt.get("range_tuning") else "Both used two slots, zero intentional wait and synchronous execution. "
        lines.extend(["The two offload arms requested Darwin F_NOCACHE on the model descriptor. "
                      +detail+"Process disk bytes are charged by the OS. Read operations remain device-wide.",""])
    for scope,rows in cells.items():
        if not rows:
            continue
        lines.extend([f"## {scope.title()}","",
                      f"[All {len(rows)} cells]({scope}.csv)",""])
        if scope=="engine":
            if not any(r["mode"]=="llama-batch" for r in rows):
                lines.append("The engine consumes a fixed queue of raw generation requests.")
            else:
                lines.append("The direct batched engine uses the clean llama.cpp library." +
                         (" Ollama delegates this GGUF to llama.cpp. Its additional HTTP and scheduling "
                          "work appears in the server measurements." if with_ollama else ""))
        else:
            lines.append("Streaming HTTP/1.1 runs over inherited, connected local sockets. "
                         "Timing ends after the client processes the final reply." +
                         (" The Ollama row uses the pinned server handlers with a descriptor transport adapter."
                          if with_ollama else ""))
        lines.extend(["","| Agents | Implementation | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Logical fetches |",
                      "| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |"])
        for r in rows:
            if r["agents"] in (1,2,4,8,16):
                lines.append("| "+" | ".join([str(r["agents"]),r["mode"],
                    display(r["tasks_per_hour"],0),display(r["p95_ms"]),display(r["peak_mib"],1),
                    display(r["device_read_ops_per_token"]),display(r["process_disk_bytes_per_token"],1),
                    display(r["fetches"],0)])+" |")
        at={(r["agents"],r["mode"]):r for r in rows}
        lines.append("")
        for alternate in BACKENDS[scope][1:]:
            pairs=[(at[n,"convoy"],at[n,alternate]) for n in range(1,17)
                   if (n,"convoy") in at and (n,alternate) in at]
            if not pairs:continue
            wins=sum(a["tasks_per_hour"]>b["tasks_per_hour"] for a,b in pairs)
            slower=[a["agents"] for a,b in pairs if a["p95_ms"]>b["p95_ms"]]
            lines.append(f"* Convoy completed more tasks per hour than {alternate} at {wins} of "
                         f"{len(pairs)} concurrency levels. Its p95 was higher at {len(slower)} levels.")
        if (16,"convoy") in at and (16,"interleaved") in at:
            a,b=at[16,"convoy"],at[16,"interleaved"]
            lines+=["",f"At 16 agents Convoy issued {a['fetches']:,} logical fetches and interleaving issued "
                   f"{b['fetches']:,}. The relative change was {a['fetches']/b['fetches']-1:+.1%}. "
                   f"Throughput changed by {a['tasks_per_hour']/b['tasks_per_hour']-1:+.1%} and "
                   f"p95 by {a['p95_ms']/b['p95_ms']-1:+.1%}."]
        lines.append("")
    return "\n".join(lines)


def files(path,tuning=None,partial=False,also=None):
    receipt,rows = check_run(path)
    if also:
        second,extra=check_run(also)
        def setup(manifest):
            return {k:v for k,v in manifest.items() if k!="plan"}
        require(setup(receipt)==setup(second),"different benchmark setups")
        require(receipt["uncached"],"only join split cache-bypass trials")
        require({r["agents"] for r in rows}.isdisjoint({r["agents"] for r in extra}),
                "overlapping concurrency partitions")
        rows.extend(extra)
        expected={(s,m,n) for s in BACKENDS for m in ("convoy","interleaved") for n in range(1,17)}
        require({(r["scope"],r["mode"],r["agents"]) for r in rows}==expected,
                "missing offload measurements")
        require(all(r["tuning"]=="2-0-sync" and "--uncached" in r["cmd"] and
                    len(r["order"])==24 for r in rows),"offload experiment changed")
    if tuning:
        cal,training=check_run(tuning,calibration=True)
        for field in ("model","workload","cpu","system","os_version","mem_bytes","device",
                      "binaries","uncached","harness","wire","sampling","ollama","range_tuning",
                      "reserve_gib","min_free_percent","converter","chat"):
            require(receipt.get(field)==cal.get(field),f"calibration differs on {field}")
        scores=defaultdict(list)
        for r in training:
            scores[r["scope"],r["mode"],r["tuning"]].append(r["tasks_per_hour"])
        if receipt.get("range_tuning"):
            expected={(scope,mode,key) for scope,mode in {(r["scope"],r["mode"]) for r in rows}
                      for key in candidates(mode,True,chat=bool(receipt.get("chat")))}
            require(set(scores)==expected,"missing or extra calibration candidate")
            groups=defaultdict(set)
            for r in training:
                groups[r["scope"],r["mode"],r["tuning"]].add((r["agents"],r["repeat"]))
            require(len({frozenset(group) for group in groups.values()})==1,
                    "mismatched calibration groups")
        best={}
        for (s,m,key),values in scores.items():
            score=statistics.geometric_mean(values)
            if score>best.get((s,m),(0,""))[0]:
                best[s,m]=(score,key)
        for r in rows:
            require(best[r["scope"],r["mode"]][1]==r["tuning"],"wrong calibration winner")
    cells=aggregate(rows,require_all=not partial)
    report={"REPORT.md":markdown(cells,receipt)}
    for scope,values in cells.items():
        if not values:continue
        buf=io.StringIO()
        writer=csv.DictWriter(buf,fieldnames=list(values[0]),lineterminator="\n")
        writer.writeheader()
        writer.writerows(values)
        report[f"{scope}.csv"]=buf.getvalue()
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("run",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--tuning",type=Path)
    parser.add_argument("--also",type=Path,help="complementary concurrency partition for the uncached study")
    parser.add_argument("--partial",action="store_true",help="permit missing backends or concurrencies")
    parser.add_argument("--check",action="store_true",help="verify existing reports without writing")
    args=parser.parse_args()
    outputs=files(args.run,args.tuning,args.partial,args.also)
    if not args.check:args.out.mkdir(parents=True,exist_ok=True)
    for name,content in outputs.items():
        path=args.out/name
        if args.check or path.exists():
            require(path.read_text()==content,f"{path} differs, use a new output directory")
        else:
            with path.open("x") as f:f.write(content)
        print(path)
