"""Exercise the compiled Blood scheduler with recorded ranks and changing synthetic read costs.

The host advances its clock by completed rank destinations, never by read
count or a signal supplied to the controller. Reconstruct its timeline,
each choice's provenance, arrivals and completions in independent Python.
No model, SSD measurement or throughput claim enters this experiment.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace

from blood_trace import FIELDS, ROOT, INPUTS, compare_events, pack, payload, selections, sha, test_engine
from policy_model import predict
import checkpoint
from doctor import validate
from fixtures import digest
from measure import guard
from pressure import require
from readstudy import policies

# Startup and marginal costs in synthetic microseconds. Equal one-key cost.
PROFILES = {"startup": (300, 8), "payload": (8, 300), "one-stripe": (300, 8)}
MODELS = {"olmoe": (64, 16, 8, 32, 16), "granite": (32, 24, 8, 12, 12),
          "language": (8, 3, 2, 31, 16)}
ARMS = policies(4, 100)
ORDERED = policies(4, 100, True)
PRICES = dict(PROFILES, rotating=(300, 8))
REFERENCE = ROOT/"results/language/reference.json"
FIXED = ROOT/"results/trace/controller.json"
GRAPH = 300
COMPUTE = 5000
DEPENDENCIES = ("policy_model.py", "readstudy.py", "doctor.py", "sweep_replay.py", "blood_trace.py",
                "replay.py", "extents.py", "checkpoint.py")


def start(lane, layers, top):
    return (lane*5 % layers)*(top*(COMPUTE+800)+GRAPH*1000)


def after_row(lane, position):
    scale = 50+(lane*37+position*19)%101
    if (position+11*lane)%17 == 0:
        scale += 300
    return GRAPH*10*scale


def price(profile, band, width):
    if band%2:
        setup, marginal = PRICES[profile]
        return (setup+marginal*width)*1000
    return 400*(1+width)


def timeline(data, group, layers, profile, arm):
    """Recover costs and completion times from six-byte events with no host clocks."""
    n = len(group)
    rows, top = len(group[0]), len(group[0][0])
    total = n*rows*top
    done = now = first = joins = hits = 0
    idle = wait_time = reads = filtered = 0
    batches, keys, grouped, slept = ([0]*5 for _ in range(4))
    due = [start(i, layers, top) for i in range(n)]
    finish = [0]*n
    cursor, served = [0]*n, [set() for _ in group]
    fresh, jobs = set(), []
    last = [0]*5
    for kind, count, row, a, b in struct.iter_unpack("<BBHBB", data):
        band = min(4, done*5//total)
        if kind == 0:
            require(not jobs and not fresh, "sleep during dispatch")
            elapsed = count*65536 + b*256 + a
            later = [at-now for i, at in enumerate(due) if not finish[i] and at > now]
            # Advancing the sample exposes a decoder whose first row may
            # already be ready. The host then returns without advancing time.
            immediate = any(not finish[i] and not served[i] and cursor[i]%layers == 0 and at <= now
                            for i, at in enumerate(due))
            if not elapsed:
                require(immediate, "zero wait without an available token boundary")
                target = 0
            else:
                require(later, "wait without a pending arrival")
                target = min(later)
            if row:
                require(row <= arm["window"], "grace above configured ceiling")
                target = min(target, row*1000)
                slept[band] += 1
                wait_time += elapsed
            else:
                idle += elapsed
            require(elapsed == target, "different wait deadline")
            now += elapsed
        elif kind == 1:
            require(not jobs and not fresh and b == band and 1 <= count <= arm["width"], "bad read shape")
            # A consumer who arrives while a read runs may join it but may
            # never justify the original transfer, including any inner key.
            ready = {k for i in range(n) if not finish[i] and due[i] <= now and cursor[i]%layers == row
                     for rank, k in enumerate(group[i][cursor[i]]) if rank not in served[i]}
            require(set(range(a, a+count)) <= ready, "read outside the original ready set")
            fresh = {(row, k) for k in range(a, a+count)}
            keys[band] += count
            batches[band] += 1
            grouped[band] += int(count > 1)
            last[band] = count
            cost = price(profile, band, count)
            now += cost
            reads += cost
            if arm["adaptive"]:
                filtered += cost if profile in ("one-stripe", "rotating") else cost%3
        elif kind == 2:
            i = count
            require(i < n and not finish[i] and row == cursor[i] and due[i] <= now, "unready destination")
            require(a < top and a not in served[i] and group[i][row][a] == b, "wrong or repeated rank")
            if not served[i]:
                first = max(first, now-due[i])
            served[i].add(a)
            jobs.append((row%layers, b))
        elif kind == 3:
            require(count and jobs == [(row,a)]*count and b == int((row,a) in fresh), "wrong dispatch")
            require(b or not fresh, "cache hit inside a partly issued group")
            fresh.discard((row,a))
            jobs.clear()
            hits += int(not b)
            joins += count-1
            now += count*COMPUTE
            done += count
        else:
            i = count
            require(kind == 4 and not jobs and i < n and len(served[i]) == top and
                    row == cursor[i]+1 and not a and not b, "unfinished graph resumed")
            served[i].clear()
            cursor[i] = row
            if row == rows:
                finish[i] = now-start(i, layers, top)
            else:
                due[i] = now+after_row(i, row)
    require(done == total and all(finish) and not jobs and not fresh, "unfinished ranks or dispatch")
    return dict(ns=now, completed_ns=finish, first_ns=first, read_ns=reads, idle_ns=idle, wait_ns=wait_time,
                waits=slept, batches=batches, loads=keys, groups=grouped, last_width=last,
                filtered=filtered, hits=hits, shared_destinations=joins)


def replay(runtime, group, model, profile, name, *, ready=False):
    exe, env = runtime
    experts, layers, top, steps, _ = MODELS[model]
    n = len(group)
    arm = ORDERED[name]
    if ready:
        require(name == "adaptive", "immediate groups require feedback")
        arm = dict(arm, ready=True)
    packet = payload(group, layers, experts, (*PRICES[profile], GRAPH, 1), 0)
    magic = {"one-stripe": b"BRT5", "rotating": b"BRT6"}.get(profile, b"BRT4")
    args = [exe, "engine", "--model", "trace", "--lanes", n, "--ctx", 256, "--sync", "--slots", 8,
            "--read-span", arm["width"], "--window-us", arm["window"], "--cache-layout", "planes",
            "--timeout-ms", 3600000]
    if arm["adaptive"]:
        args.append("--adaptive-reads")
    if arm.get("deadline"):
        args.append("--deadline-order")
    if ready:
        args.append("--ready-groups")
    # Produce the entire expected byte stream before starting the executable.
    expected, counters = predict(group, layers, profile, arm)
    p = subprocess.run(list(map(str, args)), input=magic+packet[4:], capture_output=True, timeout=600,
                       env=env, cwd=exe.parent)
    lines = p.stderr.decode().splitlines()
    require(p.returncode == 0 and len(lines) >= 2 and lines[-1].startswith("BRT1 "), str(lines[-3:]))
    m = json.loads(lines[-2])
    h = dict(zip(FIELDS, map(int, lines[-1].split()[1:]), strict=True))
    options = SimpleNamespace(read_span=arm["width"], window_us=arm["window"], sweep_turns=0, lanes=n)
    validate(m, options, adaptive=arm["adaptive"], deadline=arm.get("deadline", False), ready=ready)
    compare_events(expected, p.stdout)
    for k, predicted in counters.items():
        require(m[k] == predicted, f"predicted {k} {predicted}, observed {m[k]}")
    t = timeline(p.stdout, group, layers, profile, arm)
    require(m["rank_outputs"] == n*top*steps*layers and m["completed"] == n and
            m["accepted_tokens"] == n*steps, "missing work")
    require(t["ns"] == m["elapsed_ns"] == h["elapsed_units"] and h["max_first_wait"] == t["first_ns"]
            and h["slowest_units"] == max(t["completed_ns"]) and h["sum_completion_units"] == sum(t["completed_ns"]),
            "clock or lane finish mismatch")
    require(sum(t["loads"]) == m["fetches"] and sum(t["batches"]) == m["read_batches"] and
            t["read_ns"] == m["read_ns"] and t["shared_destinations"] == m["additional_lanes"] and
            t["hits"] == m["hits"] and 3*m["read_batches"] == h["calls"] == m["pread_calls"],
            "different transfer totals")
    if arm["adaptive"]:
        require(sum(t["groups"]) == m["adaptive_grouped_reads"] and sum(t["waits"]) == m["adaptive_wait_calls"]
                and t["filtered"] == m["adaptive_filtered_ns"]+m["adaptive_recovered_ns"]
                and t["wait_ns"] == m["adaptive_wait_ns"]
                and not m["adaptive_late_wakes"],
                "controller wait or group totals")
    t.update(filtered=m["adaptive_filtered_ns"], recovered=m["adaptive_recovered_ns"],
             turns=m["owner_turns"], tight=m["tight_turns"], near=m["layer_turns"], records=len(p.stdout)//6)
    if ready:
        t.update(ready_groups=m["adaptive_ready_groups"], ready_keys=m["adaptive_ready_keys"])
    return dict(model=model, lanes=n, profile=profile, policy=name, events=sha(p.stdout), routes=sha(packet[24:]),
                gap=m["max_turn_gap"], final=m["adaptive_span"], peak=m["adaptive_peak_span"],
                increases=m["adaptive_increases"],
                decreases=m["adaptive_decreases"], **t)


def language():
    rows = json.loads(REFERENCE.read_text())["test"]["routes"]
    return [[tuple(x) for x in item["routes"][5:]] for item in rows[:16]]


def grid(ordered=False):
    for model, (_, _, _, _, maximum) in MODELS.items():
        for n in (1, 4, maximum):
            for profile in (PRICES if ordered else PROFILES):
                for arm in (ORDERED if ordered else ARMS):
                    yield model, n, profile, arm


def sources(folder):
    for name, (_, expected) in INPUTS.items():
        path = folder/name
        require(path.is_file() and digest(path) == expected, "missing pinned local trace, see docs/research.md")
    groups = {name:pack(streams, experts, layers) for name, experts, layers, streams in selections(folder)}
    groups["language"] = language()
    return groups


def smoke(runtime):
    group = language()
    for n in (1, 4, 16):
        for arm in ("fixed-1-100", "fixed-4-0", "deadline-2-100", "adaptive"):
            for profile in (PRICES if arm == "adaptive" else ("startup",)):
                row = replay(runtime, group[:n], "language", profile, arm)
                print(n, arm, profile, row["ns"], row["batches"], row["groups"], row["waits"], flush=True)


def fingerprints():
    fixed = json.loads(FIXED.read_text())
    out = {(r["model"], r["agents"]): r["route_sha256"] for r in fixed["runs"] if r["first"] == 0}
    for n in (1, 4, 16):
        out["language", n] = sha(bytes(k for seq in language()[:n] for row in seq for k in row))
    return out


def check_row(row, case, inputs, ordered=False, *, ready=False):
    model, n, profile, arm = case
    require([row[k] for k in ("model", "lanes", "profile", "policy")] == list(case), "wrong cohort order")
    require(row["routes"] == inputs[model, n] and len(bytes.fromhex(row["events"])) == 32, "unmatched ranks")
    width = ORDERED[arm]["width"]
    _, layers, top, steps, _ = MODELS[model]
    ranks = n*layers*top*steps
    fields = ("loads", "batches", "groups", "last_width", "waits")
    for k in fields:
        require(len(row[k]) == 5 and all(type(x) is int and x >= 0 for x in row[k]), "invalid band data")
    require(len(row["completed_ns"]) == n and min(row["completed_ns"]) > 0 and 0 < row["gap"] <= n,
            "missing completion or excessive service gap")
    require(max(t+start(i, layers, top) for i, t in enumerate(row["completed_ns"])) == row["ns"],
            "wrong final completion")
    require(all(type(row[k]) is int and 0 <= row[k] <= row["ns"] for k in
                ("read_ns", "first_ns", "idle_ns", "wait_ns", "filtered")), "invalid times")
    require(row["hits"] >= 0 and row["shared_destinations"] >= 0 and
            row["hits"] + sum(row["loads"]) + row["shared_destinations"] == ranks, "lost destination")
    time = 0
    for i, (loads, batches, groups, last, waits) in enumerate(zip(*(row[k] for k in fields), strict=True)):
        require(0 <= groups <= batches and batches+groups <= loads <= batches+(width-1)*groups and
                (1 <= last <= width if batches else last == 0), "impossible range count")
        time += batches*price(profile, i, 1) + (loads-batches)*(price(profile,i,2)-price(profile,i,1))
    require(time == row["read_ns"] and time + COMPUTE*ranks + row["idle_ns"] + row["wait_ns"] == row["ns"]
            and row["wait_ns"] <= 1000*ORDERED[arm]["window"]*sum(row["waits"]), "unbalanced clock")
    if ordered:
        require(all(type(row[k]) is int and row[k] >= 0 for k in
                    ("recovered", "near", "tight", "turns", "records")), "invalid owner data")
        require(0 < row["turns"] <= row["hits"]+sum(row["batches"]) and
                row["records"] >= ranks+n*layers*steps+row["hits"]+sum(row["loads"])+sum(row["batches"]),
                "lost turn or event")
        require(max(row["near"], row["tight"]) <= row["turns"] and
                (arm == "adaptive" or (row["near"] == row["turns"] if arm.startswith("deadline-") else
                 not (row["near"] or row["tight"]))), "incorrect ordering")
        require(row["recovered"] == 0 or (arm == "adaptive" and profile == "one-stripe"),
                "spurious recovery")
    if arm == "adaptive":
        require(row["final"] in (1, 2, 4) and row["peak"] in (1, 2, 4)
                and 1 <= row["final"] <= row["peak"] <= width
                and row["increases"] >= 0 and row["decreases"] >= 0
                and row["increases"]-row["decreases"] == {1:0, 2:1, 4:2}[row["final"]], "bad width history")
        # The last actual range in a band can exceed the stall vote only
        # through the immediate path. Even unlogged ranges must fit its totals.
        peak = row["peak"]
        extra = sum(row["loads"]) - sum(row["batches"])
        minimum = [max(0, last-peak, loads-batches-(peak-1)*groups)
                   for last, loads, batches, groups in zip(row["last_width"], row["loads"],
                                                           row["batches"], row["groups"], strict=True)]
        if ready:
            groups, keys = row["ready_groups"], row["ready_keys"]
            require(ordered and row["near"] == row["turns"] and
                    type(groups) is int and type(keys) is int and
                    sum(x > 0 for x in minimum) <= groups <= sum(row["groups"]) and
                    max(groups, sum(minimum)) <= keys <= min(extra, groups*(width-1)) and
                    (peak > 1 or (groups == sum(row["groups"]) and keys == extra)),
                    "immediate groups inconsistent")
        else:
            require(not any(minimum) and (peak > 1 or not extra), "transfer exceeded stall width")
        # Integer division may leave one or two nanoseconds in the last matrix.
        if profile in ("one-stripe", "rotating"):
            require(row["filtered"]+row.get("recovered", 0) == time and not sum(row["waits"]),
                    "wrong stripe accounting")
            if profile == "rotating" or not ordered:
                require(row["peak"] == 1 and (ready or not row.get("near")), "unconfirmed stall vote")
        else:
            require(row["filtered"] <= 2*sum(row["batches"]), "unexplained filter time")
    else:
        require(not any(row[k] for k in ("peak", "final", "increases", "decreases", "filtered")),
                "fixed mode used feedback")


def check(data):
    ordered = data["schema"] == 2
    prices = PRICES if ordered else PROFILES
    require(data["schema"] in (1, 2) and data["inputs"] == {k:v[1] for k,v in INPUTS.items()}
            and data["language"] == digest(REFERENCE) and data["profiles"] == {k:list(v) for k,v in prices.items()}
            and data["graph_us"] == GRAPH and data["rank_ns"] == COMPUTE, "changed workload or prices")
    require(all(len(bytes.fromhex(data[k])) == 32 for k in ("controller", "host", "runner")), "missing identity")
    inputs = fingerprints()
    if ordered:
        require(set(data["dependencies"]) == set(DEPENDENCIES) and
                all(len(bytes.fromhex(k)) == 32 for k in data["dependencies"].values()), "missing simulator")
    for row, case in zip(data["trials"], grid(ordered), strict=True):
        check_row(row, case, inputs, ordered)


def cells(rows, arms=ARMS):
    for j in range(0, len(rows), len(arms)):
        block = rows[j:j+len(arms)]
        feedback = block[-1]
        fixed = block[:-1]
        fast = min(fixed, key=lambda x: x["ns"])
        tail = min(fixed, key=lambda x: max(x["completed_ns"]))
        rate = 100*(fast["ns"]/feedback["ns"] - 1)
        improvement = 100*(1-max(feedback["completed_ns"])/max(tail["completed_ns"]))
        yield feedback, fast, tail, rate, improvement


def report(data):
    check(data)
    trials = data["trials"]
    if data["schema"] == 2:
        return ordered_report(trials)
    blocks = list(cells(trials))
    wins = sum(rate > 0 and gain >= 0 for *_, rate, gain in blocks)
    changes = sum(x["peak"] > 1 and x["final"] == 1 for x, *_ in blocks if x["profile"] != "one-stripe")
    targets = sum(r["hits"]+r["shared_destinations"]+sum(r["loads"]) for r in trials)
    def key(row):
        return row["policy"].removeprefix("fixed-").replace("-", " / ")
    lines = ["# Can feedback follow a changing transfer cost?", "",
             "**Recorded routes, synthetic time.** This CPU experiment runs the compiled Blood scheduler with a "
             "test host. No inference or storage device is timed. Use the [live measurements](../../docs/adaptive.md) "
             "for actual request times.", "",
             f"Across {len(trials)} controller runs, the host and an independent event reader accounted for "
             f"{targets:,} original rank destinations. In {wins} of {len(blocks)} comparisons, feedback finished "
             "the cohort sooner than the fastest fixed setting and matched or beat the best fixed slowest lane. "
             f"In {changes} of 18 cases with delays spread across three matrices it widened and ended at one. "
             "A single delayed matrix is a deliberate failure case for this policy. Its entire stall is excluded "
             "from voting and the controller stays at one, even when grouping would pay.", "",
             "The two fixed columns show width / grace in microseconds. Winners are chosen separately for "
             "cohort rate and the slowest lane. Positive percentages favor feedback. Ties choose the earliest "
             "setting in the grid. Cold groups count multi-key reads in each expensive band. Final waits count "
             "deliberate wait calls in the last inexpensive band. Gap is the largest observed number of owner "
             "turns between services for a parked request.", "",
             "| Model | Lanes | Price | Best rate | Best tail | Rate change | Slowest change | Cold groups | Final width | Final waits | Gap |",
             "| --- | ---: | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for x, fast, tail, rate, gain in blocks:
        lines.append(f"| {x['model']} | {x['lanes']} | {x['profile']} | {key(fast)} | {key(tail)} | "
                     f"{rate:+.2f}% | {gain:+.2f}% | {x['groups'][1]} / {x['groups'][3]} | "
                     f"{x['final']} | {x['waits'][-1]} | {x['gap']} |")
    return "\n".join([*lines, "", "[Every lane and band](feedback.json) · "
                      "[Protocol and limitations](../../docs/controller-replay.md#changes-at-equal-progress)", ""])


def ordered_report(trials):
    blocks = list(cells(trials, ORDERED))
    active = [x for x, *_ in blocks if x["profile"] != "rotating"]
    recurring = [x for x in active if x["profile"] == "one-stripe"]
    def resolved(row):
        return row["peak"] > 1 and row["final"] == 1
    def label(row):
        rule, width, grace = row["policy"].split("-")
        return f"{'layer' if rule == 'deadline' else 'cyclic'} {width} / {grace}"
    dest = sum(r["hits"]+r["shared_destinations"]+sum(r["loads"]) for r in trials)
    events = sum(r["records"] for r in trials)
    wins = sum(rate > 0 and tail >= 0 for *_, rate, tail in blocks)
    lines = ["# What did online feedback add beyond fixed ordering?", "",
             "**Recorded routes, simulated prices.** Before each launch, a separate Python model "
             "predicted the full sequence of waits, reads, original ranks, dispatches and releases. "
             f"All {events:,} events matched the compiled Blood executable byte for byte, across "
             f"{len(trials)} runs and {dest:,} rank destinations. This replay uses no weights or real I/O.", "",
             f"Feedback finished sooner than the fastest fixed policy and matched or improved the best "
             f"fixed maximum in **{wins} of {len(blocks)}** comparisons. Each comparison now includes "
             "eight cyclic and eight deadline-constrained fixed settings. The two winners are chosen "
             "independently. Each label gives order, width and grace in microseconds.", "",
             f"Width increased and returned to one in {sum(map(resolved, active))} of {len(active)} cases "
             f"with corroborated delays, including {sum(map(resolved, recurring))} of {len(recurring)} "
             "when the same matrix incurred the entire delay. Rotating the cost to a different matrix "
             "on every read never earned a wider read or a deliberate wait. This is a failure mode "
             "when the rotating delays represent real bottlenecks.", "",
             "Positive changes favor feedback. Cold groups count multi-key loads in each expensive band. "
             "Final waits count deliberate wait calls in the last inexpensive band. Gap is the largest "
             "observed number of owner turns between services for one parked request.", "",
             "| Model | Lanes | Price | Best rate | Best maximum | Rate change | Slowest change | Cold groups | Final width | Final waits | Gap |",
             "| --- | ---: | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for row, fast, tail, rate, change in blocks:
        lines.append(f"| {row['model']} | {row['lanes']} | {row['profile']} | {label(fast)} | {label(tail)} | "
                     f"{rate:+.2f}% | {change:+.2f}% | {row['groups'][1]} / {row['groups'][3]} | "
                     f"{row['final']} | {row['waits'][-1]} | {row['gap']} |")
    return "\n".join([*lines, "", "[All runs](feedback.json) · "
                      "[Controller and clocks](../../../docs/controller-replay.md#changes-at-equal-progress) · "
                      "[Original filtered controller](../FEEDBACK.md)", ""])


def run(o):
    output = o.out
    require(not output.is_symlink(), "choose a fresh private folder")
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    path, table = output/"feedback.json", output/"FEEDBACK.md"
    require(all(not p.exists() and not p.is_symlink() for p in (path, table)), "existing result, use --check")
    guard(output, o.reserve_gib, o.min_free_percent)
    groups = sources(o.routes)
    cases, inputs = list(grid(True)), fingerprints()
    def validate_one(i, row):
        require(i < len(cases), "extra trial")
        check_row(row, cases[i], inputs, True)
    with test_engine(o) as runtime:
        header = dict(schema=2, dependencies={k:digest(ROOT/"bench"/k) for k in DEPENDENCIES},
                      inputs={k:v[1] for k,v in INPUTS.items()}, language=digest(REFERENCE),
                      profiles={k:list(v) for k,v in PRICES.items()}, graph_us=GRAPH, rank_ns=COMPUTE,
                      controller=digest(runtime[0]), host=digest(ROOT/"bench/trace_host.cpp"), runner=digest(__file__))
        with checkpoint.resume(path, header, validate_one) as (rows, append):
            for index in range(len(rows), len(cases)):
                model, n, profile, name = cases[index]
                guard(output, o.reserve_gib, o.min_free_percent)
                row = replay(runtime, groups[model][:n], model, profile, name)
                validate_one(index, row)
                append(row)
                rows.append(row)
                if len(rows)%len(ORDERED) == 0:
                    print("Checked", len(rows), "of", len(cases), model, n, profile, flush=True)
    data = dict(header, trials=rows)
    text = report(data)
    with path.open("x") as f:
        json.dump(data, f, sort_keys=True, separators=(",", ":"))
        f.write("\n")
    with table.open("x") as f:
        f.write(text)
    require(report(json.loads(path.read_text())) == table.read_text() == text, "readback failed")
    checkpoint.finish(path, header, rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--check", type=Path)
    mode.add_argument("--out", type=Path)
    p.add_argument("--routes", type=Path, default=ROOT/".local/traces")
    p.add_argument("--binary", type=Path)
    p.add_argument("--cxx", default=os.environ.get("CXX", "c++"))
    p.add_argument("--reserve-gib", type=int, default=2)
    p.add_argument("--min-free-percent", type=int, default=16 if sys.platform == "darwin" else 0)
    o = p.parse_args()
    if not __debug__ or o.reserve_gib < 1 or not 0 <= o.min_free_percent <= 100 or (o.min_free_percent and sys.platform != "darwin"):
        p.error("keep assertions enabled and choose valid reserves")
    if o.check:
        doc = json.loads((o.check/"feedback.json").read_text())
        require(report(doc) == (o.check/"FEEDBACK.md").read_text(), "different feedback report")
        print("Verified", len(doc["trials"]), "recorded-route feedback trials")
    elif o.out:
        run(o)
    else:
        with test_engine(o) as runtime:
            smoke(runtime)


if __name__ == "__main__":
    main()
