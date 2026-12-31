"""Compare predicted scheduling on uneven decode tails to the actual Blood executable."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import random
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"bench"))
from blood_trace import compare_events, FIELDS, test_engine
from policy_model import simulate

COSTS = {"warm": (0, 0), "startup": (300, 8), "payload": (8, 300),
         "one-stripe": (300, 8), "rotating": (300, 8)}


def packet(group, layers, experts, profile):
    """BRT7 through BRT9 encode a separate number of steps for each lane."""
    top = len(next(seq[0] for seq in group if seq))
    steps = max(map(len, group))//layers
    magic = {"one-stripe": b"BRT8", "rotating": b"BRT9"}.get(profile, b"BRT7")
    blob = bytearray(struct.pack("<4s10H", magic, len(group), layers, experts, top, steps,
                                 *COSTS[profile], 300, 1, 0))
    for seq in group:
        assert len(seq)%layers == 0
        blob.extend(struct.pack("<H", len(seq)//layers))
        for keys in seq:
            assert len(set(keys)) == len(keys) == top
            blob.extend(keys)
    return blob


def compare(runtime, group, layers, experts, slots, profile, arm, sweep=0):
    exe, env = runtime
    data = packet(group, layers, experts, profile)
    pred, metrics, cost = simulate(group, layers, profile, arm, slots, record=True, sweep=sweep)
    args = [exe, "engine", "--model", "trace", "--lanes", len(group), "--slots", slots, "--ctx", 256,
            "--timeout-ms", 3600000, "--cache-layout", "planes", "--sync", "--sweep-turns", sweep,
            "--window-us", arm["window"], "--read-span", arm["width"]]
    if arm["adaptive"]:
        args.append("--adaptive-reads")
    if arm.get("ready"):
        args.append("--ready-groups")
    if arm.get("deadline"):
        args.append("--deadline-order")
    p = subprocess.run(list(map(str,args)), input=data, env=env, cwd=exe.parent, capture_output=True, timeout=180)
    lines = p.stderr.decode().splitlines()
    assert p.returncode == 0 and lines[-1].startswith("BRT1 "), (args, lines[-3:])
    try:
        compare_events(pred, p.stdout)
    except ValueError as exc:
        raise AssertionError((profile, arm, list(map(len, group)), layers, experts, slots, sweep)) from exc
    actual = json.loads(lines[-2])
    observed = dict(zip(FIELDS, map(int, lines[-1].split()[1:]), strict=True))
    for k, v in metrics.items():
        assert actual[k] == v, (k, actual[k], v, args)
    assert sum(cost["completion"]) == observed["sum_completion_units"]
    assert max(cost["completion"]) == observed["slowest_units"]
    assert actual["accepted_tokens"] == sum(map(len, group))//layers
    assert actual["completed"] == len(group) and actual["turn_gap_limit"] == len(group)+sweep
    return len(pred)//6, actual["rank_outputs"]


def run(o):
    rng = random.Random(2004943)
    events = ranks = trials = 0
    with test_engine(o) as runtime:
        for n in range(1, 17):
            for j, profile in enumerate(COSTS):
                layers = rng.randrange(1, 8)
                experts = rng.choice([4, 16, 64, 256])
                slots = min(rng.choice([1, 2, 4, 8, 24]), experts*layers)
                top = min(rng.choice([1, 2, 4, 8, 16]), experts)
                steps = [rng.randrange(0, 8) for _ in range(n)]
                steps[(n+j)%n] = 8
                if n > 1:
                    steps[(n+j+1)%n] = 0
                group = [[rng.sample(range(experts), top) for _ in range(layers*length)] for length in steps]
                width = min(slots, experts, rng.choice([1, 2, 3, 4, 5, 9, 16]))
                arm = dict(width=width, window=rng.choice([0, 1, 17, 100, 333]), adaptive=True)
                sweep = 5 if (n+j)%6 == 0 else 0
                arms = [arm, dict(arm, ready=True), dict(arm, adaptive=False, deadline=not sweep and (n+j)%2 == 0)]
                for setting in arms:
                    e, r = compare(runtime, group, layers, experts, slots, profile, setting, sweep)
                    trials += 1
                    events += e
                    ranks += r
            if n in (1, 4, 8, 12, 16):
                print(n, "lanes reached", events, "events checked", flush=True)
    print(f"Matched {trials} uneven waves with {ranks:,} ranks and {events:,} ordered events.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--binary", type=Path)
    p.add_argument("--reserve-gib", type=int, default=2)
    p.add_argument("--min-free-percent", type=int, default=16 if sys.platform == "darwin" else 0)
    p.add_argument("--cxx", default=os.environ.get("CXX","c++"))
    o = p.parse_args()
    if not __debug__ or o.reserve_gib < 1 or not 0 <= o.min_free_percent <= 100 or (o.min_free_percent and sys.platform != "darwin"):
        p.error("enable assertions and choose valid reserves")
    run(o)
