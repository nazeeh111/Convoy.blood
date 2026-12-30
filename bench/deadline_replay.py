"""Run layer ordering with the original cyclic gap guarantee on recorded routes."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import sys

from blood_trace import (COSTS, ROOT, INPUTS, digest, need, pack, records, run, selections,
                         test_engine)
import checkpoint
from measure import guard

BASE = ROOT/"results/trace/controller.json"
IDENTITY = ("model", "profile", "agents", "first", "route_sha256", "ranks", "tokens")
PINNED = "3c186685c726b65f9f77379a5e2420413391b9e348a601736a759c41d41a1506"


def controls():
    need(digest(BASE) == PINNED, "fixed replay changed")
    doc = json.loads(BASE.read_text())
    records(doc)
    return [dict(zip(("interleaved", "cyclic", "sweep"), doc["runs"][i:i+3], strict=True))
            for i in range(0, len(doc["runs"]), 3)]


def verify_row(row, reference):
    fixed = reference["cyclic"]
    n = fixed["agents"]
    need(set(row) == set(fixed) and row["policy"] == "deadline" and
         all(row[k] == fixed[k] for k in IDENTITY), "changed cohort, ranks or setting")
    need(all(type(row[k]) is int and row[k] >= 0 for k, v in fixed.items() if type(v) is int),
         "invalid counter")
    need(len(bytes.fromhex(row["event_sha256"])) == 32, "bad event digest")
    need(0 < row["max_turn_gap"] <= n and row["forced"] <= row["turns"] <= row["dispatches"]
         and row["turns"] > 0, "invalid service deadline")
    need(row["dispatches"] == row["fetches"]+row["hits"] <= row["ranks"] and
         row["records"] == row["ranks"]+row["dispatches"]+row["ranges"] and
         0 < row["ranges"] <= row["fetches"] <= 4*row["ranges"] and
         row["assists"] <= row["hits"] and row["shared_misses"] <= row["fetches"],
         "invalid event accounting")
    cost = COSTS[row["profile"]]
    need(0 < row["slowest_units"] <= row["elapsed_units"] and
         row["slowest_units"] <= row["sum_completion_units"] <= n*row["slowest_units"] and
         row["max_first_wait"] <= row["slowest_units"] and
         row["elapsed_units"] >= row["ranks"]+cost.startup*row["ranges"]+cost.payload*row["fetches"],
         "inconsistent simulated times")
    if row["profile"] == "cheap":
        need(row["interrupts"] == 6*row["ranges"] and row["short_reads"] >= 3*row["ranges"],
             "missing retries")
    else:
        need(row["interrupts"] == row["short_reads"] == 0, "unexpected retries")
    if n == 1:
        need(row == dict(fixed, policy="deadline"), "single-lane ordering changed")


def summarize(doc):
    need(doc["schema"] == 1 and doc["baseline"] == PINNED and
         doc["inputs"] == {k: v[1] for k, v in INPUTS.items()}, "unexpected inputs")
    need(len(bytes.fromhex(doc["controller"])) == 32 and set(doc["sources"]) ==
         {"trace_host.cpp", "blood_trace.py", "sweep_replay.py", "replay.py", "deadline_replay.py",
          "extents.py", "checkpoint.py"} and all(len(bytes.fromhex(v)) == 32 for v in doc["sources"].values()),
         "missing build or source identity")
    groups = defaultdict(lambda: defaultdict(Counter))
    for row, reference in zip(doc["runs"], controls(), strict=True):
        verify_row(row, reference)
        key = row["model"], row["profile"], row["agents"]
        for name, r in {**reference, "deadline": row}.items():
            counts = groups[key][name]
            counts["groups"] += 1
            for k in ("fetches", "ranges", "turns", "forced", "elapsed_units", "ranks", "shared_misses"):
                counts[k] += r[k]
            for k in ("slowest_units", "max_first_wait", "max_turn_gap"):
                counts[k] = max(counts[k], r[k])
    return groups


def report(doc):
    groups = summarize(doc)
    wins = sum(v["deadline"]["fetches"] < v["cyclic"]["fetches"] for v in groups.values())
    losses = sum(v["deadline"]["fetches"] > v["cyclic"]["fetches"] for v in groups.values())
    count = sum(r["ranks"] for r in doc["runs"])
    events = sum(r["records"] for r in doc["runs"])
    lines = ["# How much sharing fits inside one pass over the lanes?", "",
             "The Blood scheduler kept the original service bound while favoring work near the current "
             "layer. Each parked lane received some service within as many owner turns as there were lanes. "
             "The comparison changes only the choice of owner. Both policies group up to four selected "
             "experts with eight slots, no intentional waiting and the same graph delays.", "",
             f"In {len(doc['runs'])} matched cohorts, all **{events:,}** ordered events matched an "
             f"independent replay, including **{count:,}** rank destinations. Pooled by route set, arrival "
             f"profile and lane count, ordering cut logical loads in **{wins}** settings, added loads in "
             f"**{losses}** and tied in **{len(groups)-wins-losses}**. The same trace can contribute to "
             "multiple settings. These are CPU replays with synthetic clocks. Neither the weights nor a "
             "storage device were timed.", "",
             "Rate compares the summed time for each setting. Slowest compares the longest individual "
             "request across its cohorts, timed from that lane's scheduled arrival. Positive percentages "
             "favor the new order. Tight turns had a fully booked prefix shorter than the lane count. "
             "The final load column gives a separate comparison with the older sweep, which permits 32 "
             "extra turns. A smaller load count need not mean a faster response.", "",
             "| Model | Profile | Lanes | Cohorts | Cyclic loads | Ordered loads | Ordered ranges | Rate | Slowest | Tight turns | Gap / limit | Relaxed sweep loads |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for (name, profile, n), rows in groups.items():
        c, d, s = (rows[k] for k in ("cyclic", "deadline", "sweep"))
        rate = 100*(c["elapsed_units"]/d["elapsed_units"]-1)
        tail = 100*(1-d["slowest_units"]/c["slowest_units"])
        lines.append(f"| {name} | {profile} | {n} | {d['groups']} | {c['fetches']:,} | "
                     f"{d['fetches']:,} | {d['ranges']:,} | {rate:+.1f}% | {tail:+.1f}% | "
                     f"{100*d['forced']/d['turns']:.1f}% | {d['max_turn_gap']} / {n} | {s['fetches']:,} |")
    return "\n".join([*lines, "", "[Order and guarantee](../../docs/service-model.md) · "
                      "[Every cohort](deadline.json) · [Controls](controller.json) · "
                      "[Cost and arrival model](../../docs/sweep.md)", ""])


def measure(o):
    out = o.out
    need(not out.is_symlink(), "choose a private directory")
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    path, table = out/"deadline.json", out/"DEADLINE.md"
    need(all(not f.exists() and not f.is_symlink() for f in (path, table)), "use --check for existing results")
    guard(out, o.reserve_gib, o.min_free_percent)
    for name, (_, expected) in INPUTS.items():
        need(digest(o.routes/name) == expected, "expected pinned trace inputs")
    cases = controls()
    data = {name: (experts, layers, pack(streams, experts, layers))
            for name, experts, layers, streams in selections(o.routes)}
    def verify(i, row):
        need(i < len(cases), "additional cohort")
        verify_row(row, cases[i])
    with test_engine(o) as engine:
        header = dict(schema=1, baseline=PINNED, controller=digest(engine[0]),
                      inputs={k: v[1] for k, v in INPUTS.items()},
                      sources={name: digest(ROOT/"bench"/name) for name in
                               ("trace_host.cpp", "blood_trace.py", "sweep_replay.py", "replay.py",
                                "deadline_replay.py", "extents.py", "checkpoint.py")})
        with checkpoint.resume(path, header, verify) as (rows, append):
            for i in range(len(rows), len(cases)):
                case = cases[i]["cyclic"]
                name, profile, n, first = (case[k] for k in IDENTITY[:4])
                experts, layers, paths = data[name]
                guard(out, o.reserve_gib, o.min_free_percent)
                result = run(engine, paths[first:first+n], layers, experts, COSTS[profile], deadline=True,
                             fault=int(profile == "cheap"), planar=profile == "cheap")
                row = dict(model=name, profile=profile, agents=n, first=first, policy="deadline", **result)
                verify(i, row)
                if not first:
                    print(i+1, name, n, profile, "loads", case["fetches"], "to", row["fetches"],
                          "max gap", row["max_turn_gap"], flush=True)
                append(row)
                rows.append(row)
    doc = dict(header, runs=rows)
    markdown = report(doc)
    with path.open("xb") as f:
        f.write(checkpoint.line(doc))
    with table.open("x") as f:
        f.write(markdown)
    need(report(json.loads(path.read_text())) == table.read_text() == markdown, "result changed")
    checkpoint.finish(path, header, rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", type=Path)
    mode.add_argument("--out", type=Path)
    p.add_argument("--binary", type=Path)
    p.add_argument("--routes", type=Path, default=ROOT/".local/traces")
    p.add_argument("--reserve-gib", type=int, default=2)
    p.add_argument("--min-free-percent", type=int, default=16 if sys.platform == "darwin" else 0)
    p.add_argument("--cxx", default=os.environ.get("CXX", "c++"))
    o = p.parse_args()
    if not __debug__ or o.reserve_gib < 1 or not 0 <= o.min_free_percent <= 100 or (sys.platform != "darwin" and o.min_free_percent):
        p.error("enable assertions and choose valid disk and memory reserves")
    if o.check:
        doc = json.loads((o.check/"deadline.json").read_text())
        need(report(doc) == (o.check/"DEADLINE.md").read_text(), "changed report")
        print("Verified", len(doc["runs"]), "matched cohorts")
    else:
        measure(o)


if __name__ == "__main__":
    main()
