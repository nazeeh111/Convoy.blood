"""Regenerate tables from audited mixed-load receipts. Works without weights."""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
from pathlib import Path

from mixed_view import render
from pressure import MIB, require
from readstudy import SCOPES, SCORE, check, paired_requests, statistics, tail_detail


def table(rows):
    buf = io.StringIO()
    out = csv.DictWriter(buf, fieldnames=list(rows[0]), lineterminator="\n")
    out.writeheader()
    out.writerows(rows)
    return buf.getvalue()


def display(n, digits=1):
    return "—" if n is None else f"{n:,.{digits}f}"


def label(name):
    if name == "adaptive":
        return "Adaptive"
    if name == "stall-only":
        return "Feedback only"
    rule, span, wait = name.split("-")
    return {"deadline":"Layer ", "progress":"Progress ", "fixed":""}[rule] + f"{span} / {wait}"


def phases(receipt):
    c = receipt["comparison"]
    n = c["settings"]["lanes"]
    for row in c["trials"]:
        if row["scope"] != "http":
            continue
        for i, item in enumerate(row["phases"], 1):
            m = item["metrics"]
            half = len(row["phases"])//2
            group = "A" if i%2 else "B"
            if "local_chats" in c["settings"]:
                group = str(1+(i-1)%(half//2))
            moving = row["policy"] in ("adaptive", "stall-only")
            extra = {}
            if c["settings"].get("ready_groups"):
                extra = {k:m[k] for k in ("layer_turns", "tight_turns", "adaptive_ready_groups", "adaptive_ready_keys")}
            yield dict(lanes=n, repeat=row["repeat"]+1, policy=row["policy"], wave=i,
                       request_group=group, reduced_cache_requested=(
                           i <= half and c["settings"]["cache_method"] != "natural"),
                       slowest_ms=item["elapsed_ns"]/1e6, process_read_bytes=m["process_disk_read_bytes"],
                       whole_device_reads=m["device_read_ops"], keys=m["fetches"], batches=m["read_batches"],
                       groups=m["adaptive_grouped_reads"] if moving else None,
                       width=m["adaptive_span"] or None, increases=m["adaptive_increases"],
                       decreases=m["adaptive_decreases"], waits=m["adaptive_wait_calls"] if moving else None,
                       waited_ms=m["adaptive_wait_ns"]/1e6 if moving else None,
                       stall_share=m["adaptive_stall_ns"]/m["adaptive_active_ns"] if m["adaptive_active_ns"] else None,
                       max_gap_so_far=m["max_turn_gap"], limit=m["turn_gap_limit"], **extra)


def format_arm(n, arm, stats):
    return dict(lanes=n, policy=arm, completed=stats["tasks"], accepted_tokens=stats["accepted_tokens"],
                tasks_per_hour=stats["tasks_per_hour"], p95_first_ms=stats["p95_first_ns"]/1e6,
                p95_ms=stats["p95_ns"]/1e6, p99_ms=stats["p99_ns"]/1e6,
                max_ms=stats["slowest_ns"]/1e6, peak_mib=stats["peak_rss_bytes"]/MIB,
                device_reads_per_token=stats["drive_reads_per_token"],
                process_bytes_per_token=stats["process_read_bytes_per_token"],
                logical_loads_per_token=stats["expert_loads_per_token"],
                batches_per_token=stats["read_batches_per_token"], max_gap=stats["max_gap"])


def ready_detail(trials, arms, scope):
    a, b = arms["adaptive"], arms["stall-only"]
    lines = ["", "### Compared with feedback alone", "",
             f"Throughput {100*(b['elapsed_ns']/a['elapsed_ns']-1):+.1f}%, "
             f"p95 improvement {100*(1-a['p95_ns']/b['p95_ns']):+.1f}%, "
             f"slowest improvement {100*(1-a['slowest_ns']/b['slowest_ns']):+.1f}%. "
             "The comparison changes layer preference, victim handling and immediate grouping together. "
             "It cannot isolate the contribution of one of these changes.", "",
             "Immediate groups contain more keys than the stall-based width at issue time. "
             "An extra key is one key above that width. Only observed, contiguous demand can qualify. "
             "Times sum all matching wave durations, or whole inboxes in the engine.", "",
             "| Part | Policy | Time ms | Loads | Batches | Layer turns | Immediate groups | Extra keys | Wait calls |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    blocks = sorted({t["repeat"] for t in trials})
    if len(blocks) > 1:
        omitted = []
        for block in blocks:
            target, base = [statistics([t for t in trials if t["policy"] == name and t["repeat"] != block])
                            for name in ("adaptive", "stall-only")]
            omitted.append([100*(base[k]/target[k]-1 if k == "elapsed_ns" else 1-target[k]/base[k])
                            for k in SCORE])
        ranges = [f"{min(samples):+.1f}% to {max(samples):+.1f}%" for samples in zip(*omitted, strict=True)]
        lines[5:5] = [f"Dropping each matched block in turn put throughput change at {ranges[0]}, "
                      f"p95 improvement at {ranges[1]}, p99 improvement at {ranges[2]} "
                      f"and slowest improvement at {ranges[3]}.", ""]
    parts = ["First half", "Second half"] if scope == "http" else ["Whole inbox"]
    for index, part in enumerate(parts):
        for name in ("stall-only", "adaptive"):
            segment = []
            for t in trials:
                if t["policy"] != name:
                    continue
                phases = t["phases"]
                size = len(phases)//len(parts)
                segment.extend(phases[index*size:(index+1)*size])
            elapsed = sum(q["elapsed_ns"] for q in segment)
            fields = ("fetches", "read_batches", "layer_turns", "adaptive_ready_groups",
                      "adaptive_ready_keys", "adaptive_wait_calls")
            values = " | ".join(f"{sum(q['metrics'][k] for q in segment):,}" for k in fields)
            lines.append(f"| {part} | {label(name)} | {elapsed/1e6:,.1f} | {values} |")
    return lines


def outputs(receipts):
    require(bool(receipts), "supply at least one complete result")
    rows = {s: [] for s in SCOPES}
    waves = []
    effects = []
    pairs = []
    sections = []
    replies = runs = 0
    same = first = None
    seen = set()
    for doc in sorted(receipts, key=lambda d:d["plan"]["lanes"]):
        check(doc)
        c = doc["comparison"]
        config, summary = c["settings"], c["summary"]
        n = config["lanes"]
        require(n not in seen, "one receipt per lane count")
        seen.add(n)
        common = {k:v for k,v in config.items() if k!="lanes"}
        common["cap"] = doc["cap"]
        if first is None:
            same, first = common, config
        require(common==same, "different workloads, model, runtime, cap or policy grid")
        waves.extend(phases(doc))
        for scope in ("http","engine"):
            r = summary["results"][scope]
            controls, delta = r["best_fixed"], r["advantage_pct"]
            paired = r["matched_to_rate_winner"]
            pairs.extend(paired_requests(c, scope))
            trials = [t for t in c["trials"] if t["scope"]==scope]
            title = "Streaming HTTP" if scope=="http" else "Direct engine"
            lines = [f"## {title} at {n} lanes","",
                     "| Width / grace in μs | Tasks/h | p95 ms | p99 ms | Slowest ms | Peak RSS MiB | Device reads/token | Expert loads/token | Batches/token |",
                     "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
            for arm, values in r["arms"].items():
                block = [t for t in trials if t["policy"]==arm]
                require(statistics(block)==values, "aggregate drift")
                a = format_arm(n,arm,values)
                rows[scope].append(a)
                runs += len(block)
                replies += a["completed"]
                name = label(arm)
                if arm == "adaptive":
                    name = "**Adaptive**"
                lines.append(f"| {name} | {display(a['tasks_per_hour'],0)} | {display(a['p95_ms'])} | "
                             f"{display(a['p99_ms'])} | {display(a['max_ms'])} | {display(a['peak_mib'])} | "
                             f"{display(a['device_reads_per_token'],2)} | {display(a['logical_loads_per_token'],2)} | "
                             f"{display(a['batches_per_token'],2)} |")
            if config.get("ready_groups"):
                lines.extend(ready_detail(trials, r["arms"], scope))
            lines.extend(["","### Compared with the best fixed value for each measure","",
                          "Positive numbers favor feedback. Each omission removes the same block for every arm, "
                          "then selects the best fixed setting again.","",
                          "| Measure | Winning fixed width / grace | Adaptive advantage | Range after dropping one block |",
                          "| --- | --- | ---: | ---: |"])
            for key, name in zip(SCORE, ("Throughput","p95","p99","Slowest"), strict=True):
                omissions = [x[key] for x in r["omit_each_block_pct"]]
                interval = f"{min(omissions):+.1f}% to {max(omissions):+.1f}%" if omissions else "—"
                lines.append(f"| {name} | {label(controls[key])} | {delta[key]:+.1f}% | {interval} |")
                effects.append(dict(scope=scope,lanes=n,metric=name,winning_fixed=controls[key],
                                    advantage_pct=delta[key],omit_min_pct=min(omissions,default=None),
                                    omit_max_pct=max(omissions,default=None)))
            lines.extend(["",f"Against the throughput winner, {paired['slower']} of {paired['pairs']} matched requests "
                          f"were slower. The p95 of individual latency ratios was {paired['p95_ratio']:.2f}× "
                          f"and the largest ratio was {paired['worst_ratio']:.2f}×. A small denominator can "
                          "make an individual ratio large. The slowest absolute completion appears in the table.",""])
            lines.extend([tail_detail(c, scope), ""])
            if scope=="http":
                lines.extend(["### Did the server react to the change?","",
                              "Process read bytes in the first half were at least twice those in the second half "
                              f"in {summary['observed_io_contrast']} of {summary['servers']} trials. The adaptive width "
                              f"moved in both directions in {summary['reversed_width']} of {config['repeats']} blocks. "
                              f"{summary['cold_groups_warm_no_wait']} of {config['repeats']} blocks passed the full transition check. "
                              "That requires grouped reads during early stalls, a later fast window, a final width of one "
                              "and no wait calls in the final wave.","",
                              "| Block | Wave | Process read MiB | Read batches | Groups | Final width | Wait calls | Wait ms | Slowest ms |",
                              "| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"])
                for w in waves:
                    if w["lanes"] != n or w["policy"] != "adaptive":
                        continue
                    v = w["process_read_bytes"]
                    lines.append(f"| {w['repeat']} | {w['wave']} {w['request_group']} | "
                                 f"{display(v/MIB if v is not None else None,2)} | {w['batches']} | {w['groups']} | "
                                 f"{w['width']} | {w['waits']} | {w['waited_ms']:.2f} | {w['slowest_ms']:.1f} |")
                lines.append("")
            sections.extend(lines)
    cap = same["cap"]
    memory = (f"Linux cgroup memory.max of {cap['memory_max']/MIB:,.1f} MiB with swap off."
              if cap["enforced"] else "No swap-free hard RAM limit was verified.")
    compute = "synchronous compute" if same["sync"] else "pipelined compute"
    traffic = "The workload includes both raw prompts and rendered chat."
    pattern = ("The HTTP test keeps the same process alive for A, B, A, B. When one group fills all 16 lanes, "
               "A and B contain the same ordered tasks.")
    if "local_chats" in first:
        count = len(first["local_chats"])
        chat = sum(first["local_chats"])
        traffic = f"The local workload has {chat} chat and {count-chat} raw tasks."
        pattern = ("Each block shuffles every task once. One server handles four identical passes, "
                   "including a shorter last wave when the lane count does not divide the task count.")
    if first.get("progress_order"):
        pattern += (" Adaptive and Progress controls favor the eligible request with the fewest revealed rows. "
                    "Layer controls favor the nearest layer. Unlabeled controls use cyclic order.")
    elif first.get("deadline_grid"):
        pattern += (" Fixed settings labeled Layer favor the nearest layer within the original lane deadline. "
                    "Other fixed settings use cyclic order. Feedback can switch between preferences.")
    if first.get("ready_groups"):
        preference = ("It keeps progress order." if first.get("progress_order") else
                      "It keeps the chosen sweep." if first["sweep_turns"] else
                      "It always favors nearby layers within the original turn limit.")
        pattern += (" Adaptive also allows immediate groups when two lanes already have work on one layer. "
                    f"{preference} It serves parked users of an eviction candidate before replacing it. "
                    "The stall-based width controls deliberate waiting. Feedback only is a separate adaptive "
                    "control. It is excluded from all fixed winners.")
    repeats = first["repeats"]
    matched = "one matched block" if repeats == 1 else f"the same {repeats} matched blocks"
    lines = ["# Mixed expert reads in one running server","",
             f"**Fixed scheduling remains the default.** {runs:,} timed trials completed {replies:,} replies. "
             f"{memory} This comparison alone cannot establish a gain on an out-of-core pretrained model.","",
             f"Checkpoint SHA-256 `{first['model']}` ({first['model_bytes']:,} bytes). "
             f"Each trial used {first['slots']} slots, {first['layout']} layout, {compute}, "
             f"batch {first['batch']}, context {first['ctx']}, up to {first['tokens']} generated tokens "
             f"and {matched}. Cache method `{first['cache_method']}`. "
             f"{traffic} Each timing row has to match the separately "
             "audited output text, token counts, prompt lengths, end reasons and total selected rank count.","",
             f"{pattern} The first half requests reduced "
             "caching when supported. The second half uses ordinary caching. Each wave ends at the last "
             "completed client response. The direct engine processes the same ordered task list as one inbox "
             "under ordinary caching. Its request clock starts at admission. The two scopes have different clocks.","",
             "Device operations include all concurrent traffic on the measured drive. A process read byte is "
             "an OS accounting unit. An expert load is a logical weight transfer. None measures the others. "
             "No result here attributes the drive's physical reads to one process. A dash indicates missing data.","",
             "[Interactive matched requests](index.html) · [Server CSV](server.csv) · [Engine CSV](engine.csv) · "
             "[Fixed winners](effects.csv) · "
             "[All HTTP waves](waves.csv) · [Matched requests](pairs.csv)","",
             "Task, block, wave and position numbers start at one. A wave in the engine table marks "
             "the original submission group in its one inbox. The source column identifies the HTTP input. "
             "Positive extra_ns means the adaptive request took longer than the same task with the "
             "fastest fixed configuration. Timing alone cannot identify the cause.","",*sections]
    return {"index.html":render(receipts),"REPORT.md":"\n".join(lines),"server.csv":table(rows["http"]),"engine.csv":table(rows["engine"]),
            "waves.csv":table(waves),"effects.csv":table(effects),"pairs.csv":table(pairs)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("receipts", type=Path, nargs="*")
    p.add_argument("--out", type=Path)
    p.add_argument("--explain", action="store_true",
                   help="find a smallest set of measured tasks proving a fixed-policy delay. Defaults to public runs.")
    p.add_argument("--check", action="store_true")
    opts = p.parse_args()
    if opts.check and not opts.out:
        p.error("--check needs an existing --out folder")
    if opts.explain:
        import task_tradeoffs
        public = Path(__file__).resolve().parents[1]/"results/adaptive/ready"
        paths = opts.receipts or [public/f"mixed-{n}.json" for n in (8,16)]
        result = task_tradeoffs.outputs([json.loads(path.read_text()) for path in paths], terminal=not opts.out)
        if not opts.out:
            print(result)
            return
    else:
        if not opts.receipts or not opts.out:
            p.error("provide receipts and --out, or use --explain to inspect the public runs")
        result = outputs([json.loads(path.read_text()) for path in opts.receipts])
    if not opts.check:
        os.umask(0o077)
        opts.out.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name, contents in result.items():
        path = opts.out/name
        if not opts.check:
            with path.open("x") as f:
                f.write(contents)
        require(path.read_bytes()==contents.encode(), f"changed report {name}")
    print("Verified", len(result), "mixed-load report files")


if __name__=="__main__":
    try:
        main()
    except FileExistsError:
        raise SystemExit("Report output exists. Choose a fresh directory or use --check.") from None
    except (OSError, ValueError, TypeError, IndexError, KeyError, RecursionError, ArithmeticError):
        raise SystemExit("Cannot verify the inputs or output. Use complete matched receipts and a new "
                         "directory, or --check with an existing report.") from None
