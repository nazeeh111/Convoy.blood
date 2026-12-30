"""Independent exhaustive test of mandatory caching with arbitrary order in a wave."""
from __future__ import annotations

import argparse
from functools import lru_cache
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"bench"))
import cache_bound as bound


def bits(mask):
    while mask:
        yield mask & -mask
        mask &= mask-1


@lru_cache(None)
def transitions(unserved, occupied, slots):
    """Enumerate every next access and every legal full-cache victim.

    State bits are one-based powers of two. Do not use rankings or assume
    any hit order. Retain every possible terminal cache and its least cost.
    """
    if not unserved:
        return ((occupied, 0),)
    best = {}
    for key in bits(unserved):
        miss = int(not (key & occupied))
        choices = bits(occupied) if miss and occupied.bit_count() == slots else (0,)
        for victim in choices:
            after = (occupied ^ victim) | key
            for state, extra in transitions(unserved ^ key, after, slots):
                best[state] = min(best.get(state, 1 << 30), miss+extra)
    return tuple(best.items())


def signature(bit, masks):
    # Direct lexicographic definition, independent of the backward sort.
    visits = [i for i, row in enumerate(masks) if row & bit]
    visits.append(len(masks))
    return tuple(x if i%2 == 0 else -x for i, x in enumerate(visits))


def exhaustive(size, depth):
    universe = 1 << size
    alphabet = tuple(bits(universe-1))
    states = {s:[m for m in range(universe) if m.bit_count() <= s] for s in range(1,size+1)}
    objects = {m:tuple(bits(m)) for m in range(1,universe)}
    cases = comparisons = 0

    def visit(masks, values):
        nonlocal cases, comparisons
        if len(masks) == depth:
            return
        for head in range(1, universe):
            path = (head, *masks)
            waves = [objects[m] for m in path]
            ranks = bound.preferences(waves)
            costs = {}
            order = sorted(alphabet, key=lambda k:signature(k, path))
            prior = len(waves)*size+1
            for slots, configs in states.items():
                future = values[slots]
                table = {s:min(t+future[last] for last, t in transitions(head, s, slots)) for s in configs}
                costs[slots] = table
                trace = bound.allocation(ranks, slots)
                observed = bound.replay_slots(waves, slots, trace)
                assert observed == table[0] <= prior, (waves, slots, trace, observed, table[0])
                prior = observed
                cases += 1
                # The exchange claim must hold for every initial cache,
                # including keys that never appear in the suffix.
                for occupied in configs:
                    if occupied.bit_count() == slots:
                        continue
                    choices = [table[occupied|k] for k in order if not occupied & k]
                    assert sorted(choices) == choices, (waves, slots, occupied, order, choices)
                    assert 0 <= table[occupied]-max(choices) <= table[occupied]-min(choices) <= 1
                    comparisons += len(choices)-1
            visit(path, costs)
    visit((), {s:dict.fromkeys(options, 0) for s, options in states.items()})
    assert cases == size*sum((universe-1)**i for i in range(1,depth+1))
    print(f"{size} keys through {depth} waves. {cases:,} exact schedules and {comparisons:,} exchange checks.")


def ties():
    # After each shared wave one key is resident. With no bypass the last
    # one must be A to avoid a final miss. Hence the right first survivor
    # changes with the parity of an arbitrarily long tied prefix.
    for m in (1, 2, 3, 4, 5, 8, 16, 31, 32, 4095, 4096):
        waves = [(1, 2)]*m + [(1,)]
        schedule = bound.allocation(bound.preferences(waves), 1)
        assert schedule[0][-1][0] == (1 if m%2 else 2)
        assert bound.replay_slots(waves, 1, schedule) == m+1
        assert bound.optimum(waves, 1)["min_loads"] == m+1
    # A and B survive both sides of the center under the relaxed gap
    # count. The third key still needs a slot when actually consumed.
    result = bound.optimum([(1,2), (1,2,3), (1,2)], 2)
    assert result == dict(gap_floor=3, min_loads=4, min_slots_no_reload=3)
    print("Arbitrarily long tie construction checked through 4,096 shared waves.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--deep", action="store_true")
    args = p.parse_args()
    if not __debug__:
        p.error("keep assertions enabled")
    ties()
    exhaustive(3, 6 if args.deep else 5)
    exhaustive(4, 4 if args.deep else 2)
