"""Render a disconnected comparison using only positions, times and counters."""
from __future__ import annotations

import json
from pathlib import Path

from pressure import require
from readstudy import order_for


def section(comparison, scope):
    config = comparison["settings"]
    chats = config.get("local_chats", [bool(i%2) for i in range(len(config["accepted"]))])
    reduced = scope == "http" and config["cache_method"] != "natural"
    summary = comparison["summary"]["results"][scope]
    entries = []
    index = 0
    for repeat in range(config["repeats"]):
        order = order_for(config, repeat)
        for wave, group in enumerate(order, 1):
            for pos, task in enumerate(group, 1):
                entries.append([repeat+1, wave, pos, task+1, int(chats[task]), index,
                                int(reduced and wave <= len(order)//2), config["accepted"][task]])
            if scope == "http":
                index += 1
        if scope == "engine":
            index += 1
    arms = {}
    for name, stats in summary["arms"].items():
        samples, counters = [], []
        for trial in comparison["trials"]:
            if trial["scope"] != scope or trial["policy"] != name:
                continue
            for phase in trial["phases"]:
                m = phase["metrics"]
                for s in phase["samples"]:
                    item = entries[len(samples)]
                    require(item[3] == s["task"]+1 and item[7] == s["tokens"] and
                            item[5] == len(counters), "different order in interactive report")
                    samples.append([s["first_ns"], s["elapsed_ns"]])
                counters.append([m["process_disk_read_bytes"], m["read_batches"], m["merged_fetches"],
                                 m["max_turn_gap"], m["turn_gap_limit"], m["adaptive_span"],
                                 m["adaptive_wait_calls"], m["adaptive_wait_ns"], m["fetches"]])
                if config.get("ready_groups"):
                    counters[-1].extend(m[k] for k in ("layer_turns", "tight_turns", "adaptive_ready_groups",
                                                       "adaptive_ready_keys"))
        require(len(entries) == len(samples) == stats["tasks"] and len(counters) == index, "missing plot records")
        arms[name] = dict(times=samples, counters=counters, rate=stats["tasks_per_hour"],
                          p95=stats["p95_ns"], p99=stats["p99_ns"], slowest=stats["slowest_ns"],
                          peak=stats["peak_rss_bytes"], device=stats["drive_reads_per_token"])
    return dict(arms=arms, best=summary["best_fixed"], entries=entries)


def render(receipts):
    """Only call after checking receipt equality and validating the timing grid."""
    data = {}
    for d in receipts:
        c = d["comparison"]
        n = c["settings"]["lanes"]
        data[n] = dict(http=section(c, "http"), engine=section(c, "engine"), slots=c["settings"]["slots"],
                       repeats=c["settings"]["repeats"], memory=d["cap"]["memory_max"],
                       swap=d["cap"]["swap_off"], bytes=c["settings"]["model_bytes"])
    page = Path(__file__).with_name("mixed_view.html").read_text()
    progress = any(d["comparison"]["settings"].get("progress_order") for d in receipts)
    page = page.replace("{{PROGRESS_LABEL}}", "order==='progress'?'Progress · ':" if progress else "")
    page = page.replace("{{PROGRESS_HELP}}", (
        " Adaptive and Progress favor the eligible request with the fewest revealed rows."
        if progress else ""))
    raw = json.dumps(data, separators=(",",":"), ensure_ascii=True, allow_nan=False)
    require(page.count("{{RECORDS}}") == 1, "missing report data container")
    return page.replace("{{RECORDS}}", raw.replace("<", "\\u003c").replace("&", "\\u0026"))
