"""Matched, opt-in fixed-versus-adaptive comparison. Verify a JSON receipt offline."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
import hashlib
import json
import errno
from contextlib import contextmanager
from pathlib import Path
import platform
from itertools import chain
import random
import sys

import checkpoint
from doctor import (QUESTIONS, READ_COUNTERS, GAUGES, DEVICE, COOLDOWN, check_filter, check_order, check_ready, common, difference, invoke, service,
                    validate, wave)
from measure import guard
from policy_model import policies
from pressure import cache_mode, delta, identity, private_model, require

SCOPES = ("engine", "http")
SCORE = ("elapsed_ns", "p95_ns", "p99_ns", "slowest_ns")


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def prepare(o, plan):
    require(o.oracle.is_file(), "run make baseline to build the stock one-sequence reference")
    require(o.scratch.is_dir(), "choose existing scratch on the model volume")
    require(plan["effective_span"] >= 2, "need two slots and two adjacent experts for a grouping comparison")
    guard(o.scratch, o.reserve_gib, o.min_free_percent)
    if o.out:
        guard(o.out.parent, o.reserve_gib, o.min_free_percent)
    # A volume without copy-on-write can still measure natural cache
    # behavior. Never fall back to copying a potentially huge checkpoint.
    o.cache_method = "natural"
    if o.cache_control == "natural":
        return
    try:
        with private_model(o.model, o.scratch) as (_, stream):
            cache_mode(stream, True)
            cache_mode(stream, False)
    except OSError as err:
        if o.cache_control == "private" or err.errno not in (errno.EXDEV, errno.EOPNOTSUPP, errno.ENOTTY, errno.ENOSYS):
            raise
        print("Private reflink unavailable. Measuring natural cache behavior.", file=sys.stderr)
        return
    o.cache_method = "F_NOCACHE" if sys.platform == "darwin" else "FADV_DONTNEED"


@contextmanager
def model_handle(o):
    if o.cache_method == "natural":
        yield o.model, None
    else:
        with private_model(o.model, o.scratch) as (target, stream):
            cache_mode(stream, True)
            # Darwin duplicates the parent's open file description. Linux
            # hints apply to the private inode. No flag enters the server.
            yield ("/dev/fd/0" if sys.platform == "darwin" else target), stream


def requests(n, repeat, local_count=None):
    # Preserve the original four-wave sample for published comparisons.
    # A local workload visits every supplied task twice per cache condition.
    count = len(QUESTIONS) if local_count is None else local_count
    require(1 <= n <= count <= 16, "provide at least one task per lane")
    ids = list(range(count))
    random.Random(82107+repeat).shuffle(ids)
    if local_count is not None:
        return [ids[i:i+n] for i in range(0, count, n)]*4
    a, b = ids[:n], (ids[n:]+ids[:n])[:n]
    return [a, b, a, b]


def order_for(config, repeat):
    count = len(config["accepted"]) if "local_chats" in config else None
    return requests(config["lanes"], repeat, count)


def schedule(settings):
    arms = policies(settings["width"], settings["window_us"], settings.get("deadline_grid", False),
                    settings.get("ready_groups", False), settings.get("progress_order", False))
    for repeat in range(settings["repeats"]):
        cases = [(s, a) for s in SCOPES for a in arms]
        random.Random(32191+repeat).shuffle(cases)
        for scope, name in cases:
            yield repeat, scope, name, arms[name]


def phase(m, samples, duration, account):
    require(m["completed"] == len(samples) and m["accepted_tokens"] == sum(x["tokens"] for x in samples),
            "phase completion counts do not match")
    return dict(metrics=m, samples=samples, elapsed_ns=duration, cgroup=account)


def engine(o, tasks, rows, plan, cap, arm, order):
    # The engine takes an entire finite inbox at startup. Report one
    # complete mixed run under ordinary caching, separately from phased HTTP.
    cmd = common(o, "engine", o.model, **arm)
    ids = sum(order, [])
    lines = [json.dumps(tasks[i].body(o.tokens, False)) for i in ids]
    before = cap.sample()
    observed, m = invoke(cmd, lines, cap=cap)
    validate(m, o, adaptive=arm["adaptive"], deadline=arm.get("deadline", False),
             ready=arm.get("ready", False), progress=arm.get("progress", False))
    samples = []
    for task, item in zip(ids, observed, strict=True):
        require(all(item[k] == rows[task][k] for k in ("response", "eval_count", "prompt_eval_count", "done_reason")),
                f"direct reply {task+1} changed")
        samples.append(dict(task=task, tokens=item["eval_count"], first_ns=item["prompt_eval_duration"],
                            elapsed_ns=item["total_duration"]))
    return [phase(difference(None, m), samples, m["elapsed_ns"], delta(before, cap.sample()))]


def http(o, tasks, rows, plan, cap, arm, order):
    phases = []
    with model_handle(o) as (model, stream):
        cmd = common(o, "serve", model, **arm)
        with service(cmd, o.lanes, stream) as (channels, control, child), ThreadPoolExecutor(o.lanes) as pool:
            before = control.json("/metrics")
            require(before["completed"] == before["fetches"] == 0, "server was not fresh")
            for index, ids in enumerate(order):
                if stream:
                    cache_mode(stream, index < len(order)//2)
                counters = cap.sample(child.pid)
                samples = wave(pool, channels, tasks, rows, ids, o.tokens)
                after = control.json("/metrics")
                validate(after, o, adaptive=arm["adaptive"], deadline=arm.get("deadline", False),
                         ready=arm.get("ready", False), progress=arm.get("progress", False))
                require(after["started_ns"] == before["started_ns"], "service restarted")
                m = difference(before, after)
                phases.append(phase(m, samples, max(x["elapsed_ns"] for x in samples),
                                    delta(counters, cap.sample(child.pid))))
                before = after
    return phases


def settings(o, rows, plan, tasks):
    extra = {}
    if plan.get("progress_order"):
        extra["progress_order"] = True
    if "deadline_order" in plan:
        extra["deadline_grid"] = plan["deadline_order"]
    if "ready_groups" in plan:
        extra["ready_groups"] = plan["ready_groups"]
    digest = fingerprint(QUESTIONS)
    if o.prompts:
        extra["local_chats"] = [t.chat for t in tasks]
        digest = fingerprint([t.body(o.tokens, True) for t in tasks])
    lib = o.binary.resolve().parent/"lib"/("libconvoy_native." + ("dylib" if sys.platform == "darwin" else "so"))
    return dict(lanes=o.lanes, width=plan["effective_span"], window_us=o.window_us, slots=plan["slots"],
                ctx=o.ctx, batch=o.batch, sweep_turns=o.sweep_turns, sync=o.sync, layout=o.cache_layout,
                repeats=o.repeats, tokens=o.tokens, accepted=[len(r["token_ids"]) for r in rows],
                ranks=[sum(map(len, r["routes"])) for r in rows],
                route_digest=fingerprint([{k: r[k] for k in ("layers", "routes", "token_ids")} for r in rows]),
                tasks_digest=digest, **extra, model=sha(o.model), model_bytes=o.model.stat().st_size,
                system=platform.system(), arch=platform.machine(), release=platform.release(), controller=sha(o.binary),
                harness={name:sha(Path(__file__).with_name(name+".py")) for name in
                         ("doctor", "pressure", "readstudy", "wire", "measure", "read_audit", "checkpoint", "cache_bound",
                          "policy_model", "sweep_replay", "route_lab")},
                native=sha(lib), oracle=sha(o.oracle), cache_method=o.cache_method)


def check_phase(p, config, ids, arm, scope, before, cap):
    m, samples = p["metrics"], p["samples"]
    check_filter(m, arm["adaptive"])
    if "deadline_grid" in config:
        require(m.get("progress_order", False) is arm.get("progress", False), "wrong progress rule")
        expected = arm.get("deadline", False) or arm.get("progress", False) or (arm["adaptive"] and config["deadline_grid"])
        check_order(m, arm["adaptive"], expected)
    else:
        require("deadline_order" not in m, "unexpected order in an older grid")
    if "ready_groups" in config:
        check_ready(m, arm.get("ready", False))
    else:
        require("ready_groups" not in m, "unexpected grouping counters in an older grid")
    if before is not None:
        require((COOLDOWN in m) == (COOLDOWN in before), "feedback instrumentation changed")
    require([x["task"] for x in samples] == ids, "wrong task order")
    require(all(x["tokens"] == config["accepted"][x["task"]] and 0 < x["first_ns"] <= x["elapsed_ns"]
                for x in samples), "timing or accepted length changed")
    require(m["completed"] == len(ids) and m["accepted_tokens"] == sum(x["tokens"] for x in samples)
            and m["rank_outputs"] == sum(config["ranks"][i] for i in ids), "workload drift")
    require(m["peak_rss_bytes"] > 0 and all(type(m[k]) is int and m[k] >= 0 for k in (*READ_COUNTERS, *GAUGES))
            and all(m[k] is None or type(m[k]) is int and m[k] >= 0 for k in DEVICE), "invalid resource counters")
    require(0 < m["max_turn_gap"] <= m["turn_gap_limit"] == config["lanes"]+config["sweep_turns"],
            "service bound exceeded")
    require(m["read_batches"] + m["merged_fetches"] == m["fetches"] <= m["read_batches"]*arm["width"]
            and m["hits"]+m["fetches"] == m["dispatches"] <= m["rank_outputs"]
            and m["decode_shared_reads"] <= m["fetches"], "inconsistent loads")
    require(p["elapsed_ns"] >= max(x["elapsed_ns"] for x in samples) and
            (scope == "engine" or p["elapsed_ns"] == max(x["elapsed_ns"] for x in samples)),
            "incorrect phase clock")
    if arm["adaptive"]:
        require(1 <= m["adaptive_span"] <= m["adaptive_peak_span"] <= arm["width"]
                and m["adaptive_grace_ns"] <= 1000*arm["window"]
                and m["adaptive_stall_ns"]+m["overlapped_read_ns"] == m["read_ns"]
                and m["adaptive_stall_ns"] <= m["adaptive_active_ns"]
                and m["adaptive_overlapped_groups"] <= m["adaptive_grouped_reads"] <= m["merged_fetches"],
                "incorrect feedback counters")
    else:
        require(not any(m[k] for k in m if k.startswith("adaptive_") or k == "overlapped_read_ns"),
                "unexpected feedback in fixed control")
    if before:
        require(all(before[k] <= m[k] for k in ("adaptive_peak_span", "max_turn_gap", "peak_rss_bytes")),
                "service high water mark decreased")
    c = p["cgroup"]
    require((c is None) == (cap["memory_max"] is None), "missing memory accounting")
    if c is not None:
        require(c["limit_events"] >= 0 and all(c[k] is None or c[k] >= 0 for k in ("peak", "rios", "rbytes")),
                "invalid memory counters")
        if cap["required"]:
            require(c["peak"] is not None and c["peak"] > 0, "missing cgroup high water mark")


def verify_trials(config, trials, cap):
    count = len(config["accepted"])
    if "progress_order" in config:
        require(config["progress_order"] is True and config.get("deadline_grid"), "invalid progress comparison")
    if "deadline_grid" in config:
        require(config["deadline_grid"] is (config["sweep_turns"] == 0), "incomplete deadline comparison")
    if "ready_groups" in config:
        require(type(config["ready_groups"]) is bool and "deadline_grid" in config, "invalid ready groups selection")
    if "local_chats" in config:
        chats = config["local_chats"]
        key = config["tasks_digest"]
        require(isinstance(chats, list) and len(chats) == count and all(type(v) is bool for v in chats)
                and isinstance(key, str) and len(key) == 64 and all(c in "0123456789abcdef" for c in key)
                and key != fingerprint(QUESTIONS), "invalid local workload identity")
    else:
        require(count == len(QUESTIONS) and config["tasks_digest"] == fingerprint(QUESTIONS),
                "different built-in workload")
    require(1 <= config["lanes"] <= count <= 16 and count >= 2 and
            2 <= config["width"] <= min(16, config["slots"]) and 1 <= config["repeats"] <= 16
            and len(config["ranks"]) == count
            and all(0 <= x <= config["tokens"] for x in config["accepted"])
            and all(x > 0 for x in config["ranks"]), "bad study settings")
    require(cap["enforced"] == (cap["memory_max"] is not None and cap["swap_off"]), "invalid hard cap claim")
    if cap["required"]:
        require(cap["enforced"] and config["model_bytes"] > cap["memory_max"], "invalid out-of-core claim")
    for row, case in zip(trials, schedule(config), strict=True):
        verify_one(config, row, case, cap)


def verify_one(config, row, case, cap):
    rep, scope, name, arm = case
    require([row[k] for k in ("repeat", "scope", "policy")] == [rep, scope, name], "missing or reordered trial")
    order = order_for(config, rep)
    expected = order if scope == "http" else [sum(order, [])]
    previous = None
    for p, ids in zip(row["phases"], expected, strict=True):
        check_phase(p, config, ids, arm, scope, previous, cap)
        previous = p["metrics"]


def percentile(samples, p):
    values = sorted(samples)
    return values[(len(values)*p+99)//100-1]


def statistics(rows):
    phases = [p for r in rows for p in r["phases"]]
    m = [p["metrics"] for p in phases]
    elapsed = sum(p["elapsed_ns"] for p in phases)
    values = [x for p in phases for x in p["samples"]]
    completion = [x["elapsed_ns"] for x in values]
    tasks, tokens = len(values), sum(x["tokens"] for x in values)

    def rate(key):
        return (sum(s[key] for s in m) / tokens if tokens and all(s[key] is not None for s in m) else None)

    return dict(tasks=tasks, accepted_tokens=tokens, elapsed_ns=elapsed, tasks_per_hour=tasks*3_600_000_000_000/elapsed,
                p95_ns=percentile(completion, 95), p99_ns=percentile(completion, 99), slowest_ns=max(completion),
                p95_first_ns=percentile([x["first_ns"] for x in values], 95),
                peak_rss_bytes=max(s["peak_rss_bytes"] for s in m), drive_reads_per_token=rate("device_read_ops"),
                process_read_bytes_per_token=rate("process_disk_read_bytes"), expert_loads_per_token=rate("fetches"),
                read_batches_per_token=rate("read_batches"), merged=sum(s["merged_fetches"] for s in m),
                waits=sum(s["adaptive_wait_calls"] for s in m), max_gap=max(s["max_turn_gap"] for s in m))


def distinguish(phases):
    """Demand actual I/O contrast on the same task order, independent of the hint."""
    def reads(p):
        return p["metrics"]["process_disk_read_bytes"]
    half = len(phases)//2
    cold = [reads(p) for p in phases[:half]]
    warm = [reads(p) for p in phases[half:]]
    return (None not in cold+warm and sum(cold) > 0 and sum(cold) >= 2*sum(warm))


def scores(rows, arm_names):
    by = {k: statistics([r for r in rows if r["policy"] == k]) for k in arm_names}
    require(len({(s["tasks"], s["accepted_tokens"]) for s in by.values()}) == 1, "unmatched traffic")
    fixed = [k for k in by if k not in ("adaptive", "stall-only")]
    best = {metric: min(fixed, key=lambda k: by[k][metric]) for metric in SCORE}
    change = {}
    for metric, name in best.items():
        target = by["adaptive"][metric]
        control = by[name][metric]
        change[metric] = float(Fraction(control-target, target if metric == "elapsed_ns" else control)*100)
    return by, best, change


def matched_tail(data, control):
    """Compare the same request in the same wave to the throughput winner."""
    def ordered(name):
        rows = sorted((r for r in data if r["policy"] == name), key=lambda r: r["repeat"])
        return list(chain.from_iterable(p["samples"] for r in rows for p in r["phases"]))
    ratios = []
    for target, fixed in zip(ordered("adaptive"), ordered(control), strict=True):
        require(target["task"] == fixed["task"], "mismatched latency pair")
        ratios.append(Fraction(target["elapsed_ns"], fixed["elapsed_ns"]))
    return dict(pairs=len(ratios), slower=sum(x > 1 for x in ratios),
                p95_ratio=float(percentile(ratios, 95)), worst_ratio=float(max(ratios)))


def paired_requests(study, scope):
    """Pair by block and submission point, never by return or duration order."""
    config = study["settings"]
    rows = [r for r in study["trials"] if r["scope"] == scope]
    name = study["summary"]["results"][scope]["best_fixed"]["elapsed_ns"]
    endpoints = config.get("local_chats", [bool(i % 2) for i in range(len(QUESTIONS))])
    for block in range(config["repeats"]):
        cells = {r["policy"]: r for r in rows if r["repeat"] == block}
        def samples(arm):
            return (v for p in cells[arm]["phases"] for v in p["samples"])
        order = order_for(config, block)
        positions = ((wave, pos, task) for wave, group in enumerate(order, 1)
                     for pos, task in enumerate(group, 1))
        for (wave, pos, task), a, b in zip(positions, samples("adaptive"), samples(name), strict=True):
            require(a["task"] == b["task"] == task and a["tokens"] == b["tokens"], "wrong latency pair")
            source = "chat" if endpoints[task] else "generate"
            reduced = scope == "http" and config["cache_method"] != "natural" and wave <= len(order)//2
            yield dict(scope=scope, lanes=config["lanes"], block=block+1, wave=wave, position=pos, task=task+1,
                       source=source, reduced_cache_requested=reduced, fixed=name, tokens=a["tokens"],
                       adaptive_first_ns=a["first_ns"], fixed_first_ns=b["first_ns"],
                       adaptive_ns=a["elapsed_ns"], fixed_ns=b["elapsed_ns"],
                       extra_ns=a["elapsed_ns"]-b["elapsed_ns"])


def tail_detail(study, scope):
    pairs = list(paired_requests(study, scope))
    tail = max(pairs, key=lambda p: p["adaptive_ns"])
    delay = max(pairs, key=lambda p: p["extra_ns"])
    message = (f"Slowest adaptive request was task {tail['task']} in block {tail['block']}, "
               f"wave {tail['wave']}. It took {tail['adaptive_ns']/1e6:,.2f} ms "
               f"versus {tail['fixed_ns']/1e6:,.2f} ms with {tail['fixed']}.")
    if delay["extra_ns"] > 0:
        message += (f" The largest added delay was {delay['extra_ns']/1e6:,.2f} ms for task {delay['task']} "
                    f"in block {delay['block']}, wave {delay['wave']}.")
    return message


def following(phases):
    slow, warm = phases[:len(phases)//2], phases[-1]["metrics"]
    return (any(p["metrics"]["adaptive_slow_windows"] and p["metrics"]["adaptive_grouped_reads"]
                for p in slow) and warm["adaptive_wait_calls"] == 0 and warm["adaptive_span"] == 1
            and warm["adaptive_fast_windows"] > 0)


def analyze(config, trials, cap):
    verify_trials(config, trials, cap)
    names = policies(config["width"], config["window_us"], config.get("deadline_grid", False),
                     config.get("ready_groups", False), config.get("progress_order", False))
    result = {}
    for scope in SCOPES:
        data = [r for r in trials if r["scope"] == scope]
        stats, best, changes = scores(data, names)
        leave_one_out = []
        if config["repeats"] > 1:
            for omit in range(config["repeats"]):
                leave_one_out.append(scores([r for r in data if r["repeat"] != omit], names)[2])
        stable = (config["repeats"] >= 4 and
                  all(x["elapsed_ns"] > 0 and min(x[k] for k in SCORE[1:]) >= 0
                      for x in [changes, *leave_one_out]))
        result[scope] = dict(arms=stats, best_fixed=best, advantage_pct=changes,
                             omit_each_block_pct=leave_one_out, stable_gain=stable,
                             matched_to_rate_winner=matched_tail(data, best["elapsed_ns"]))
    servers = [r for r in trials if r["scope"] == "http"]
    matched = sum(distinguish(r["phases"]) for r in servers)
    changed = sum(any(p["metrics"]["adaptive_increases"] for p in r["phases"]) and
                  any(p["metrics"]["adaptive_decreases"] for p in r["phases"])
                  for r in servers if r["policy"] == "adaptive")
    exercised = sum(any(p["cgroup"] and p["cgroup"]["limit_events"] for p in r["phases"]) for r in servers)
    responsive = sum(following(r["phases"]) for r in servers if r["policy"] == "adaptive")
    return dict(results=result, servers=len(servers), observed_io_contrast=matched, reversed_width=changed,
                cold_groups_warm_no_wait=responsive,
                cap_exercised=exercised, default="fixed",
                passes_numeric_checks=bool(cap["required"] and config["cache_method"] == "FADV_DONTNEED"
                                          and matched == exercised == len(servers) and
                                          changed == responsive == config["repeats"] and result["http"]["stable_gain"]))


def journal(output, config, cap, cases):
    def verify(i, row):
        require(i < len(cases), "extra partial trial")
        verify_one(config, row, cases[i], cap)
    return checkpoint.resume(output, dict(config=config, cap=cap), verify)


def finish_journal(output, doc):
    data = doc["comparison"]
    checkpoint.finish(output, dict(config=data["settings"], cap=doc["cap"]), data["trials"])


def study(o, tasks, rows, plan, cap):
    config = settings(o, rows, plan, tasks)
    frozen = identity(o.model)
    cases = list(schedule(config))
    with journal(o.out, config, cap.summary(), cases) as (trials, append):
        for j in range(len(trials), len(cases)):
            repeat, scope, name, arm = cases[j]
            guard(o.scratch, o.reserve_gib, o.min_free_percent)
            if o.out:
                guard(o.out.parent, o.reserve_gib, o.min_free_percent)
            require(identity(o.model) == frozen, "model replaced during the comparison")
            print(f"Checking {j+1}/{len(cases)}  {scope}  {name}", file=sys.stderr, flush=True)
            run = http if scope == "http" else engine
            phases = run(o, tasks, rows, plan, cap, arm, order_for(config, repeat))
            row = dict(repeat=repeat, scope=scope, policy=name, phases=phases)
            verify_one(config, row, cases[j], cap.summary())
            append(row)
            trials.append(row)
    require(settings(o, rows, plan, tasks) == config, "runtime or model bytes changed during the comparison")
    return dict(settings=config, trials=trials, summary=analyze(config, trials, cap.summary()))


def describe_comparison(study):
    summary = study["summary"]
    lines = [f"Cache method {study['settings']['cache_method']}."]
    for scope, record in summary["results"].items():
        values = record["arms"]["adaptive"]
        pct = record["advantage_pct"]
        lines.append(f"{scope.upper()}  {values['tasks_per_hour']:,.0f} tasks/h  ·  "
                     f"p95 {values['p95_ns']/1e6:.2f} ms  ·  slowest {values['slowest_ns']/1e6:.2f} ms")
        lines.append(f"Against the best tested fixed setting for each measure, throughput "
                     f"{pct['elapsed_ns']:+.1f}%, p95 improvement {pct['p95_ns']:+.1f}%, "
                     f"slowest improvement {pct['slowest_ns']:+.1f}%.")
        if "stall-only" in record["arms"]:
            original = record["arms"]["stall-only"]
            lines.append(f"Compared with feedback alone, throughput "
                         f"{100*(original['elapsed_ns']/values['elapsed_ns']-1):+.1f}%, slowest improvement "
                         f"{100*(1-values['slowest_ns']/original['slowest_ns']):+.1f}%.")
        pair = record["matched_to_rate_winner"]
        lines.append(tail_detail(study, scope))
        lines.append(f"{pair['slower']} of {pair['pairs']} matched requests took longer than with "
                     f"{record['best_fixed']['elapsed_ns']}. Worst latency ratio {pair['worst_ratio']:.2f}×.")
    lines.append(f"Observed at least twice the process read bytes in the first half on "
                 f"{summary['observed_io_contrast']} of {summary['servers']} servers.")
    lines.append(f"Width moved both ways in {summary['reversed_width']} of {study['settings']['repeats']} adaptive runs.")
    if not summary["passes_numeric_checks"]:
        lines.append("Insufficient evidence to promote adaptive reads.")
    else:
        lines.append("Numerical checks passed. Verify the pretrained model provenance before drawing conclusions.")
    return lines


def check(doc):
    require(doc["schema"] == 1 and doc["audit"]["checked_ranks"] > 0 and
            doc["audit"]["oracle"] == "stock llama.cpp", "missing independent audit")
    a = doc["audit"]
    w = a["sharing"]
    require(0 <= w["diverged"] <= w["shared"] == a["metrics"]["decode_shared_reads"] and
            0 <= w["different_ranks"] <= w["diverged"] and 0 <= w["different_steps"] <= w["diverged"] and
            w["extra_decode_consumers"] >= w["shared"] and 0 <= w["largest_group"] <= doc["plan"]["lanes"],
            "invalid evidence for divergent consumers")
    config = doc["comparison"]["settings"]
    chats = config.get("local_chats")
    task_count = len(config["accepted"])
    require(a["tasks"] == doc["http"]["streams"] == task_count and
            a["token_ids"] == doc["http"]["metrics"]["accepted_tokens"] and
            a["observed_ranks"] == a["checked_ranks"] == doc["http"]["metrics"]["rank_outputs"],
            "incomplete live check")
    c = doc["comparison"]
    for group in ("audit", "http"):
        require(doc[group]["metrics"].get("progress_order", False) is config.get("progress_order", False),
                "pilot progress rule differs from timed study")
    require(config.get("progress_order", False) is doc["plan"].get("progress_order", False) and
            config.get("deadline_grid") is doc["plan"].get("deadline_order") and
            config.get("ready_groups") is doc["plan"].get("ready_groups"), "policy grid changed")
    require(config["model_bytes"] == doc["plan"]["file_bytes"] and config["lanes"] == doc["plan"]["lanes"]
            and config["width"] == doc["plan"]["effective_span"] and config["slots"] == doc["plan"]["slots"]
            and sum(config["accepted"]) == doc["audit"]["token_ids"]
            and sum(config["ranks"]) == doc["audit"]["checked_ranks"], "audit and workload disagree")
    require(c["summary"] == analyze(config, c["trials"], doc["cap"]), "changed study summary")
    work = doc["work"]
    expected = sum(map(len, order_for(config, 0)))
    require(doc["http"]["chat"] == (sum(chats) if chats is not None else len(QUESTIONS)//2)
            and work["reference_tasks"] == task_count and work["pilot_tasks"] == task_count*2
            and work["trials"] == len(c["trials"]) and work["comparison_tasks"] == expected*len(c["trials"]),
            "comparison and planned work differ")
    return describe_comparison(c)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("receipt", type=Path)
    for line in check(json.loads(p.parse_args().receipt.read_text())):
        print(line)
