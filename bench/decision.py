"""Isolate one scheduling decision that contributes to a simulated loss.

Compare all-adaptive with all-fixed by moving their boundary one decision
at a time. Bisect the signed difference without assuming monotone costs.
Always retest the selected action as a single change on the adaptive path.
"""
from __future__ import annotations

from fractions import Fraction

from policy_model import simulate
from read_audit import require


class Intervention:
    """Counts intentional waits and owner turns. Never observes the next route."""

    def __init__(self, fixed, cut, *, watch=None, once=False):
        self.fixed, self.cut = fixed, cut
        self.watch, self.once = watch, once
        self.steps = 0
        self.state = self.before = self.action = None
        self.finished = {}
        self.prefilled = {}

    def choose(self, primary):
        index = self.steps
        self.steps += 1
        self.watching = index == self.watch
        if index == self.cut or (index > self.cut and not self.once):
            return self.fixed
        return primary

    def complete(self, lane, now, arrival, ranks, loads, batches, read_ns, wait_ns, idle_ns, *, first=False):
        # All clock terms start at wave launch, including work before a
        # late arrival. That arrival offset cancels in the paired difference.
        clocks = self.prefilled if first else self.finished
        require(lane not in clocks and now == read_ns+wait_ns+idle_ns+5000*ranks,
                "completion clock changed")
        clocks[lane] = dict(arrival_ns=arrival, clock_ns=now, ranks=ranks,
                                   loads=loads, batches=batches, read_ns=read_ns, compute_ns=5000*ranks,
                                   wait_ns=wait_ns, idle_ns=idle_ns)

    def snapshot(self, now, done, turn, cursor, pivot, board, cache, feedback,
                 pos, due, sample, finish, eof, batches, waits, pinned):
        queued = [r for r in board if r.mask]
        self.before = dict(time_ns=now, ranks=done, turns=turn, ready_lanes=len(queued),
                           oldest_ns=max(now-r.since for r in queued),
                           max_age_turns=max(turn-r.last for r in queued),
                           stall_width=feedback.width)
        # Keep the full state only long enough to check equal prefixes.
        # No selected key, cache address or ordered route goes into the receipt.
        self.state = (tuple(self.before.values()), cursor, pivot, eof, batches, waits, pinned,
                      tuple(pos), tuple(due), tuple(sample), tuple(finish), tuple(cache),
                      tuple((r.layer, r.last, r.since, r.started, tuple(r.mask.items())) for r in board),
                      feedback.previous, feedback.grace, feedback.latest, tuple(feedback.window))


def bisect_loss(steps, fixed_ns, adaptive_ns, value):
    """Return k with H(k+1) > H(k). H(k) runs exactly k adaptive choices first."""
    require(steps > 0 and adaptive_ns > fixed_ns, "expected a positive loss")
    lo, hi, left, right = 0, steps, fixed_ns, adaptive_ns
    points = [[lo, left], [hi, right]]
    while hi-lo > 1:
        mid = (lo+hi)//2
        current = value(mid)
        points.append([mid, current])
        # Signed contributions telescope. Even if one is negative, their
        # sum stays positive, so at least one child has a positive loss.
        if current-left >= right-current:
            hi, right = mid, current
        else:
            lo, left = mid, current
    require(right > left, "lost the positive interval")
    return lo, left, right, points


def run(wave, plan, profile, arm, sweep, probe=None):
    _, m, t = simulate(wave, plan["layers"], profile, arm, plan["slots"],
                       sweep=sweep, intervention=probe)
    return dict(elapsed_ns=m["elapsed_ns"], completion=t["completion"], loads=m["fetches"],
                first_output=t.get("first_output"),
                batches=m["read_batches"], turns=m["owner_turns"], gap=m["max_turn_gap"],
                wait_calls=m["adaptive_wait_calls"] if arm["adaptive"] else 0,
                read_ns=m["read_ns"], idle_ns=t["idle_ns"], wait_ns=t["wait_ns"])


def ledger(branch, lane, first=False):
    if lane is not None:
        return (branch.prefilled if first else branch.finished)[lane]
    return max(branch.finished.values(), key=lambda item: item["clock_ns"])


def account(before, after, saving, lane, first=False):
    """Signed work changes up to completion. A positive time is time saved."""
    x, y = ledger(before, lane, first), ledger(after, lane, first)
    require(lane is None or x["arrival_ns"] == y["arrival_ns"], "different target arrival")
    diff = {k: x[k]-y[k] for k in ("read_ns", "compute_ns", "wait_ns", "idle_ns", "loads", "batches", "ranks")}
    require(sum(diff[k] for k in ("read_ns", "compute_ns", "wait_ns", "idle_ns")) ==
            x["clock_ns"]-y["clock_ns"] == saving, "unbalanced time difference")
    return diff


def summarize(row, lane, first=False):
    times = row["first_output"] if first else row["completion"]
    return dict(elapsed_ns=row["elapsed_ns"], slowest_ns=max(row["completion"]),
                target_ns=times[lane] if lane is not None else row["elapsed_ns"],
                batches=row["batches"], loads=row["loads"], gap=row["gap"],
                read_ns=row["read_ns"], idle_ns=row["idle_ns"], wait_ns=row["wait_ns"])


