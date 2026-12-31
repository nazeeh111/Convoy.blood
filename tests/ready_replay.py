"""Audit immediate transfers, rotating stalls and the original service limit."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"bench"))
import feedback_replay as study
import ready_replay as immediate


def language(row):
    arm = dict(study.ORDERED["adaptive"], ready=True)
    routes = study.language()[:row["lanes"]]
    stream, m = study.predict(routes, 3, row["profile"], arm)
    assert sha256(stream).hexdigest() == row["events"] and len(stream) == 6*row["records"]
    values = study.timeline(stream, routes, 3, row["profile"], arm)
    assert values.pop("filtered") == row["filtered"]+row["recovered"]
    assert all(row[k] == v for k, v in values.items())
    for field, key in (("ns","elapsed_ns"), ("gap","max_turn_gap"), ("recovered","adaptive_recovered_ns"),
                       ("turns","owner_turns"), ("near","layer_turns"), ("tight","tight_turns"),
                       ("filtered","adaptive_filtered_ns"), ("peak","adaptive_peak_span"),
                       ("final","adaptive_span"), ("increases","adaptive_increases"),
                       ("decreases","adaptive_decreases"), ("ready_groups","adaptive_ready_groups"),
                       ("ready_keys","adaptive_ready_keys")):
        assert row[field] == m[key], field


def corrupt(target, sample):
    inputs = study.fingerprints()
    assert sample["peak"] == 1 and max(sample["last_width"]) > sample["peak"]
    assert sample["ready_groups"] > 1 and sample["ready_keys"] > sample["ready_groups"]
    for field, value in (("near",0), ("ready_groups", sample["ready_groups"]-1),
                         ("ready_keys", sample["ready_keys"]-1), ("gap", sample["lanes"]+1),
                         ("peak", 4), ("last_width", [1, 5, 1, 1, 1]), ("routes", "0"*64)):
        try:
            immediate.validate(target, dict(sample, **{field:value}), inputs)
        except ValueError:
            continue
        raise AssertionError(field)
    # The same wide transfers would be impossible without immediate grouping.
    regular = deepcopy(sample)
    del regular["ready_groups"], regular["ready_keys"]
    regular["near"] = 0
    case = tuple(target[k] for k in ("model","lanes","profile","policy"))
    try:
        study.check_row(regular, case, inputs, ordered=True)
    except ValueError as exc:
        assert "exceeded stall width" in str(exc)
    else:
        raise AssertionError("wide transfer escaped the stall vote")


def check(path):
    doc = json.loads((path/"ready.json").read_text())
    live = json.loads((ROOT/"results/graphs/ready-feedback.json").read_text())
    assert live["binary"] == doc["controller"]
    assert immediate.report(doc) == (path/"READY.md").read_text()
    rows = immediate.controls()
    assert len(rows) == 612 and len(doc["trials"]) == 36
    events = sum(r["records"] for r in rows)
    ranks = sum(r["lanes"]*{"language":186, "olmoe":4096, "granite":2304}[r["model"]] for r in rows)
    public = wins = vs_previous = rotating = widened = 0
    for i, row in enumerate(doc["trials"]):
        block = rows[17*i:17*(i+1)]
        previous = block[-1]
        assert len(block) == 17 and previous["policy"] == "adaptive"
        assert all(q["routes"] == row["routes"] for q in block)
        assert row["gap"] <= row["lanes"] and row["turns"] == row["near"]
        assert sum(row["loads"]) + row["hits"] + row["shared_destinations"] == (
            row["lanes"]*{"language":186, "olmoe":4096, "granite":2304}[row["model"]])
        ranks += sum(row["loads"]) + row["hits"] + row["shared_destinations"]
        events += row["records"]
        last = max(row["completed_ns"])
        wins += (row["ns"] < min(q["ns"] for q in block[:-1]) and
                 last <= min(max(q["completed_ns"]) for q in block[:-1]))
        if row["lanes"] > 1:
            vs_previous += row["ns"] < previous["ns"] and last <= max(previous["completed_ns"])
        else:
            assert row["ready_groups"] == row["ready_keys"] == 0
        if row["profile"] == "rotating":
            rotating += 1
            assert row["peak"] == 1 and not sum(row["waits"])
            assert row["ready_groups"] == sum(row["groups"])
            assert row["ready_keys"] == sum(row["loads"])-sum(row["batches"])
            if row["lanes"] == 4 and row["model"] == "olmoe":
                corrupt(previous, row)
        else:
            widened += row["peak"] > 1 and row["final"] == 1
        if row["model"] == "language":
            language(row)
            public += 1
    assert public == 12 and rotating == 9
    print(f"{events:,} ordered events and {ranks:,} rank destinations across 648 runs.")
    print(f"{public} new language streams, {widened}/27 widened then narrowed, "
          f"{vs_previous}/24 joint wins over feedback and {wins}/36 over fixed.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    check(ROOT/"results/trace/ready")
