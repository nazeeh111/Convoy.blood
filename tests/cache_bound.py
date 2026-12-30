"""Independent exhaustive checks of the finite-cache, concurrent read bound."""
from __future__ import annotations

from functools import lru_cache
from itertools import combinations, product
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"bench"))
import cache_bound as bound


def exact(requests, slots, experts, width, lanes):
    """Enumerate admissions, broadcasts, row order, extents and resident sets.

    Each request has one ordered sequence of sets. A ready key advances
    every current consumer, which does not force later keys to run early.
    Keep each possible subset of the old cache when a new extent arrives.
    The two optima can come from different schedules.
    """
    sequences = tuple(tuple(frozenset(r) for r in req) for req in requests)
    empty = frozenset()

    @lru_cache(None)
    def visit(waiting, active, cache):
        if not active and not waiting:
            return 0, 0
        best_keys = best_batches = 10**9

        def update(state, added):
            nonlocal best_keys, best_batches
            more_keys, more_batches = visit(*state)
            best_keys = min(best_keys, more_keys+added)
            best_batches = min(best_batches, more_batches+int(bool(added)))

        if len(active) < lanes:
            for i in waiting:
                new = tuple(sorted((*active, (i, 0, sequences[i][0]))))
                update((waiting-{i}, new, cache), 0)
        ready = set().union(*(x[2] for x in active))
        actions = [(frozenset({x}), True) for x in ready & cache]
        for x in ready-cache:
            for span in range(1, min(slots, width)+1):
                y = x+span-1
                if y//experts != x//experts or y not in ready or y in cache:
                    break
                actions.append((frozenset(range(x, y+1)), False))
        for keys, hit in actions:
            after = []
            for i, pos, row in active:
                rest = row-keys
                if rest:
                    after.append((i, pos, rest))
                elif pos+1 < len(sequences[i]):
                    after.append((i, pos+1, sequences[i][pos+1]))
            if hit:
                update((waiting, tuple(after), cache), 0)
            else:
                keep = min(len(cache), slots-len(keys))
                for retained in combinations(cache, keep):
                    update((waiting, tuple(after), keys.union(retained)), len(keys))
        assert best_keys < 10**9
        return best_keys, best_batches
    result = visit(frozenset(range(len(sequences))), (), empty)
    visit.cache_clear()
    return result


def naive_counts(rows, cuts):
    keys = set().union(*map(set, rows))
    limits = [0, *cuts, len(rows)]
    return {k:sum(any(k in row for row in rows[a:b]) for a, b in zip(limits, limits[1:])) for k in keys}


def searches():
    rng = random.Random(9812)
    for _ in range(90):
        sequences = [[rng.sample(range(6), rng.randint(1, 4)) for _ in range(rng.randint(1, 8))]
                     for _ in range(rng.randint(1, 5))]
        slots = rng.randint(1, 5)
        summary, proof = bound.solve(sequences, slots, 6, min(3, slots))
        counts = []
        for rows, best in zip(sequences, proof["cuts"], strict=True):
            candidates = []
            for mask in range(1 << (len(rows)-1)):
                cuts = [j+1 for j in range(len(rows)-1) if mask & 1 << j]
                candidates.append((sum(naive_counts(rows, cuts).values())-len(cuts)*slots, -len(cuts)))
            counts.append(naive_counts(rows, best))
            assert (sum(counts[-1].values())-len(best)*slots, -len(best)) == max(candidates)
        keys = set().union(*[set(c) for c in counts])
        joint = []
        for enabled in product([False, True], repeat=len(sequences)):
            extra = sum(len(cuts)*slots for active, cuts in zip(enabled, proof["cuts"]) if active)
            value = sum(max([1]+[tab.get(k, 0) for active, tab in zip(enabled, counts) if active]) for k in keys)
            joint.append(value-extra)
        assert summary["key_floor"] == max(joint)
        assert bound.check(sequences, slots, 6, min(3, slots), proof) == summary
    for slots in (1, 2, 3):
        rows = [[(0,), (1,), (2,), (0,), (1,), (2,)], [(3,), (4,), (5,), (3,), (4,), (5,)]]
        info, proof = bound.solve(rows, slots, 6, 1)
        if slots < 3:
            assert info["contributing_requests"] == 2
        assert info["key_floor"] == 12-2*slots
        assert info["min_loads"] == {1: 12, 2: 8, 3: 6}[slots]
    for cuts in ([-1], [0], [1, 1], [2], [True]):
        try:
            bound.check([[(0,), (1,)]], 1, 2, 1, dict(chosen=1, cuts=[cuts]))
        except ValueError:
            continue
        raise AssertionError("invalid segment accepted")
    print("Recomputed 90 partition and joint subset searches by enumeration.")


