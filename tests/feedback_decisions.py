"""Reproduce released language decisions and every comparable fixed result."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"bench"))
import feedback_replay as study
from policy_model import predict


def key(row):
    return tuple(row[k] for k in ("model", "lanes", "profile", "policy"))


def check(root):
    folder = root/"trace/ordered"
    doc = json.loads((folder/"feedback.json").read_text())
    original = json.loads((root/"trace/feedback.json").read_text())
    fixed = {key(r):r for r in original["trials"] if r["policy"] != "adaptive"}
    live = json.loads((root/"graphs/deadline-feedback.json").read_text())
    assert live["binary"] == doc["controller"] and doc["schema"] == 2
    assert len(doc["trials"]) == 612 and study.report(doc) == (folder/"FEEDBACK.md").read_text()
    ranks = events = old = language = steady = rotating = wins = 0
    for feedback, fast, tail, rate, gain in study.cells(doc["trials"], study.ORDERED):
        if feedback["profile"] == "rotating":
            assert feedback["peak"] == 1 and not sum(feedback["waits"])
            rotating += 1
        else:
            steady += feedback["peak"] > 1 and feedback["final"] == 1
        wins += rate > 0 and gain >= 0
    assert rotating == 9
    public = study.language()
    profiles = {}
    for row in doc["trials"]:
        model, n, price, policy = key(row)
        ranks += {"language":186, "olmoe":4096, "granite":2304}[model]*n
        events += row["records"]
        if key(row) in fixed:
            assert all(row[k] == v for k,v in fixed[key(row)].items())
            old += 1
        if policy != "adaptive" and price != "payload":
            # No fixed control can observe which stripe was delayed.
            assert profiles.setdefault((model, n, policy), row["events"]) == row["events"]
        if model == "language":
            paths = public[:n]
            log, m = predict(paths, 3, price, study.ORDERED[policy])
            assert sha256(log).hexdigest() == row["events"] and len(log) == 6*row["records"]
            for field, k in (("ns","elapsed_ns"), ("gap","max_turn_gap"), ("recovered","adaptive_recovered_ns"),
                             ("turns","owner_turns"), ("near","layer_turns"), ("tight","tight_turns"),
                             ("filtered","adaptive_filtered_ns"), ("peak","adaptive_peak_span"),
                             ("increases","adaptive_increases"), ("decreases","adaptive_decreases")):
                assert row[field] == m[k]
            t = study.timeline(log, paths, 3, price, study.ORDERED[policy])
            assert t.pop("filtered") == row["filtered"]+row["recovered"]
            assert all(row[k] == v for k, v in t.items())
            language += 1
    assert old == len(fixed) == 216 and language == 204
    for field, value in (("near",1), ("recovered",1), ("filtered",0), ("records",1), ("gap",17)):
        bad = deepcopy(doc)
        bad["trials"][-1][field] = value
        try:
            study.check(bad)
        except ValueError:
            continue
        raise AssertionError(field)
    print(f"{events:,} ordered events, {ranks:,} original ranks. {old} fixed controls match the prior grid.")
    print(f"{language} public streams reconstructed. {steady}/27 widened and narrowed, {wins}/36 joint wins.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    check(ROOT/"results")
