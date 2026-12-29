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
from doctor import (QUESTIONS, READ_COUNTERS, GAUGES, DEVICE, common, difference, invoke, service,
                    validate, wave)
from measure import guard
from pressure import cache_mode, delta, identity, private_model, require

SCOPES = ("engine", "http")
SCORE = ("elapsed_ns", "p95_ns", "p99_ns", "slowest_ns")
COLD = (True, True, False, False)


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


def policies(width, window):
    arms = {}
    for w in range(1, width+1):
        for g in sorted({0, window}):
            arms[f"fixed-{w}-{g}"] = dict(adaptive=False, width=w, window=g)
    arms["adaptive"] = dict(adaptive=True, width=width, window=window)
    return arms


def requests(n, repeat):
    # Unrelated tasks, varied lengths, two endpoints. Repeat the *identical*
    # ordered pair of waves after the cache policy changes.
    ids = list(range(len(QUESTIONS)))
    random.Random(82107+repeat).shuffle(ids)
    a, b = ids[:n], (ids[n:]+ids[:n])[:n]
    return [a, b, a, b]


def schedule(settings):
    arms = policies(settings["width"], settings["window_us"])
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
    validate(m, o, adaptive=arm["adaptive"])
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
            for cold, ids in zip(COLD, order, strict=True):
                if stream:
                    cache_mode(stream, cold)
                counters = cap.sample(child.pid)
                samples = wave(pool, channels, tasks, rows, ids, o.tokens)
                after = control.json("/metrics")
                validate(after, o, adaptive=arm["adaptive"])
                require(after["started_ns"] == before["started_ns"], "service restarted")
                m = difference(before, after)
                phases.append(phase(m, samples, max(x["elapsed_ns"] for x in samples),
                                    delta(counters, cap.sample(child.pid))))
                before = after
    return phases


def settings(o, rows, plan):
    lib = o.binary.resolve().parent/"lib"/("libconvoy_native." + ("dylib" if sys.platform == "darwin" else "so"))
    return dict(lanes=o.lanes, width=plan["effective_span"], window_us=o.window_us, slots=plan["slots"],
                ctx=o.ctx, batch=o.batch, sweep_turns=o.sweep_turns, sync=o.sync, layout=o.cache_layout,
                repeats=o.repeats, tokens=o.tokens, accepted=[len(r["token_ids"]) for r in rows],
                ranks=[sum(map(len, r["routes"])) for r in rows],
                route_digest=fingerprint([{k: r[k] for k in ("layers", "routes", "token_ids")} for r in rows]),
                tasks_digest=fingerprint(QUESTIONS), model=sha(o.model), model_bytes=o.model.stat().st_size,
                system=platform.system(), arch=platform.machine(), release=platform.release(), controller=sha(o.binary),
                harness={name:sha(Path(__file__).with_name(name+".py")) for name in
                         ("doctor", "pressure", "readstudy", "wire", "measure", "read_audit", "checkpoint", "cache_bound")},
                native=sha(lib), oracle=sha(o.oracle), cache_method=o.cache_method)


def check_phase(p, config, ids, arm, scope, before, cap):
    m, samples = p["metrics"], p["samples"]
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
    require(config["tasks_digest"] == fingerprint(QUESTIONS) and 1 <= config["lanes"] <= 16 and
            2 <= config["width"] <= min(16, config["slots"]) and 1 <= config["repeats"] <= 16
            and len(config["ranks"]) == len(config["accepted"]) == len(QUESTIONS)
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
    order = requests(config["lanes"], rep)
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
    cold = [reads(p) for p in phases[:2]]
    warm = [reads(p) for p in phases[2:]]
    return (None not in cold+warm and sum(cold) > 0 and sum(cold) >= 2*sum(warm))


def scores(rows, arm_names):
    by = {k: statistics([r for r in rows if r["policy"] == k]) for k in arm_names}
    require(len({(s["tasks"], s["accepted_tokens"]) for s in by.values()}) == 1, "unmatched traffic")
    fixed = [k for k in by if k != "adaptive"]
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


def following(phases):
    slow, warm = phases[:2], phases[-1]["metrics"]
    return (any(p["metrics"]["adaptive_slow_windows"] and p["metrics"]["adaptive_grouped_reads"]
                for p in slow) and warm["adaptive_wait_calls"] == 0 and warm["adaptive_span"] == 1
            and warm["adaptive_fast_windows"] > 0)


def analyze(config, trials, cap):
    verify_trials(config, trials, cap)
    names = policies(config["width"], config["window_us"])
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
    config = settings(o, rows, plan)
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
            phases = run(o, tasks, rows, plan, cap, arm, requests(o.lanes, repeat))
            row = dict(repeat=repeat, scope=scope, policy=name, phases=phases)
            verify_one(config, row, cases[j], cap.summary())
            append(row)
            trials.append(row)
    require(settings(o, rows, plan) == config, "runtime or model bytes changed during the comparison")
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
        pair = record["matched_to_rate_winner"]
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
    require(a["tasks"] == doc["http"]["streams"] == len(QUESTIONS) and
            a["token_ids"] == doc["http"]["metrics"]["accepted_tokens"] and
            a["observed_ranks"] == a["checked_ranks"] == doc["http"]["metrics"]["rank_outputs"],
            "incomplete live check")
    c = doc["comparison"]
    config = c["settings"]
    require(config["model_bytes"] == doc["plan"]["file_bytes"] and config["lanes"] == doc["plan"]["lanes"]
            and config["width"] == doc["plan"]["effective_span"] and config["slots"] == doc["plan"]["slots"]
            and sum(config["accepted"]) == doc["audit"]["token_ids"]
            and sum(config["ranks"]) == doc["audit"]["checked_ranks"], "audit and workload disagree")
    require(c["summary"] == analyze(config, c["trials"], doc["cap"]), "changed study summary")
    return describe_comparison(c)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("receipt", type=Path)
    for line in check(json.loads(p.parse_args().receipt.read_text())):
        print(line)