def gap_counts(rows, points, slots):
    charges = {}
    credit = sum(slots if p%2 else slots-1 for p in points)
    for key in set().union(*map(set, rows)):
        visits = [j for j, row in enumerate(rows) if key in row]
        charges[key] = 1 + sum(any(2*a < t < 2*b for t in points)
                               for a, b in zip(visits, visits[1:]))
    return charges, credit


def gaps():
    rng = random.Random(77018)
    cases = stronger = 0
    for _ in range(100):
        n = rng.randint(1, 4)
        sequences = [[rng.choices(range(6), k=rng.randint(1, 5)) for _ in range(rng.randint(1, 6))]
                     for _ in range(n)]
        slots = rng.randint(1, 4)
        summary, proof = bound.solve(sequences, slots, 6, min(slots, 3))
        tables = []
        for rows, points in zip(sequences, proof["points"], strict=True):
            options = []
            locations = range(1, 2*len(rows)-2)
            for used in range(len(locations)+1):
                for subset in combinations(locations, used):
                    table, cost = gap_counts(rows, subset, slots)
                    options.append((sum(table.values())-cost, -used))
                    cases += 1
            tab, fee = gap_counts(rows, points, slots)
            assert (tab, fee) == bound.gap_charges(rows, points, slots)
            assert (sum(tab.values())-fee, -len(points)) == max(options)
            tables.append((tab, fee))
        keys = set().union(*(set(c) for c, _ in tables))
        scores = []
        for enabled in product([False, True], repeat=n):
            chosen = [pair for choice, pair in zip(enabled, tables) if choice]
            total = sum(max([1]+[tab.get(k, 0) for tab, _ in chosen]) for k in keys)
            scores.append(total-sum(fee for _, fee in chosen))
        assert summary["gap_floor"] == max(scores)
        old = bound.check(sequences, slots, 6, min(slots, 3), {k: proof[k] for k in ("chosen", "cuts")})
        assert all(old[k] <= summary[k] for k in ("min_loads", "min_batches", "min_slots_no_reload"))
        stronger += old["min_loads"] < summary["min_loads"]
    assert stronger > 0
    # The one slot cannot retain key 0 during the required use of key 1.
    rows = [[(0,), (1,), (0,)]]
    info, proof = bound.solve(rows, 1, 2, 1)
    assert info["key_floor"] == 2 and info["min_loads"] == 3
    assert proof["points"] == [[2]]
    for malformed in ({"points": [[0]]}, {"points": [[4]]}, {"points": [[True]]},
                      {"points": [[2, 2]]}, {"points": [[2, 1]]}, {"points": []},
                      {"point_subset": 2}, {"point_subset": True}):
        try:
            bound.check(rows, 1, 2, 1, dict(proof, **malformed))
        except ValueError:
            continue
        raise AssertionError("invalid gap certificate accepted")
    print(cases, "reuse-gap cut sets checked,", stronger, "strict load bound improvements on 100 problems.")


