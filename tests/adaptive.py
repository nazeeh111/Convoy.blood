"""Compare the actual Blood controller to a bounded, deterministic change in read cost.
The BRT2 test host validates every selected ID and the bytes consumed by its rank.
"""
import argparse
import json
import os
from pathlib import Path
import random
import struct
import subprocess
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"bench"))
from blood_trace import payload, test_engine
from doctor import validate


def feedback(runtime, group, layers, experts, *, width=4, slots=4, adaptive=True, slack=0, window=0,
             stagger=False, cost=(800, 300, 300), fault=0, isolated=False, ready=False):
    exe, env = runtime
    raw = (b"BRT3" if isolated else b"BRT2") + payload(group, layers, experts, (*cost, int(stagger)), fault)[4:]
    args = [exe, "engine", "--model", "trace", "--lanes", len(group), "--ctx", 256, "--sync",
            "--timeout-ms", 3600000, "--window-us", window, "--sweep-turns", slack,
            "--read-span", width, "--slots", slots, "--cache-layout", "planes"]
    if adaptive:
        args.append("--adaptive-reads")
    if ready:
        args.append("--ready-groups")
    proc = subprocess.run(list(map(str, args)), input=raw, capture_output=True, cwd=exe.parent, env=env, timeout=180)
    assert not proc.returncode, proc.stderr[-400:]
    m = json.loads(proc.stderr.splitlines()[-2])
    o = SimpleNamespace(lanes=len(group), sweep_turns=slack, read_span=width, window_us=window)
    validate(m, o, adaptive=adaptive, ready=ready)
    bands = [[] for _ in range(5)]
    observed = {}
    waits = []
    jobs = []
    fresh = set()
    missed = 0
    for kind, count, row, a, b in struct.iter_unpack("<BBHBB", proc.stdout):
        if kind == 0:
            assert not jobs and not fresh and 0 < row <= window
            waits.append((count, row))
        elif kind == 1:
            assert not jobs and not fresh and 0 < count <= min(width, slots)
            assert b == min(missed//16, 4)
            fresh = {(row, k) for k in range(a, a+count)}
            missed += 1
            bands[b].append(count)
        elif kind == 2:
            assert group[count][row][a] == b and (count, row, a) not in observed
            observed[count, row, a] = b
            jobs.append((row % layers, b))
        else:
            assert kind == 3 and jobs == [(row, a)]*count
            assert bool(b) == ((row, a) in fresh)
            fresh.discard((row, a))
            jobs.clear()
    assert not fresh and not jobs
    assert len(observed) == m["rank_outputs"] == sum(len(r) for seq in group for r in seq)
    assert m["completed"] == len(group) and m["accepted_tokens"] == len(group)*len(group[0])//layers
    assert m["max_turn_gap"] <= len(group) + slack and m["read_batches"] == missed
    assert sum(map(sum, bands)) == m["fetches"]
    assert m["read_ns"] == sum(len(v)*(cost[1]*1000 if i%2 else cost[0]) for i, v in enumerate(bands))
    if adaptive:
        assert m["adaptive_grouped_reads"] == sum(w > 1 for vals in bands for w in vals)
        assert len(waits) == m["adaptive_wait_calls"] and m["adaptive_wait_ns"] <= sum(t*1000 for _, t in waits)
        assert m["adaptive_span"] <= min(width, slots)
        if cost[1] < 16:
            assert m["adaptive_peak_span"] == 1 and not waits
    return bands, m, waits


def transitions(runtime):
    # Four active keys per layer. Every layer displaces the preceding one.
    seq = [(1, 0, 3, 2)]*(3*48)
    group = [seq]
    bands, m, waits = feedback(runtime, group, 3, 8)
    assert not waits and all(len(v) >= 16 for v in bands)
    assert [v[-8:] for v in bands] == [[w]*8 for w in (1, 4, 1, 4, 1)], bands
    assert m["adaptive_increases"] == m["adaptive_decreases"] == 4
    assert m["adaptive_span"] == 1 and m["adaptive_peak_span"] == 4
    # Phase labels are absent from the request. The exact same phase index
    # with cheap reads throughout must not enable a single group or wait.
    flat, warm, waits = feedback(runtime, group, 3, 8, cost=(800, 1, 300))
    assert all(set(v) == {1} for v in flat)
    assert warm["adaptive_increases"] == warm["adaptive_decreases"] == 0 and not waits
    recurring, spiky, waits = feedback(runtime, group, 3, 8, isolated=True, window=100)
    assert [v[-8:] for v in recurring] == [[w]*8 for w in (1, 4, 1, 4, 1)]
    assert 0 < spiky["adaptive_recovered_ns"] < spiky["adaptive_stall_ns"] == spiky["read_ns"]
    assert spiky["adaptive_recovered_ns"]+spiky["adaptive_filtered_ns"] == spiky["read_ns"]
    assert spiky["adaptive_peak_span"] == 4 and not waits and not spiky["adaptive_grace_ns"]
    # Same inexpensive reads, same four ranks. The second lane can
    # justify using a wider ready group, but never a deliberate wait.
    solo, one, waits = feedback(runtime, group, 3, 8, ready=True, window=100, cost=(800, 1, 300))
    assert one["adaptive_peak_span"] == 1 and not one["adaptive_ready_groups"] and not waits
    assert all(set(v) == {1} for v in solo)
    pair, two, waits = feedback(runtime, [seq, seq], 3, 8, ready=True, window=100, cost=(800, 1, 300))
    assert not waits and two["adaptive_span"] == two["adaptive_peak_span"] == 1
    assert all(set(v) == {4} for v in pair)
    assert two["adaptive_ready_groups"] == two["read_batches"] == len(seq)
    assert two["adaptive_ready_keys"] == two["merged_fetches"] == 3*len(seq)
    assert two["decode_shared_reads"] == two["fetches"] == one["fetches"]
    assert two["rank_outputs"] == 2*one["rank_outputs"]
    print("Two ready lanes used one quarter as many warm batches as a single lane, with zero waits.")
    for width in (1, 2, 4):
        fixed, _, _ = feedback(runtime, group, 3, 8, adaptive=False, width=width)
        assert all(set(v) == {width} for v in fixed)
    # Every gap lies between demanded experts. No stalled read can justify
    # reading the absent weights. Also force short reads and interruptions.
    sparse = [[(0, 2, 4, 6)]*96 for _ in range(3)]
    bands, m, _ = feedback(runtime, sparse, 3, 8, fault=1)
    assert m["adaptive_peak_span"] == 4 and all(set(v) == {1} for v in bands)
    print("One controller moved 1 → 4 → 1 → 4 → 1, stayed narrow on fast reads and crossed no holes.")


def fuzz(runtime):
    rng = random.Random(531109)
    ranks = waits = 0
    for n in range(1, 17):
        for i in range(3):
            levels = rng.randint(2, 5)
            experts = rng.choice([8, 16, 64, 256])
            top = rng.choice([1, 2, 4, 8])
            group = [[rng.sample(range(experts), top) for _ in range(9*levels)] for _ in range(n)]
            slots = rng.choice([1, 3, 4, 8])
            width = rng.choice([1, 3, 4, 16])
            opts = dict(slots=slots, width=width, slack=(0, 1, 32)[i], stagger=bool(i),
                        window=100, fault=int(i == 1), cost=(400, 1 if i == 0 else 240, 250))
            _, m, delays = feedback(runtime, group, levels, experts, **opts)
            waits += len(delays)
            ranks += m["rank_outputs"]
    assert waits > 0
    print(f"48 runs on 1–16 lanes, {ranks:,} private ranks and {waits:,} bounded wait calls.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--binary", type=Path)
    p.add_argument("--cxx", default=os.environ.get("CXX", "c++"))
    p.add_argument("--reserve-gib", type=int, default=2)
    p.add_argument("--min-free-percent", type=int, default=16 if sys.platform == "darwin" else 0)
    opts = p.parse_args()
    if not __debug__ or opts.reserve_gib < 1 or not 0 <= opts.min_free_percent <= 100:
        p.error("run without -O and choose valid guards")
    with test_engine(opts) as runtime:
        transitions(runtime)
        fuzz(runtime)
