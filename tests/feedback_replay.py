"""Independent clock fixture and accounting checks for recorded, changing-price runs."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"bench"))
import feedback_replay as runner


def reject(call):
    try:
        call()
    except ValueError:
        return
    raise AssertionError("invalid replay accepted")


def clock():
    events = []
    schedule = [[(2,3)]*5]
    pauses = (207_000,264_000,321_000,378_000)
    for row in range(5):
        if row:
            t = pauses[row-1]
            events.append((0, t//65536, 0, t%256, (t//256)%256))
        events.append((1,2,row,2,row))
        for rank in (1,0):
            events.extend(((2,0,row,rank,2+rank),(3,1,row,2+rank,1)))
        events.append((4,0,row+1,0,0))

    def run(log):
        buf = b"".join(struct.pack("<BBHBB",*v) for v in log)
        return runner.timeline(buf, schedule, 5, "startup", dict(width=2, window=0, adaptive=True))
    cost = run(events)
    assert cost["batches"] == cost["groups"] == [1]*5 and cost["loads"] == [2]*5
    assert cost["read_ns"] == 3*1200 + 2*316_000 and cost["first_ns"] == 316_000
    assert cost["ns"] == cost["read_ns"] + 50_000 + sum(pauses)
    assert cost["completed_ns"] == [cost["ns"]]
    for j, bad in ((0,(1,2,0,1,0)), (0,(1,2,0,2,1)), (1,(2,0,0,0,3)),
                   (3,(2,0,0,1,3)), (5,(4,0,2,0,0)), (6,(0,0,0,1,0))):
        broken = events.copy()
        broken[j] = bad
        reject(lambda:run(broken))
    reject(lambda:run(events[:-1]))
    print("Reconstructed five transitions and rejected seven perturbed event streams.")


def forecast():
    """Use the historical fixed controls as independent, immutable predictions."""
    folder = ROOT/"results/trace"
    language = runner.language()
    from policy_model import predict
    data = json.loads((folder/"feedback.json").read_text())
    count = 0
    for row in data["trials"]:
        if row["model"] != "language" or row["policy"] == "adaptive":
            continue
        arm = runner.ARMS[row["policy"]]
        group = language[:row["lanes"]]
        raw, m = predict(group, 3, row["profile"], arm)
        assert runner.sha(raw) == row["events"] and m["elapsed_ns"] == row["ns"]
        assert m["max_turn_gap"] == row["gap"]
        trace = runner.timeline(raw, group, 3, row["profile"], arm)
        assert all(row[k] == v for k, v in trace.items())
        count += 1
    assert count == 72
    # Keep the current work identical and change future expert choices.
    # Before the first differing callback, every event must be identical.
    one = [language[0][:12]]
    other = [one[0][:6]+[tuple(reversed(row)) for row in one[0][6:]]]
    arm = runner.ORDERED["adaptive"]
    original = predict(one, 3, "startup", arm)[0]
    changed = predict(other, 3, "startup", arm)[0]
    events = list(struct.iter_unpack("<BBHBB", original))
    cut = 6*(events.index((4, 0, 6, 0, 0))+1)
    assert original[:cut] == changed[:cut] and original[cut:] != changed[cut:]
    for profile in ("one-stripe", "rotating"):
        log, m = predict(language, 3, profile, arm)
        trace = runner.timeline(log, language, 3, profile, arm)
        assert not sum(trace["waits"]) and trace["filtered"] == m["adaptive_filtered_ns"]+m["adaptive_recovered_ns"]
        assert (m["adaptive_peak_span"] > 1) == (profile == "one-stripe")
    print("Predicted all 72 historical fixed language streams, checked future independence and stripe votes.")


def recorded():
    folder = ROOT/"results/trace"
    doc = json.loads((folder/"feedback.json").read_text())
    assert runner.report(doc) == (folder/"FEEDBACK.md").read_text()
    oracle = json.loads((ROOT/"results/graphs/filtered-feedback.json").read_text())
    assert doc["controller"] == oracle["binary"]
    rows = doc["trials"]
    assert len(rows) == 243
    total = both = resolved = 0
    for j in range(0, len(rows), 9):
        group = rows[j:j+9]
        adaptive = group[-1]
        model, n = adaptive["model"], adaptive["lanes"]
        ranks = n*{"olmoe":4096, "granite":2304, "language":186}[model]
        assert adaptive["policy"] == "adaptive"
        assert {r["policy"] for r in group[:-1]} == {f"fixed-{w}-{g}" for w in range(1,5) for g in (0,100)}
        assert len({r["routes"] for r in group}) == 1
        for r in group:
            assert r["hits"] + r["shared_destinations"] + sum(r["loads"]) == ranks
            total += ranks
            setup, payload = (8,300) if r["profile"] == "payload" else (300,8)
            cold = sum(r["batches"][1::2])*setup + sum(r["loads"][1::2])*payload
            warm = 400*(sum(r["batches"][::2])+sum(r["loads"][::2]))
            assert cold*1000+warm == r["read_ns"]
            assert r["ns"] == sum((r["read_ns"], 5000*ranks, r["idle_ns"], r["wait_ns"]))
            assert 1 <= r["gap"] <= n
        both += (adaptive["ns"] < min(r["ns"] for r in group[:-1])
                 and max(adaptive["completed_ns"]) <= min(max(r["completed_ns"]) for r in group[:-1]))
        resolved += adaptive["peak"] > 1 and adaptive["final"] == 1
    assert (total,both,resolved) == (3_485_430,1,18)
    for key in ("gap","routes","ns","loads","completed_ns"):
        changed = deepcopy(doc)
        changed["trials"][-1][key] = {"routes":"", "loads":[0]*5, "completed_ns":[]}.get(key, 0)
        reject(lambda:runner.check(changed))
    print("243 replayed policies, 3,485,430 ordered destinations and all timing balances verified.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    clock()
    recorded()
    forecast()
