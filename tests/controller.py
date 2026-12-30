"""Reconstruct the auditable subset and independently check the shipped streams."""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"bench"))
import blood_trace as trace


def reject(check):
    try:
        check()
    except ValueError:
        return
    raise AssertionError("invalid event stream accepted")


def check():
    folder = ROOT/"results/trace"
    # The external streams need the pinned archives for full reconstruction.
    # Check all published per-cohort digests even on a checkout without them.
    raw = (folder/"controller.json").read_bytes()
    assert sha256(raw).hexdigest() == "3c186685c726b65f9f77379a5e2420413391b9e348a601736a759c41d41a1506"
    doc = json.loads(raw)
    trace.verify(folder)
    receipt=json.loads((folder/"fixed-regression.json").read_text())
    live=json.loads((ROOT/"results/graphs/live-feedback.json").read_text())
    assert receipt["controller"]==live["binary"]!=doc["controller"]
    assert receipt["original"]==sha256(raw).hexdigest() and receipt["common"]==trace.common_digest(doc)
    assert (receipt["groups"], receipt["ranks"], receipt["records"]) == (486, 8855808, 22197855)
    assert len(bytes.fromhex(receipt["replayed"]))==32
    filtered=json.loads((folder/"filtered-regression.json").read_text())
    updated=json.loads((ROOT/"results/graphs/filtered-feedback.json").read_text())
    assert filtered["controller"]==updated["binary"] not in (live["binary"],doc["controller"])
    assert len(bytes.fromhex(filtered["replayed"]))==32
    assert filtered==dict(receipt,controller=updated["binary"],replayed=filtered["replayed"])
    assert trace.common_digest(dict(doc,controller="different"))==receipt["common"]
    assert trace.common_digest(dict(doc,runs=doc["runs"][::-1]))!=receipt["common"]
    groups = defaultdict(list)
    expected = 0
    for row in doc["runs"]:
        model = row["model"]
        lanes = row["agents"]
        groups[model, row["profile"], lanes, row["first"]].append(row)
        layers, steps = {"olmoe": (16, 32), "granite": (24, 12)}[model]
        expected += layers*steps*8*lanes
        assert row["records"] == row["ranks"] + row["ranges"] + row["dispatches"]
        assert row["max_turn_gap"] <= lanes + 32*(row["policy"] == "sweep")
        assert 0 < row["turns"] <= row["dispatches"] <= row["ranks"]
        if row["profile"] == "cheap":
            assert row["interrupts"] == 6*row["ranges"]
            assert row["short_reads"] >= 3*row["ranges"]
        else:
            assert row["interrupts"] == row["short_reads"] == 0
    assert expected == 8855808 and len(groups) == 162
    assert sum(row["records"] for row in doc["runs"]) == 22197855
    for rows in groups.values():
        assert len(rows) == 3 and {r["policy"] for r in rows} == {"interleaved", "cyclic", "sweep"}
        assert len({r["route_sha256"] for r in rows}) == 1
    # A different destination order must fail even if every total matches.
    events = trace.Events()
    events.read(1, 4, 2)
    events.append((0, 1, 1, 1, 5))
    events.append((2, 3, 0, 1, 5))
    events.dispatched(1, 5, 2, True)
    raw = bytes(events.data)
    assert len(raw) == 24 and struct.unpack("<BBHBB", raw[6:12]) == (2, 0, 1, 1, 5)
    trace.compare_events(raw, raw)
    for changed in (raw[:-1], raw[:6]+raw[12:18]+raw[6:12]+raw[18:], raw+b"more"):
        reject(lambda: trace.compare_events(raw, changed))
    for seq in ((0, 0), (-1, 1), (256, 1)):
        reject(lambda: trace.payload([[seq]], 1, 256, trace.COSTS["burst"], 0))
    print("Checked all 162 paired route groups, gap limits, transfer retries and event ordering.")


if __name__ == "__main__":
    check()