def impact(original, changed, offsets, field="completion"):
    """Recompute the impact including everyone outside the edited wave."""
    times = [(offset+i+1, before, after)
             for a, b, offset in zip(original, changed, offsets, strict=True)
             for i, (before, after) in enumerate(zip(a[field], b[field], strict=True))
             if before or after]
    require(all(before > 0 and after > 0 for _, before, after in times), "changed task coverage")
    slowest = max(times, key=lambda t: t[2])
    delayed = max(times, key=lambda t: t[2]-t[1])
    summary = dict(slowest_ns=slowest[2], slowest_task=slowest[0],
                improved=sum(x > y for _, x, y in times), delayed=sum(x < y for _, x, y in times),
                largest_delay_ns=max(0, delayed[2]-delayed[1]),
                delayed_task=delayed[0] if delayed[2] > delayed[1] else None)
    if field == "completion":
        summary["elapsed_ns"] = sum(row["elapsed_ns"] for row in changed)
        if changed[0]["first_output"] is not None:
            summary["prefill"] = impact(original, changed, offsets, "first_output")
    return summary


def isolate(wave, plan, profile, adaptive, fixed, sweep, lane, a, f, *, first=False):
    """Witness a loss in one wave. For a tail loss, keep the same task throughout."""
    def shortened(row):
        return summarize(row, lane, first)

    def replay(cut, watch=None, once=False):
        branch = Intervention(fixed, cut, watch=watch, once=once)
        row = run(wave, plan, profile, adaptive, sweep, branch)
        return row, branch

    steps = a["turns"]+a["wait_calls"]
    start, end = shortened(f), shortened(a)
    base, _ = replay(0)
    original, endpoint = replay(steps)
    for observed, expected in ((base, f), (original, a)):
        require(shortened(observed) == shortened(expected) and
                observed["completion"] == expected["completion"] and
                observed["first_output"] == expected["first_output"], "different replay endpoints")
    k, low, high, points = bisect_loss(steps, start["target_ns"], end["target_ns"],
                                      lambda i: shortened(replay(i)[0])["target_ns"])
    earlier, x = replay(k, k)
    following, y = replay(k+1, k)
    edited, z = replay(k, k, once=True)
    switch, later, single = map(shortened, (earlier, following, edited))
    require(x.state is not None and x.state == y.state == z.state and x.action == z.action and
            x.action != y.action and switch["target_ns"] == low and later["target_ns"] == high,
            "branch changed the common prefix or the chosen action")
    saving = end["target_ns"]-single["target_ns"]
    return dict(decision=k+1, steps=steps, before=x.before, adaptive_action=y.action, fixed_action=x.action,
                adaptive=end, fixed=start, switch_here=switch, switch_next=later, single_change=single,
                boundary_loss_ns=high-low, isolated_saving_ns=saving,
                boundary_delta=account(y, x, high-low, lane, first),
                isolated_delta=account(endpoint, z, saving, lane, first), tested_boundaries=points), edited


def explain(result, groups, offsets, plan, arms, sweep):
    """Inspect slow workloads, late requests and a loss hidden by aggregation."""
    cache = {}
    def costs(price, policy):
        key = price, policy
        if key not in cache:
            trials = [run(wave, plan, price, arms[policy], sweep) for wave in groups]
            gross = result["costs"][price][policy]
            require(sum(q["elapsed_ns"] for q in trials) == gross["elapsed_ns"] and
                    max(max(q["completion"]) for q in trials) == gross["slowest_ns"],
                    "unmatched objective")
            if "slowest_prefill_ns" in gross:
                require(max(max(q["first_output"]) for q in trials) == gross["slowest_prefill_ns"],
                        "unmatched prefill time")
            cache[key] = trials
        return cache[key]

    def inspect(profile, name, index, lane, first=False):
        a, f = costs(profile, "adaptive"), costs(profile, name)
        point, edited = isolate(groups[index], plan, profile, arms["adaptive"], arms[name], sweep,
                                lane, a[index], f[index], first=first)
        changed = a.copy()
        changed[index] = edited
        return dict(status="loss", profile=profile, control=name, impact=impact(a, changed, offsets),
                    wave=offsets[index]//plan["lanes"]+1,
                    task=None if lane is None else offsets[index]+lane+1, **point)

    findings = {}
    for metric in next(iter(result["winners"].values())):
        def ratio(price):
            winner = result["winners"][price][metric]
            values = result["costs"][price]
            return Fraction(values["adaptive"][metric], values[winner][metric])
        profile = max(result["costs"], key=ratio)
        if ratio(profile) <= 1:
            findings[metric] = dict(status="no_loss")
            continue
        name = result["winners"][profile][metric]
        a, f = costs(profile, "adaptive"), costs(profile, name)
        first = metric == "slowest_prefill_ns"
        if metric == "elapsed_ns":
            index = max(range(len(a)), key=lambda i: a[i]["elapsed_ns"]-f[i]["elapsed_ns"])
            lane = None
        else:
            field = "first_output" if first else "completion"
            index = max(range(len(a)), key=lambda i: max(a[i][field]))
            times = a[index][field]
            lane = times.index(max(times))
        findings[metric] = inspect(profile, name, index, lane, first)

    # The maximum may change identity. Also compare like for like with
    # one fixed rule, chosen for the whole grid, even if the maxima improve.
    name = result["fixed"]
    def pairs():
        for price in result["costs"]:
            for i, (a, f) in enumerate(zip(costs(price, "adaptive"), costs(price, name), strict=True)):
                for j, (x, y) in enumerate(zip(a["completion"], f["completion"], strict=True)):
                    if x or y:
                        require(x and y, "task coverage differs")
                        yield x-y, price, i, j
    delay, profile, index, lane = max(pairs(), key=lambda x: x[0])
    slow = findings["slowest_ns"]
    if (delay > 0 and slow.get("control") == name and slow["profile"] == profile and
            slow["task"] == offsets[index]+lane+1):
        findings["paired_ns"] = slow
    elif delay > 0:
        findings["paired_ns"] = inspect(profile, name, index, lane)
    else:
        findings["paired_ns"] = dict(status="no_loss")
    return findings


