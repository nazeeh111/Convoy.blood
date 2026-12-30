"""Exhaust all reservations through eight lanes, then cross-check route evidence."""
from collections import Counter
from copy import deepcopy
from functools import cache
from itertools import combinations_with_replacement
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"bench"))
from deadline_replay import controls, report, verify_row
from sweep_replay import Lane, deadline_owner


@cache
def fits(remaining, slot):
    """Try every possible next lane, with no greedy ordering assumption."""
    return not remaining or any(slot <= due and fits(remaining[:j]+remaining[j+1:], slot+1)
                                for j, due in enumerate(remaining))


def reservations():
    rng = random.Random(673064)
    sets = choices = infeasible = 0
    for n in range(1, 9):
        # n+1 represents a vacant lane. Permuting lanes changes priorities
        # but never whether a reservation is feasible.
        for multiset in combinations_with_replacement(range(1, n+2), n):
            times = list(multiset)
            rng.shuffle(times)
            times = [d if d <= n else None for d in times]
            active = [i for i, d in enumerate(times) if d is not None]
            allowed = [i for i in active if fits(tuple(sorted(times[j] for j in active if i != j)), 2)]
            rows = [Lane(last=t or 0, mask=int(bool(t)), layer=rng.randrange(5)) for t in times]
            sets += 1
            if active and not allowed:
                try:
                    deadline_owner(rows, 0, 0, 5, n)
                except ValueError:
                    infeasible += 1
                    continue
                raise AssertionError(("accepted infeasible deadlines", times))
            pivot = rng.randrange(5)
            for cursor in range(n):
                for warm in (False, True):
                    i, tight = deadline_owner(rows, cursor, pivot, 5, n, near=not warm)
                    def priority(k):
                        return 0 if warm else (rows[k].layer-pivot)%5, (k-cursor)%n
                    assert i == min(allowed, key=priority, default=None)
                    # A tight prefix may also contain all active lanes.
                    assert tight == any(sum(t is not None and t <= h for t in times) == h for h in range(1, n))
                    choices += 1
    assert sets == 17_576
    print(f"{sets:,} deadline multisets, {infeasible:,} infeasible sets and {choices:,} tie and order checks")


def recorded():
    root = ROOT/"results"
    data = json.loads((root/"trace/deadline.json").read_text())
    assert report(data) == (root/"trace/DEADLINE.md").read_text()
    oracle = json.loads((root/"graphs/deadline-feedback.json").read_text())
    assert oracle["schema"] == 2 and data["controller"] == oracle["binary"]
    groups = {}
    refs = controls()
    for row, group in zip(data["runs"], refs, strict=True):
        base = group["cyclic"]
        key = row["model"], row["profile"], row["agents"]
        before, after = groups.setdefault(key, (Counter(), Counter()))
        for source, dest in ((base, before), (row, after)):
            for k in ("fetches", "ranges", "elapsed_units", "records", "ranks"):
                dest[k] += source[k]
            dest["worst"] = max(dest["worst"], source["slowest_units"])
            assert source["max_turn_gap"] <= key[-1]
    assert len(data["runs"]) == 162 and len(groups) == 34
    assert sum(row["records"] for row in data["runs"]) == 6_679_684
    assert sum(row["ranks"] for row in data["runs"]) == 2_951_936
    assert sum(a["fetches"] > b["fetches"] for a, b in groups.values()) == 29
    assert {key for key, (a, b) in groups.items() if a["fetches"] < b["fetches"]} == {
        ("olmoe", "stagger", 2), ("olmoe", "stagger", 3)}
    for model, lanes, before, after in (("olmoe", 16, 102833, 55564), ("granite", 12, 19783, 8404)):
        a, b = groups[model, "stagger", lanes]
        assert (a["fetches"], b["fetches"]) == (before, after)
        assert all(b[k] < a[k] for k in ("ranges", "elapsed_units", "worst"))
    for key, value in (("ranks", 0), ("records", 0), ("forced", 10**9), ("max_turn_gap", 13),
                       ("route_sha256", "0"*64), ("event_sha256", "00"), ("slowest_units", 0)):
        bad = deepcopy(data["runs"][-1])
        bad[key] = value
        try:
            verify_row(bad, refs[-1])
        except ValueError:
            continue
        raise AssertionError("undetected mutation of "+key)
    print("Verified all 162 cohorts, 34 pooled comparisons and seven rejected mutations.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    reservations()
    recorded()
