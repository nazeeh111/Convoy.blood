"""Exact compulsory-admission optima at the original CPU replay boundaries."""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import io
import json
from pathlib import Path
import sys

import checkpoint
from cache_bound import optimum
from fixtures import digest
from measure import guard
from pressure import require
from replay import INPUTS, floor, lru, selections
from sweep_replay import pack

ROOT = Path(__file__).resolve().parents[1]
TRACE = ROOT/"results/trace"
RAW = "mandatory.csv"
TABLE = "MANDATORY.md"
KEY = ("model", "agents", "first", "skew", "slots")


def grid():
    with (TRACE/"waves.csv").open() as f:
        rows = [dict(model=row["model"], **{k:int(v) for k,v in row.items() if k!="model"})
                for row in csv.DictReader(f) if int(row["slots"])]
    require(len(rows) == 918 and len({tuple(r[k] for k in KEY) for r in rows}) == len(rows), "bad reference grid")
    return rows


def csv_text(rows):
    out = io.StringIO()
    columns = [*KEY, "tokens", "demand", "union", "fanout", "offline", "gap_floor", "mandatory", "resident_slots"]
    writer = csv.DictWriter(out, columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def load(folder):
    with (folder/RAW).open() as f:
        return [dict(model=row["model"], **{k:int(v) for k,v in row.items() if k!="model"})
                for row in csv.DictReader(f)]


def verify(row, ref):
    require({k:row[k] for k in ref if k!="interleaved"} == {k:v for k,v in ref.items() if k!="interleaved"},
            "earlier trace comparison changed")
    n = row["mandatory"]
    require(0 < max(row["gap_floor"], row["offline"]) <= n <= min(row["fanout"], ref["interleaved"], row["union"]),
            "impossible compulsory load count")
    require(n <= row["demand"] and 1 <= row["resident_slots"] <= row["union"], "invalid load bounds")


def report(rows):
    previous = {}
    totals = defaultdict(list)
    for row, ref in zip(rows, grid(), strict=True):
        verify(row, ref)
        group = tuple(row[k] for k in KEY[:-1])
        prev = previous.get(group)
        if prev:
            require(row["slots"] > prev["slots"] and row["mandatory"] <= prev["mandatory"] and
                    row["resident_slots"] == prev["resident_slots"], "inconsistent capacity curve")
        previous[group] = row
        totals[row["model"], row["agents"], row["skew"], row["slots"]].append(row)
    tight = sum(r["gap_floor"] == r["mandatory"] for r in rows)
    under = sum(r["offline"] < r["mandatory"] for r in rows)
    largest = max(rows, key=lambda r:r["mandatory"]-r["offline"])
    agent = "agent" if largest["agents"] == 1 else "agents"
    names = {"olmoe":"OLMoE", "granite":"Granite"}
    lines = ["# Exact expert loads at fixed wave boundaries","",
             f"Replayed {len(rows):,} positive-capacity cases from the [original grid](waves.csv). "
             f"The earlier calculation allowed bypass and underestimated the minimum in {under} cases. "
             f"The independent gap bound and the explicit slot schedule agreed in {tight} cases. "
             "The [exchange argument](../../docs/wave-optimum.md) also covers cases where those two numbers differ.","",
             f"The largest bypass discrepancy was {largest['mandatory']-largest['offline']:,} loads on "
             f"{names[largest['model']]} with {largest['agents']} {agent}, starting at request index {largest['first']} "
             f"with {largest['slots']} slots. Indexing starts at zero.","",
             "Counts below pool disjoint cohorts at the indicated concurrency. Start skew is measured in graph rows. "
             "LRU is the original per-wave deduplicated traversal. The savings percentage uses that LRU column as "
             "denominator. An offline optimum has future knowledge and ignores elapsed time. A different order "
             "of waves can change both the demand and the optimum.","",
             "| Model | Agents | Start | Slots | LRU | Bypass | Compulsory | Most LRU loads removable |",
             "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |"]
    for (model, n, skew, slots), cells in totals.items():
        if n not in (1, 4, 16 if model=="olmoe" else 12):
            continue
        if n == 1 and skew:
            continue
        a,b,c = (sum(r[k] for r in cells) for k in ("fanout","offline","mandatory"))
        lines.append(f"| {names[model]} | {n} | {'staggered' if skew else 'aligned'} | {slots} | {a:,} | {b:,} | "
                     f"{c:,} | {100*(a-c)/a:.2f}% |")
    return "\n".join([*lines, "", "[All cohorts](mandatory.csv) · [Source revisions](sources.json)", ""])


def cohorts(folder):
    for name, (_, expected) in INPUTS.items():
        p = folder/name
        require(p.is_file() and digest(p) == expected, "supply the pinned local traces from the CPU replay")
    for name, experts, layers, streams in selections(folder):
        seqs = pack(streams, experts, layers)
        yield name, layers, [tuple(tuple((i%layers)*experts+k for k in row) for i,row in enumerate(seq))
                             for seq in seqs]


def compute(folder, rows, append, reserve, percent):
    plan = grid()
    for name, layers, seqs in cohorts(folder):
        last = None
        for i, ref in enumerate(plan):
            if i < len(rows) or ref["model"] != name:
                continue
            n, first, skew, slots = (ref[k] for k in KEY[1:])
            if last != (n,first,skew):
                require(i == len(rows), "wrong source order")
                offsets = [j*5%layers if skew else 0 for j in range(n)]
                group = seqs[first:first+n]
                waves = [[key for lane, d in zip(group, offsets, strict=True)
                          if 0 <= t-d < len(lane) for key in lane[t-d]]
                         for t in range(len(group[0])+max(offsets))]
                unique = [tuple(sorted(set(w))) for w in waves]
                require(sum(map(len,waves)) == ref["demand"] and sum(map(len,unique)) == ref["union"],
                        "changed top-k or wave alignment")
                if last is None or n != last[0]:
                    guard(folder, reserve, percent)
                    print(name, n, "agents,", len(rows), "checked", flush=True)
                last = n,first,skew
            require(lru(waves, slots, True) == ref["fanout"] and floor(waves, slots) == ref["offline"],
                    "earlier LRU or bypass count changed")
            result = optimum(unique, slots)
            row = {k:v for k,v in ref.items() if k!="interleaved"}
            row.update(gap_floor=result["gap_floor"], mandatory=result["min_loads"],
                       resident_slots=result["min_slots_no_reload"])
            verify(row, ref)
            append(row)
            rows.append(row)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", type=Path)
    mode.add_argument("--out", type=Path)
    p.add_argument("--routes", type=Path, default=ROOT/".local/traces")
    p.add_argument("--reserve-gib", type=int, default=2)
    p.add_argument("--min-free-percent", type=int, default=16 if sys.platform=="darwin" else 0)
    o = p.parse_args()
    if not __debug__ or o.reserve_gib < 1 or not 0 <= o.min_free_percent <= 100 or (o.min_free_percent and sys.platform!="darwin"):
        p.error("keep assertions enabled and choose valid reserves")
    if o.check:
        rows = load(o.check)
        require(csv_text(rows) == (o.check/RAW).read_text() and report(rows) == (o.check/TABLE).read_text(),
                "different oracle report")
        print(len(rows), "aggregate cells checked against the original CPU replay")
        return
    require(not o.out.is_symlink(), "choose an unlinked directory")
    o.out.mkdir(parents=True, exist_ok=True)
    guard(o.out, o.reserve_gib, o.min_free_percent)
    header = dict(inputs={k:v[1] for k,v in INPUTS.items()}, grid=digest(TRACE/"waves.csv"),
                  sources={k:digest(Path(__file__).with_name(k+".py")) for k in
                           ("wave_oracle", "cache_bound", "replay", "sweep_replay", "checkpoint")})
    plan = grid()
    path = o.out/RAW
    require(not (o.out/TABLE).exists() and not (o.out/TABLE).is_symlink(), "existing results")
    with checkpoint.resume(path, header, lambda i,r:verify(r,plan[i])) as (rows, append):
        compute(o.routes, rows, append, o.reserve_gib, o.min_free_percent)
    text = report(rows)
    with path.open("x") as f:
        f.write(csv_text(rows))
    with (o.out/TABLE).open("x") as f:
        f.write(text)
    require(load(o.out) == rows and (o.out/TABLE).read_text() == text, "result readback failed")
    checkpoint.finish(path, header, rows)
    print(len(rows), "exact slot schedules reconstructed")


if __name__ == "__main__":
    main()