def intervals():
    checked = 0
    for weights in product(range(3), repeat=6):
        loads = {k: v for k, v in enumerate(weights) if v}
        for width in (1, 2, 3):
            best = 0
            for size in range(len(loads)+1):
                for chosen in combinations(loads, size):
                    # Explicitly test every legal contiguous interval.
                    if all(sum(x in chosen for x in range(first, end+1)) <= 1
                           for first in loads for end in range(first, first+width)
                           if first//3 == end//3 and all(k in loads for k in range(first, end+1))):
                        best = max(best, sum(loads[k] for k in chosen))
            assert bound.separated(loads, 3, width) == best
            checked += 1
    print(checked, "weighted contiguous-read bounds checked against all legal ranges.")


def exhaustive():
    trials = 0
    rng = random.Random(2411)
    singles = ((0,), (1,), (2,))
    ranks = (*singles, (0, 1), (1, 2), (0, 2))
    def compare(q, s, e, w, n):
        nonlocal trials
        loads, batches = exact(q, s, e, w, n)
        result, _ = bound.solve(q, s, e, w, n)
        assert result["min_loads"] <= loads and result["min_batches"] <= batches, (q, s, w, n, result, loads, batches)
        if loads == result["distinct"]:
            assert result["min_slots_no_reload"] <= s
        trials += 1
        return loads
    for rows in product(ranks, repeat=3):
        peak = bound.peak_live(rows)
        cold = len(set().union(*map(set, rows)))
        for s in range(1, 4):
            got = compare([rows], s, 3, min(s, 2), 1)
            assert (got == cold) == (s >= peak), (rows, s, peak)
    for rows in product(singles, repeat=4):
        for n in (1, 2):
            for s in range(1, 4):
                compare([rows[:2], rows[2:]], s, 3, min(2, s), n)
    for _ in range(120):
        q = [[rng.choice(ranks) for _ in range(rng.randint(1, 3))] for _ in range(rng.randint(2, 3))]
        s = rng.randint(1, 3)
        compare(q, s, 3, rng.randint(1, s), rng.randint(1, len(q)))
    print(trials, "complete small scheduling problems with no overclaim of unavoidable work.")


def schedules():
    # The exact solver has no notion of next-use ordering or cut witnesses.
    # A single sequence of unions enforces the row barrier between waves.
    rng = random.Random(8718)
    matched = 0
    for _ in range(256):
        q = [[rng.choices(range(5), k=rng.randint(1,3)) for _ in range(rng.randint(1,5))]
             for _ in range(rng.randint(1,4))]
        lanes = rng.randint(1, len(q))
        slots = rng.randint(1, 4)
        waves = bound.aligned(q, lanes)
        expected = []
        for start in range(0, len(q), lanes):
            batch = q[start:start+lanes]
            for index in range(max(map(len, batch))):
                expected.append(set(k for r in batch if index < len(r) for k in r[index]))
        assert list(map(set, waves)) == expected
        low = bound.solve(q, slots, 5, 1, lanes)[0]["min_loads"]
        actual = exact([waves], slots, 5, 1, 1)[0]
        result = bound.optimum(waves, slots)
        assert low <= actual == result["min_loads"]
        assert result["gap_floor"] <= actual
        matched += result["gap_floor"] == actual
    assert 0 < matched < 256
    for bad in ([], [[]], [[(1,0),(2,0)]], [[(0,1),(1,0)]], [[(1,0),(1,0)]]):
        try:
            bound.replay_slots([(0,1)], 1, bad)
        except ValueError:
            continue
        raise AssertionError("broken schedule accepted")
    print("256 exact row schedules,", matched, "also certified by the independent gap bound.")


def observed():
    doc = json.loads((ROOT/"results/graphs/live-feedback.json").read_text())
    sequences = {name:bound.routes(rows, 8) for name, rows in doc["references"].items()}
    proofs = {name:bound.solve(rows, 4, 8, 4)[1] for name, rows in sequences.items()}
    for trial in doc["runs"]:
        name = trial["model"]
        limits = bound.check(sequences[name], 4, 8, 4, proofs[name], trial["lanes"])
        for scope in ("engine", "http"):
            metrics = trial[scope]
            assert limits["min_loads"] <= metrics["fetches"]
            assert limits["min_batches"] <= metrics["read_batches"]
        if trial["lanes"] == 16:
            plan = dict(experts=8, slots=4, lanes=16, effective_span=4)
            direct = bound.diagnose(doc["references"][name], plan, trial["engine"])
            assert all(direct[k] == v for k, v in limits.items())
            assert direct["min_loads"]+direct["removable_loads_at_most"] == trial["engine"]["fetches"]
        assert (limits["min_slots_no_reload"], limits["sufficient_slots"]) == (
            (17, 24) if trial["model"] == "cues" else (18, 23))
        if trial["lanes"] == 1:
            assert limits["min_loads"] == (421 if trial["model"] == "cues" else 721)
    print("Checked the storage bound against all 64 recorded adaptive sessions.")


def published_table():
    doc = json.loads((ROOT/"results/graphs/live-feedback.json").read_text())
    text = (ROOT/"docs/cache-bound.md").read_text()
    lines = [line for line in text.splitlines() if line.startswith(("| Cues |", "| Shakespeare |"))]
    assert len(lines) == 6
    for name, model in (("cues", "Cues"), ("language", "Shakespeare")):
        seq = bound.routes(doc["references"][name], 8)
        _, proof = bound.solve(seq, 4, 8, 4)
        for n in (1, 4, 16):
            real = next(r["engine"] for r in doc["runs"] if r["lanes"]==n and r["model"]==name)
            low = bound.check(seq, 4, 8, 4, proof, n)
            cells = (n, low["min_loads"], real["fetches"], real["fetches"]-low["min_loads"],
                     low["min_batches"], real["read_batches"])
            expected = f"| {model} | " + " | ".join(f"{v:,}" for v in cells) + " |"
            assert expected in lines, expected
    print("All six rows of the capacity table match the certificates and recorded runs.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Keep assertions enabled")
    searches()
    gaps()
    intervals()
    exhaustive()
    schedules()
    observed()
    published_table()
