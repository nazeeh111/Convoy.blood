"""Compare progress certificates with every legal access order on tiny routes."""
from __future__ import annotations

from dataclasses import replace
from functools import lru_cache
from itertools import product
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"bench"))
import lead


def exact(lanes, slots):
    """Map every attainable vector of prefix leads to its minimum load count.

    Each job is one rank, even for repeated keys. A job may run after all
    earlier rows of its lane. Hits need no special treatment for sharing.
    Try every eviction on a full miss. Evicting earlier never helps.
    """
    jobs = sorted((r, lane, key) for lane, seq in enumerate(lanes)
                  for r, row in enumerate(seq) for key in row)
    n = len(jobs)
    full = (1 << n)-1
    end = jobs[-1][0]+1
    required = [sum(1 << j for j, (p, other, _) in enumerate(jobs) if p < r and other == lane)
                for r, lane, _ in jobs]

    def prefix(todo):
        return jobs[(todo & -todo).bit_length()-1][0] if todo else end

    @lru_cache(None)
    def visit(todo, cache):
        if not todo:
            return {(): 0}
        result = {}
        for i, (_, _, key) in enumerate(jobs):
            if not todo >> i & 1 or required[i] & todo:
                continue
            remaining = todo ^ (1 << i)
            # This job can finish several prefixes if shorter lanes lag.
            highest = jobs[(full ^ remaining).bit_length()-1][0]
            added = tuple(highest-k for k in range(prefix(todo), prefix(remaining)))
            miss = int(key not in cache)
            for victim in cache if miss and len(cache) == slots else (None,):
                after = (cache - {victim}) | {key}
                for tail, cost in visit(remaining, after).items():
                    profile = added + tail
                    result[profile] = min(result.get(profile, n+1), miss+cost)
        return result

    costs = visit(full, frozenset())
    visit.cache_clear()
    assert all(len(profile) == end and min(profile) == 0 for profile in costs)
    return costs


def all_marks(lanes, slots, limit):
    """Maximize net covered gaps by directly trying every subset of marks."""
    length = max(map(len, lanes))
    keys = {key for seq in lanes for row in seq for key in row}
    marks = [(k, phase) for k in range(length-limit-1) for phase in (0, 1)]
    prices = [slots-int(phase == 0 and all(k < len(seq) for seq in lanes)) for k, phase in marks]
    intervals = []
    for key in keys:
        uses = sorted({i for seq in lanes for i, row in enumerate(seq) if key in row})
        for i, j in zip(uses, uses[1:]):
            intervals.append(sum(1 << bit for bit, (k, phase) in enumerate(marks)
                                 if (i < k or (phase and i == k)) and k + limit < j))
    return len(keys) + max(
        sum(bool(interval & subset) for interval in intervals)
        - sum(value for bit, value in enumerate(prices) if subset >> bit & 1)
        for subset in range(1 << len(marks)))


def samples():
    rows = ((0,), (1,), (0, 1))
    chains = [seq for n in (1, 2, 3) for seq in product(rows, repeat=n)]
    for i, a in enumerate(chains):
        for b in chains[:i+1]:
            for slots in (1, 2):
                yield [a, b], slots
    # A repeated rank in a prompt, a retired lane, transient slot pressure,
    # and a shared last access with distinct destinations on three lanes.
    yield [[(0, 0, 1), (2,), (0, 1)], [(1,), (0, 2)]], 2
    yield [[(4,)], [(4,), (3,), (4,), (3,)]], 1
    yield [[(1,), (1, 2), (1,)]], 1
    yield [[(3,), (2, 3)], [(2,), (3,)], [(1,), (3,)]], 1
    # Six loads allow no repeats. Serving the three short-lane keys
    # together with the long lane's last row costs three late prefixes.
    yield [[(0, 3, 4)], [(1,), (2,), (5,), (0, 3, 4)]], 1
    rng = random.Random(10373)
    for _ in range(112):
        n = rng.randint(2, 4)
        lanes = [[tuple(rng.sample(range(5), rng.randint(1, 2)))
                  for _ in range(rng.randint(1, 6-n))] for _ in range(n)]
        yield lanes, rng.randint(1, 3)


def main():
    assert __debug__
    cases = profiles = certificates = targets = strict = tight = stronger = 0
    for lanes, slots in samples():
        demand = lead.Demand.collect(lanes)
        costs = exact(lanes, slots)
        cases += 1
        profiles += len(costs)
        length = max(map(len, lanes))
        aligned = costs[(0,)*length]
        assert demand.cost(slots) == aligned
        aggregate = replace(demand, waves=range(length))
        proofs = []
        for limit in range(length):
            proof = lead.certificate(demand, slots, limit)
            assert lead.certificate(aggregate, slots, limit) == proof
            proofs.append(proof)
            optimum = min(cost for profile, cost in costs.items() if max(profile) <= limit)
            assert proof["floor"] == all_marks(lanes, slots, limit) <= optimum, (lanes, slots, proof)
            certificates += 1
            tight += proof["floor"] == optimum
        for target in range(demand.distinct-1, aligned+1):
            feasible = [profile for profile, cost in costs.items() if cost <= target]
            necessary = lead.inverse(demand, slots, target)
            assert necessary == next((i for i, p in enumerate(proofs) if p["floor"] <= target), None)
            if feasible:
                assert necessary <= min(map(max, feasible))
            for limit, proof in enumerate(proofs):
                predictions = [lead.exceptions(proof, target)] + [
                    lead.exposure(demand, slots, limit, target, period) for period in range(1, length+1)]
                if target == aligned-1:
                    summary = lead.pressure(demand, slots, limit, target)
                    assert summary["late_prefixes"] == (None if predictions[0] is None else max(predictions))
                    expected = next((s for s in range(1, demand.distinct+1)
                                     if all_marks(lanes, s, limit) <= target), None)
                    assert summary["necessary_slots"] == expected
                if target < demand.distinct:
                    assert all(x is None for x in predictions)
                elif feasible:
                    late = min(sum(v > limit for v in p) for p in feasible)
                    assert 0 <= min(predictions) <= max(predictions) <= late, (lanes, target, proof, late)
                    strict += int(max(predictions) > 0)
                    stronger += int(max(predictions) > predictions[0])
                targets += 1
    assert strict and stronger and tight < certificates
    print(f"{cases:,} cache problems, {profiles:,} attainable lead profiles, "
          f"{tight:,}/{certificates:,} floors equal to the true optimum, "
          f"{targets:,} budget checks, {strict:,} nonzero late-prefix bounds on feasible budgets, "
          f"{stronger:,} strengthened by disjoint marks")


if __name__ == "__main__":
    main()
