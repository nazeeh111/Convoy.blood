"""Check immediate grouping against every earlier control on identical decoder routes."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

import checkpoint
import feedback_replay as base
from fixtures import digest
from measure import guard
from pressure import require

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT/"results/trace/ordered/feedback.json"
PIN = "46726efb7df6910fbadfdbf5edf0210dcfde80d23ed3e7a060bb343f7b64cb9d"
DRIVERS = (*base.DEPENDENCIES, "ready_replay.py", "feedback_replay.py", "trace_host.cpp")


def controls():
    require(digest(REFERENCE) == PIN, "changed control data")
    ref = json.loads(REFERENCE.read_text())
    base.check(ref)
    return ref["trials"]


def cases(rows):
    size = len(base.ORDERED)
    for j in range(0, len(rows), size):
        block = rows[j:j+size]
        for r in block:
            yield r, False
        yield block[-1], True


def validate(target, row, inputs):
    case = tuple(target[k] for k in ("model", "lanes", "profile", "policy"))
    base.check_row(row, case, inputs, ordered=True, ready=True)
    require(target["routes"] == row["routes"], "different original ranks")
    if row["lanes"] == 1:
        require(not row["ready_groups"] and not row["ready_keys"], "one lane cannot form a ready group")


def differences(row, rate, tail):
    return (100*(rate["ns"]/row["ns"]-1),
            100*(1-max(row["completed_ns"])/max(tail["completed_ns"])))


def report(doc):
    require(doc["schema"] == 1 and doc["reference"] == PIN and len(bytes.fromhex(doc["controller"])) == 32
            and set(doc["sources"]) == set(DRIVERS)
            and all(len(bytes.fromhex(v)) == 32 for v in doc["sources"].values()), "changed experiment identity")
    original = controls()
    inputs = base.fingerprints()
    count = len(doc["trials"])
    require(count == len(original)//len(base.ORDERED) and doc["rechecked"] == len(original), "incomplete controls")
    records = sum(r["records"] for r in original)
    ranks = sum(r["hits"]+r["shared_destinations"]+sum(r["loads"]) for r in original)
    wins = relative = paired = 0
    table = []
    for row, (previous, fastest, tail, _, _) in zip(doc["trials"], base.cells(original, base.ORDERED), strict=True):
        validate(previous, row, inputs)
        records += row["records"]
        ranks += row["hits"]+row["shared_destinations"]+sum(row["loads"])
        rate, slowest = differences(row, fastest, tail)
        prior_rate, prior_tail = differences(row, previous, previous)
        wins += rate > 0 and slowest >= 0
        if row["lanes"] > 1:
            relative += prior_rate > 0 and prior_tail >= 0
            paired += 1
        table.append(f"| {row['model']} | {row['lanes']} | {row['profile']} | {row['ready_groups']:,} | "
                     f"{sum(row['batches']):,} | {sum(row['waits'])} | {row['gap']} | {prior_rate:+.2f}% | "
                     f"{prior_tail:+.2f}% | {rate:+.2f}% | {slowest:+.2f}% |")
    lines = ["# Immediate groups on recorded routes", "",
             "**Synthetic time, real routing choices.** The production executable first reproduced every "
             f"field of the {len(original)} [earlier runs](../ordered/feedback.json) in matched blocks. "
             f"Each block also ran one new policy. Independent Python predictions matched {records:,} "
             f"ordered events for {ranks:,} rank destinations across all {len(original)+count} runs.", "",
             f"At multiple lanes, immediate grouping improved simulated rate without a longer slowest "
             f"completion against ordinary feedback in **{relative} of {paired}** cases. Across all lane "
             f"counts it beat the best fixed rate while matching or improving the best fixed maximum "
             f"in **{wins} of {count}**. The fixed winners are selected separately for the two measures. "
             "The new policy also uses layer preference throughout and drains parked hits before eviction. "
             "These results cannot isolate the effect of one change.", "",
             "Positive percentages favor the new policy. Immediate counts transfers wider than the current "
             "stall-based width. Batches include all expert reads. Waits count deliberate calls and gap counts "
             "owner turns. One-lane controls cannot create an immediate group. The four prices vary how much "
             "time a transfer takes and which matrix pays it. They do not model a particular storage device.", "",
             "| Model | Lanes | Price | Immediate | Batches | Waits | Gap | Rate vs feedback | Slowest vs feedback | Rate vs fixed | Slowest vs fixed |",
             "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
             *table, "", "[Additional runs](ready.json) · [Controls](../ordered/FEEDBACK.md) · "
             "[Clocks](../../../docs/controller-replay.md) · [Live results](../../adaptive/ready/REPORT.md)", ""]
    return "\n".join(lines)


def measure(o):
    out = o.out
    require(not out.is_symlink(), "choose a fresh directory")
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination, table = out/"ready.json", out/"READY.md"
    require(all(not p.is_symlink() and not p.exists() for p in (destination, table)), "use --check for a completed result")
    guard(out, o.reserve_gib, o.min_free_percent)
    refs = controls()
    plan = list(cases(refs))
    inputs = base.fingerprints()
    sets = base.sources(o.routes)
    def check(i, row):
        require(i < len(plan), "extra trial")
        target, ready = plan[i]
        if ready:
            validate(target, row, inputs)
        else:
            require(row == target, f"control {i+1} differs")
    with base.test_engine(o) as runtime:
        header = dict(schema=1, controller=digest(runtime[0]), reference=PIN,
                      sources={name:digest(ROOT/"bench"/name) for name in DRIVERS})
        with checkpoint.resume(destination, header, check) as (rows, append):
            for j in range(len(rows), len(plan)):
                target, ready = plan[j]
                model, n, profile, policy = (target[k] for k in ("model", "lanes", "profile", "policy"))
                guard(out, o.reserve_gib, o.min_free_percent)
                row = base.replay(runtime, sets[model][:n], model, profile, policy, ready=ready)
                check(j, row)
                append(row)
                rows.append(row)
                if ready:
                    print(j+1, "of", len(plan), model, n, profile, row["ready_groups"], "immediate", flush=True)
    # Store the shared controls once. Every control must have been checked,
    # including those recovered from a previous verified prefix.
    doc = dict(header, rechecked=len(refs), trials=[r for r in rows if "ready_groups" in r])
    text = report(doc)
    with destination.open("xb") as f:
        f.write(checkpoint.line(doc))
    with table.open("x") as f:
        f.write(text)
    require(report(json.loads(destination.read_text())) == table.read_text() == text, "result changed on readback")
    checkpoint.finish(destination, header, rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--check", type=Path)
    p.add_argument("--binary", type=Path)
    p.add_argument("--routes", type=Path, default=ROOT/".local/traces")
    p.add_argument("--reserve-gib", type=int, default=2)
    p.add_argument("--min-free-percent", type=int, default=16 if sys.platform == "darwin" else 0)
    p.add_argument("--cxx", default=os.environ.get("CXX", "c++"))
    o = p.parse_args()
    if not __debug__ or o.reserve_gib < 1 or not 0 <= o.min_free_percent <= 100 or (o.min_free_percent and sys.platform != "darwin"):
        p.error("enable assertions and choose valid reserves")
    if o.check:
        data = json.loads((o.check/"ready.json").read_text())
        require(report(data) == (o.check/"READY.md").read_text(), "different report")
        print("Checked", data["rechecked"], "controls and", len(data["trials"]), "immediate runs")
    else:
        measure(o)


if __name__ == "__main__":
    main()
