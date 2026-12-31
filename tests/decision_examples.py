"""Check signed bisection, intervention replay and deltas on uneven public routes."""
from __future__ import annotations

from copy import deepcopy
from itertools import product
import json
from pathlib import Path
import random
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"bench"))
import decision as d
import route_lab as lab
from policy_model import simulate


def nonmonotone():
    tested = 0
    for n in range(1, 9):
        for values in product(range(4), repeat=n+1):
            if values[-1] <= values[0]:
                continue
            i, x, y, path = d.bisect_loss(n, values[0], values[-1], values.__getitem__)
            assert values[i+1] == y > x == values[i]
            assert len(path) <= 2+(n-1).bit_length()
            assert len(dict(path)) == len(path) and all(values[j] == v for j, v in path)
            tested += 1
    for bad in ((0, 1, 2), (3, 8, 8), (17, 4, 1)):
        try:
            d.bisect_loss(*bad, lambda _:0)
        except ValueError:
            continue
        raise AssertionError("there is no positive difference to isolate")
    print(f"{tested:,} positive endpoint gaps with arbitrary intermediate signs.")


def reconstruct(log, group, layers, profile):
    """Read the actual event format. Recompute every completion, arrival and clock term."""
    total = sum(len(keys) for seq in group for keys in seq)
    top = len(next(seq[0] for seq in group if seq))
    starts = [(i*5%layers)*(300000+5800*top) for i in range(len(group))]
    pos = [0]*len(group)
    fins = {}
    ledger = dict(ranks=0, compute_ns=0, loads=0, read_ns=0, batches=0, wait_ns=0, idle_ns=0)
    ranks = [set() for _ in group]
    pending = []
    for kind, count, row, a, b in struct.iter_unpack("<BBHBB", log):
        if kind == 0:
            ledger["wait_ns" if row else "idle_ns"] += a+(b<<8)+(count<<16)
            assert not pending
        elif kind == 1:
            assert not pending and b == min(4, 5*ledger["ranks"]//total)
            ledger["batches"] += 1
            ledger["loads"] += count
            if profile == "warm" or b%2 == 0:
                read = 400*(count+1)
            elif profile == "payload":
                read = (8+300*count)*1000
            else:
                read = (300+8*count)*1000
            ledger["read_ns"] += read
        elif kind == 2:
            assert row == pos[count] and group[count][row][a] == b and a not in ranks[count]
            ranks[count].add(a)
            pending.append((row%layers, b))
        elif kind == 3:
            assert count and pending == [(row, a)]*count
            pending.clear()
            ledger["ranks"] += count
            ledger["compute_ns"] += 5000*count
        else:
            assert kind == 4 and not pending and row == pos[count]+1 and ranks[count] == set(range(top))
            ranks[count].clear()
            pos[count] = row
            if row == len(group[count]):
                clock = sum(v for k, v in ledger.items() if k.endswith("_ns"))
                fins[count] = dict(ledger, clock_ns=clock, arrival_ns=starts[count])
    assert pos == list(map(len, group)) and ledger["ranks"] == total and not pending
    return fins


def example_cases():
    cases = [("language",8,False,0), ("language",8,True,0), ("cues",5,True,0), ("cues",9,False,5)]
    raw = json.loads((ROOT/"results/graphs/deadline-feedback.json").read_text())["references"]
    for model, n, ready, sweep in cases:
        rows = raw[model]
        plan = dict(layers=3, experts=8, top_k=2, slots=4, effective_span=4, lanes=n, ready_groups=ready)
        arms = lab.settings(plan, 100, sweep)
        result = lab.analyze(rows, plan, 32, 100, sweep, explain=True)
        assert set(result["explanation"]) == {"elapsed_ns", "slowest_ns", "paired_ns"}
        for metric, item in result["explanation"].items():
            assert item["status"] == "loss"
            control, price = item["control"], item["profile"]
            if metric == "paired_ns":
                assert control == result["fixed"]
                differences = []
                for candidate in lab.PROFILES:
                    for group in lab.decode_waves(rows, plan, 32):
                        a, b = [simulate(group, 3, candidate, arms[name], 4, sweep=sweep)[2]["completion"]
                                for name in ("adaptive", control)]
                        differences.extend(x-y for x, y in zip(a,b,strict=True))
                assert item["adaptive"]["target_ns"]-item["fixed"]["target_ns"] == max(differences)
            else:
                assert control == result["winners"][price][metric]
            assert control not in ("adaptive","stall-only")
            wave = lab.decode_waves(rows, plan, 32)[item["wave"]-1]
            target = (item["task"]-1)%n if item["task"] else None
            yield model, plan, arms, sweep, price, wave, target, item, metric


def public():
    tested = interventions = conflicts = null = 0
    for model, plan, arms, sweep, price, wave, target, point, metric in example_cases():
        k = point["decision"]-1
        actions = {}
        for key, cut in (("fixed",0), ("adaptive", point["steps"]), ("switch_here",k),
                         ("switch_next",k+1), ("single_change",k)):
            once = key == "single_change"
            probe = d.Intervention(arms[point["control"]], cut, watch=k, once=once)
            stream, m, t = simulate(wave, plan["layers"], price, arms["adaptive"], plan["slots"],
                                    sweep=sweep, intervention=probe, record=True)
            actual = reconstruct(stream, wave, plan["layers"], price)
            assert actual == probe.finished
            assert [actual[i]["clock_ns"]-actual[i]["arrival_ns"] if seq else 0
                    for i, seq in enumerate(wave)] == t["completion"]
            actions[key] = d.ledger(probe, target)
            sample = point[key]
            assert sample["target_ns"] == (t["completion"][target] if target is not None else m["elapsed_ns"])
            assert sample["gap"] == m["max_turn_gap"] <= len(wave)+sweep
            assert sample["elapsed_ns"] == m["elapsed_ns"] and sample["slowest_ns"] == max(t["completion"])
            if key in ("switch_here","switch_next","single_change"):
                name = "adaptive_action" if key == "switch_next" else "fixed_action"
                assert probe.before == point["before"] and probe.action == point[name]
            tested += len(stream)//6
            interventions += 1
        for prefix, left, right in (("boundary","switch_next","switch_here"), ("isolated","adaptive","single_change")):
            delta = point[prefix+"_delta"]
            assert all(v == actions[left][k]-actions[right][k] for k,v in delta.items())
            value = sum(v for k, v in delta.items() if k.endswith("_ns"))
            assert value == point["boundary_loss_ns" if prefix=="boundary" else "isolated_saving_ns"]
        assert point["boundary_loss_ns"] > 0 and point["decision"] <= point["steps"]
        assert len(point["tested_boundaries"]) <= 2+(point["steps"]-1).bit_length()
        conflicts += point["impact"]["delayed"] > 0 and point["isolated_saving_ns"] > 0
        null += point["isolated_saving_ns"] == 0
        if model == "language" and plan["ready_groups"] and metric != "paired_ns":
            if target is None:
                assert point["decision"] == 1 and point["isolated_saving_ns"] == 294000
                assert point["impact"]["delayed"] == 5 and point["impact"]["delayed_task"] == 16
                assert point["impact"]["largest_delay_ns"] == 1826800
            else:
                assert point["decision"] == 62 and point["isolated_saving_ns"] == 3889600
                assert point["task"] == 4 and not point["impact"]["delayed"]
    assert conflicts and null and interventions == 60
    print(f"{interventions} branches, {tested:,} events. Rebuilt every completion and all signed terms.")


def sparse():
    rows = json.loads((ROOT/"results/graphs/deadline-feedback.json").read_text())["references"]["language"]
    plan = dict(layers=3, experts=8, top_k=2, slots=3, effective_span=3, lanes=3, ready_groups=True)
    for row in rows[:3]:
        row["token_ids"] = []
        row["layers"] = row["layers"][:-21]
        row["routes"] = row["routes"][:-21]
    assert lab.analyze(rows[:3], plan, 32, 100, explain=True)["status"] == "empty"
    short = lab.analyze(rows[3:8], plan, 32, 100, explain=True)
    extended = lab.analyze(rows[:8], plan, 32, 100, explain=True)
    assert short["costs"] == extended["costs"]
    for name, item in short["explanation"].items():
        other = extended["explanation"][name]
        if item["status"] == "loss":
            assert other["wave"] == item["wave"]+1
            assert other["task"] == (item["task"]+3 if item["task"] else None)
    changed = deepcopy(rows[:8])
    for row in changed:
        row["response"] = "DO NOT DISPLAY"
        row["token_ids"] = [67894567]*len(row["token_ids"])
    assert extended == lab.analyze(changed, plan, 32, 100, explain=True)
    data = json.dumps(extended)
    assert all(x not in data for x in ("DO NOT DISPLAY", "67894567", "routes", "token_ids", "prompt"))
    single = dict(plan, effective_span=1, lanes=1)
    test = lab.analyze(rows[3:4], single, 32, 0, explain=True)
    assert all(x == {"status":"no_loss"} for x in test["explanation"].values())
    print("Skipped empty waves retain task numbers. Private text and IDs did not affect the analysis.")


def seams():
    # Same width but a different run alignment can move the chosen key.
    # Adjacent expert IDs and their original ranks must stay private.
    seen = 0
    rng = random.Random(604825)
    for i in range(90):
        n = 1+i%16
        experts = rng.randint(3, 16)
        layers = 1+i%4
        top = rng.randint(1,min(experts,6))
        slots = rng.randint(1,8)
        span = rng.randint(1,min(experts,slots))
        sweep = 0 if i%7 else 5
        plan = dict(layers=layers, experts=experts, top_k=top, slots=slots, effective_span=span,
                    lanes=n, ready_groups=bool(i&2))
        wave = [[tuple(rng.sample(range(experts),top)) for _ in range(layers*rng.randrange(int(j==0),4))]
                for j in range(n)]
        arms = lab.settings(plan, [0,13,80,100][i%4], sweep)
        adaptive = arms["adaptive"]
        fixed = rng.choice([v for v in arms.values() if not v["adaptive"]])
        price = list(lab.PROFILES)[i%5]
        a, f = [d.run(wave, plan, price, arm, sweep) for arm in (adaptive, fixed)]
        steps = a["turns"]+a["wait_calls"]
        for k, row in ((0,f),(steps,a)):
            matcher = d.Intervention(fixed,k)
            actual = d.run(wave,plan,price,adaptive,sweep,matcher)
            assert actual["completion"] == row["completion"] and actual["elapsed_ns"] == row["elapsed_ns"]
        for k in (0,steps-1,rng.randrange(steps)):
            x, y, z = [d.Intervention(fixed, cut, watch=k, once=only)
                       for cut, only in ((k,False),(k+1,False),(k,True))]
            left, right, edited = [d.run(wave,plan,price,adaptive,sweep,b) for b in (x,y,z)]
            assert x.state == y.state == z.state and x.action == z.action
            if left["completion"] != right["completion"]:
                assert x.action != y.action
            assert edited["gap"] <= n+sweep
            seen += 1
    print(f"{seen} matched prefixes on irregular schedules, including the first and last decisions.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    nonmonotone()
    public()
    sparse()
    seams()
