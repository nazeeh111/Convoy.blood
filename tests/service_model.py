"""Check the published TLC report with a separate, Python-only state enumeration."""
from __future__ import annotations

from collections import deque
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent/"formal"
IDLE = (-1, 0, 0)


def transitions(state, delay, grace, fault=None):
    # Store a tuple per lane instead of three functions over the lane set.
    rows, cursor, slow, waiting = state
    n = len(rows)
    ready = [i for i, (age, _, _) in enumerate(rows) if age >= 0]
    for i in range(n):
        arriving = rows[i] == IDLE
        change = (0, grace, 0) if arriving else IDLE
        changed = rows[:i]+(change,)+rows[i+1:]
        if fault == "renew" and arriving:
            changed = tuple((a, grace, d) if a >= 0 else IDLE for a, _, d in changed)
        yield changed, cursor, slow, waiting
    if not ready:
        return
    if slow and len(ready) < n and all(rows[i][1] for i in ready):
        updated = tuple((a, c-1, p+1) if a >= 0 else IDLE for a, c, p in rows)
        yield updated, cursor, slow, True
    oldest = max(rows[i][0] for i in ready)
    if delay == 0:
        possible = [min(ready, key=lambda i: (i-cursor)%n)]
    elif oldest >= delay and fault != "ignore-urgency":
        possible = [i for i in ready if rows[i][0] == oldest]
    else:
        possible = ready
    for owner in possible:
        choices = []
        for i, (age, _, paid) in enumerate(rows):
            # A selected lane can finish or continue. A peer can remain
            # unserved. An idle lane can appear after the owner is chosen.
            if i == owner:
                choices.append((IDLE, (0, 0, paid)))
            elif age >= 0:
                choices.append(((age+1, rows[i][1], paid), IDLE, (0, 0, paid)))
            else:
                # Staying vacant and arriving then finishing lead to the
                # same state but are distinct generated transitions in TLC.
                choices.append((IDLE, (1, grace, 0), (0, 0, 0), IDLE))
        for after in product(*choices):
            for next_slow in (False, True):
                yield after, (owner+1)%n, next_slow, False


def explore(n, delay, grace, fault=None):
    initial = ((IDLE,)*n, 0, False, False)
    todo, seen = deque([(initial, 1)]), {initial}
    generated, worst, longest = 1, 0, 0
    while todo:
        state, depth = todo.popleft()
        rows, _, slow, waiting = state
        assert not waiting or slow, "WarmSkipsWait"
        for age, credit, paid in rows:
            assert age < n+delay, "ServiceBound"
            assert 0 <= credit <= grace-paid <= grace, "NoRestart"
            assert age >= 0 or (age, credit, paid) == IDLE, "IdleIsClean"
            worst = max(worst, age+1)
            longest = max(longest, paid)
        served = False
        for after in transitions(state, delay, grace, fault):
            generated += 1
            served |= not after[3] and after[2] != slow
            if after not in seen:
                todo.append((after, depth+1))
                seen.add(after)
        assert served or all(row == IDLE for row in rows), "CanServe"
    # The contract allows n+D turns. It need not be tight. The owner
    # immediately preceding urgency is younger (or has already left),
    # so it cannot be one of the older competitors.
    expected = 1 if n == 1 else n+max(0, delay-1)
    assert worst == expected and longest == (grace if n > 1 else 0)
    print(f"{n} lanes, threshold {delay}, maximum gap {worst} of {n+delay}, grace {longest} of {grace}")
    return dict(distinct=len(seen), depth=depth, generated=generated)


def main():
    report = json.loads((HERE/"checked.json").read_text())
    assert report["files"] == {name:sha256((HERE/name).read_bytes()).hexdigest() for name in
                               ("Service.tla", "Cyclic.cfg", "Sweep.cfg")}
    assert report["checks"] == ["ServiceBound", "NoRestart", "WarmSkipsWait", "CanServe", "IdleIsClean", "NoDeadlock"]
    for name in ("Cyclic", "Sweep"):
        settings = (HERE/(name+".cfg")).read_text()
        n, d, grace = map(int, re.findall(r"= (\d+)", settings))
        result = explore(n, d, grace)
        assert result == report["runs"][name], (name, result)
        print(name, result, "depth includes initial state")
    for fault, rule in (("ignore-urgency", "ServiceBound"), ("renew", "NoRestart")):
        try:
            explore(3, 2, 2, fault)
        except AssertionError as e:
            assert str(e) == rule, (fault, e)
        else:
            raise AssertionError("mutation survived: "+fault)
    print("Detected both deliberately broken controls.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    main()