def action(a):
    if a["kind"] == "wait":
        return f"wait up to {a['limit_us']} μs"
    stage = f" during {a['stage']}" if "stage" in a else ""
    if a["kind"] == "hit":
        return f"serve a hit for lane {a['lane']}{stage}"
    count = a["width"]
    noun = "expert" if count == 1 else "experts"
    mode = " with eviction checks" if a["drain"] else ""
    anchor = f" (chosen key at position {a['anchor_offset']+1})" if count > 1 else ""
    return f"read {count} {noun}{anchor} for lane {a['lane']}{mode}{stage}"


def describe(findings, prices, labels):
    titles = {"elapsed_ns": "Total", "slowest_ns": "Slowest", "slowest_prefill_ns": "Last prefill",
              "paired_ns": "Largest added delay vs the fixed candidate"}
    lines = ["", "Which simulated decision cost time?"]
    groups = {}
    for metric, item in findings.items():
        if item["status"] == "no_loss":
            if metric == "paired_ns":
                lines.append("No individual replayed task lost time against the fixed candidate.")
            else:
                lines.append(f"{titles[metric]} matched or beat the best fixed time at every tested price.")
            continue
        key = (item["profile"], item["wave"], item["decision"], item["control"])
        groups.setdefault(key, []).append((metric, item))

    for (profile, wave, choice, control), matches in groups.items():
        item = matches[0][1]
        before, after = item["before"], item["impact"]
        lines.extend([f"{prices[profile]} · wave {wave} · decision {choice} of {item['steps']}",
                      f"  {before['ready_lanes']} ready, oldest queued for {before['oldest_ns']/1000:,.3f} μs. "
                      f"Stall-based width {before['stall_width']}.",
                      f"  Feedback would {action(item['adaptive_action'])}.",
                      f"  {labels(control)} would {action(item['fixed_action'])}."])
        effects = {}
        for metric, observation in matches:
            target = observation["task"]
            focus = titles[metric] + (f" (task {target})" if target is not None else "")
            delay = observation["adaptive"]["target_ns"]-observation["fixed"]["target_ns"]
            savings = observation["isolated_delta"]
            key = (delay, observation["boundary_loss_ns"], observation["isolated_saving_ns"],
                   tuple(savings[k] for k in ("read_ns", "compute_ns", "wait_ns", "idle_ns")))
            effects.setdefault(key, []).append(focus)
        for (delay, boundary, saving, delta), names in effects.items():
            lines.append(f"  {' · '.join(names)} took {delay/1000:,.3f} μs longer than with {labels(control)}.")
            lines.append(f"  Switching here instead of one choice later saved {boundary/1000:,.3f} μs.")
            change = "saved" if saving > 0 else "added"
            effect = f"{change} {abs(saving)/1000:,.3f} μs" if saving else "made no difference"
            lines.append(f"  Changing only this choice {effect}.")
            terms = [f"{label} {value/1000:+,.3f}" for label, value in
                     zip(("reads","compute","waits","idle"), delta, strict=True)]
            lines.append("  Time saved through completion in μs · " + " · ".join(terms))
        if after["delayed"]:
            noun = "task was" if after["delayed"] == 1 else "tasks were"
            lines.append(f"  {after['delayed']} {noun} slower. Task {after['delayed_task']} lost the most "
                         f"at {after['largest_delay_ns']/1000:,.3f} μs.")
        else:
            lines.append("  No task finished later with the single change.")
        if "prefill" in after:
            pre = after["prefill"]
            lines.append(f"  Prompt completion · {pre['improved']} earlier · {pre['delayed']} later.")
    if groups:
        lines.append("Each decision starts from the same queue and cache. Times use the replay clock only.")
    return lines
