"""Re-execute a counterfactual with the Blood scheduler and the symbolic test host.

A temporary copy of the program can switch settings at a particular turn
or wait. No test switch, data file or extra callback is installed in the
serving binary. Both ends are checked against the unmodified executable.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"bench"), str(ROOT/"tests")]
import decision
import ragged
import route_lab as lab
from blood_trace import compare_events, FIELDS, test_engine
from measure import guard
from policy_model import simulate
from read_audit import require


def replace(text, original, replacement):
    require(text.count(original) == 1, "source for the test driver changed")
    return text.replace(original, replacement)


def instrument(folder):
    """Add test arguments and one selector to isolated source. Keep issue and choose intact."""
    cfg = folder/"config.blood"
    text = replace(cfg.read_text(), "pub struct Config {", """pub struct Config {
    pub cut: u64 = 0
    pub single: bool = false
    pub fixed_near: bool = false
    pub fixed_span: u64 = 1
    pub fixed_window: u64 = 0""")
    cfg.write_text(replace(text, "        match opt {", """        match opt {
            "--cut" => c.cut = integer(v, 0, 100000000)?
            "--single" => c.single = integer(v, 0, 1)? == 1
            "--near" => c.fixed_near = integer(v, 0, 1)? == 1
            "--fixed-span" => c.fixed_span = integer(v, 1, 16)?
            "--fixed-window" => c.fixed_window = integer(v, 0, 10000)?"""))
    main = folder/"main.blood"
    text = replace(main.read_text(), "    let fault = false", """    let fault = false
    let decisions: u64 = 0""")
    # All replays use --sync. Keep observing the stall vote after the
    # selected turn, so the single intervention really returns to feedback.
    text = replace(text, "        let grace = if cfg.adaptive_reads { allowance(board.feedback, board.wait_cap_ns) } else { cfg.window_us * 1000 }",
                   """        let fixed = decisions == cfg.cut || (decisions > cfg.cut && !cfg.single)
        let policy = Config {
            adaptive_reads: !fixed, ready_groups: !fixed && cfg.ready_groups, pipeline: false,
            read_span: if fixed { cfg.fixed_span } else { cfg.read_span },
            drain_victims: fixed && cfg.fixed_span > 1
        }
        let grace = if fixed { cfg.fixed_window * 1000 } else { allowance(board.feedback, board.wait_cap_ns) }
        let saved_span = board.feedback.width
        // Use the same feasible set for every strict suffix. Width one
        // selects cyclic preference within that set. Restore it before issue.
        board.follow_stalls = if fixed { !cfg.fixed_near } else { !cfg.ready_groups }
        if fixed && !cfg.fixed_near { board.feedback.width = 1 }""")
    text = replace(text, "        if choose(board, store, selected, grace, running, share) is .Some(next) {",
                   """        let selection = choose(board, store, selected, grace, running, share)
        board.feedback.width = saved_span
        if selection is .Some(next) {
            decisions += 1""")
    text = replace(text, "(!cfg.adaptive_reads || !group_ready", "(fixed || !group_ready")
    text = replace(text, "                if !cfg.adaptive_reads {", "                if fixed {")
    text = replace(text, "if !issue(mut board, next, mut store, mut sessions, mut decoding, cfg)",
                   "if !issue(mut board, next, mut store, mut sessions, mut decoding, policy)")
    main.write_text(text)


@contextmanager
def driver(o):
    with test_engine(o) as production:
        exe, env = production
        parent = exe.parent
        folder = parent/"source"
        folder.mkdir()
        lib = folder/"lib"
        lib.mkdir()
        for f in sorted((ROOT/"src").glob("*.blood")):
            shutil.copyfile(f, folder/f.name)
        for f in (parent/"lib").iterdir():
            shutil.copyfile(f, lib/f.name)
        instrument(folder)
        compiler = o.blood.resolve(strict=True)
        target = parent/"switch-test"
        temp = dict(os.environ, TMPDIR=str(parent), HOME=str(parent), BLOOD_DB=str(parent/"db"))
        temp.pop("DYLD_LIBRARY_PATH", None)
        guard(parent, o.reserve_gib, o.min_free_percent)
        subprocess.run([compiler, "build", "convoy.main", "--release", "-o", target],
                       cwd=folder, env=temp, check=True, timeout=900)
        for name in ("schedule.blood", "loader.blood", "extents.blood", "adaptive.blood"):
            require((folder/name).read_bytes() == (ROOT/"src"/name).read_bytes(), "scheduler changed")
        yield production, (target, env)


def switch_flags(probe):
    fixed = probe.fixed
    return ["--cut", probe.cut, "--single", int(probe.once), "--near", int(fixed.get("deadline",False)),
            "--fixed-span", fixed["width"], "--fixed-window", fixed["window"]]


def invoke(runtime, group, plan, price, arm, sweep, probe=None):
    exe, env = runtime
    n = len(group)
    data = ragged.packet(group, plan["layers"], plan["experts"], price)
    log, m, costs = simulate(group, plan["layers"], price, arm, plan["slots"], record=True,
                             sweep=sweep, intervention=probe)
    args = [exe, "engine", "--model", "trace", "--lanes", n, "--ctx", 256, "--sync",
            "--slots", plan["slots"], "--window-us", arm["window"], "--read-span", arm["width"],
            "--sweep-turns", sweep, "--cache-layout", "planes", "--timeout-ms", 3600000]
    if arm["adaptive"]:
        args.append("--adaptive-reads")
    if arm.get("deadline"):
        args.append("--deadline-order")
    if arm.get("ready"):
        args.append("--ready-groups")
    if probe is not None:
        args.extend(switch_flags(probe))
    run = subprocess.run(list(map(str, args)), input=data, env=env, cwd=exe.parent,
                         capture_output=True, timeout=180)
    err = run.stderr.decode().splitlines()
    require(run.returncode == 0 and err and err[-1].startswith("BRT1 "), str(err[-3:]))
    compare_events(log, run.stdout)
    from decision_examples import reconstruct
    finished = reconstruct(run.stdout, group, plan["layers"], price)
    require(costs["completion"] == [finished[i]["clock_ns"]-finished[i]["arrival_ns"] if seq else 0
                                    for i,seq in enumerate(group)], "different individual completion")
    if probe is not None:
        require(probe.finished == finished, "different completion accounting")
    actual = json.loads(err[-2])
    observed = dict(zip(FIELDS, map(int, err[-1].split()[1:]), strict=True))
    require(observed["sum_completion_units"] == sum(costs["completion"]) and
            observed["slowest_units"] == max(costs["completion"]) and
            observed["elapsed_units"] == actual["elapsed_ns"], "completion time differs")
    for key in ("rank_outputs", "elapsed_ns", "max_turn_gap", "owner_turns", "hits", "dispatches",
                "fetches", "read_batches", "read_ns", "decode_shared_reads", "urgent_turns"):
        require(actual[key] == m[key], "unexpected "+key)
    require(actual["completed"] == n and actual["accepted_tokens"] == sum(map(len, group))//plan["layers"]
            and actual["max_turn_gap"] <= actual["turn_gap_limit"] == n+sweep, "service differs")
    return dict(events=hashlib.sha256(log).hexdigest(), count=len(log)//6, ranks=m["rank_outputs"],
                completion=costs["completion"], ns=m["elapsed_ns"], gap=m["max_turn_gap"])


def compare(o, production, instrumented, plan, wave, price, adaptive, fixed, sweep, branches):
    """Check every requested hybrid and both pure endpoints from the same routing packet."""
    n = len(wave)
    report = []
    a = decision.run(wave, plan, price, adaptive, sweep)
    steps = a["turns"] + a["wait_calls"]
    ends = {}
    for cut, arm in ((0, fixed), (steps, adaptive)):
        ends[cut] = invoke(production, wave, plan, price, arm, sweep)
        report.append(ends[cut])
    for cut, once in sorted(set([(0, False), (steps, False), *branches])):
        probe = decision.Intervention(fixed, cut, once=once)
        row = invoke(instrumented, wave, plan, price, adaptive, sweep, probe)
        if cut in ends and not once:
            require(row == ends[cut], "instrumented endpoint disagrees with production")
        require(0 < row["gap"] <= n+sweep, "overdue after a switch")
        report.append(row)
    guard(production[0].parent, o.reserve_gib, o.min_free_percent)
    return report


def exercise_prompts(o, production, instrumented):
    """Check all four loss explanations up to first output and completion."""
    from prompt_replay import check
    data = json.loads((ROOT/"results/graphs/deadline-feedback.json").read_text())
    plan = dict(layers=3,top_k=2,experts=8,slots=4,effective_span=4,lanes=8,ready_groups=True)
    rules = lab.settings(plan,100,0)
    requests = data["references"]["language"]
    waves = lab.decode_waves(requests,plan,32,include_prefill=True)
    result = lab.analyze(requests,plan,32,100,explain=True,include_prefill=True)
    primary = rules["adaptive"]
    events = ranks = runs = 0
    for metric, item in result["explanation"].items():
        require(item["status"] == "loss", "missing example")
        wave, price = waves[item["wave"]-1], item["profile"]
        fixed = rules[item["control"]]
        k = item["decision"]-1
        args = (wave,3,8,4,price)
        for name, rule in (("fixed",fixed), ("adaptive",primary)):
            e,r,_ = check(*args,rule,runtime=production)
            events += e
            ranks += r
            runs += 1
        for field, cut, once in (("fixed",0,False), ("adaptive",item["steps"],False),
                                 ("switch_here",k,False), ("switch_next",k+1,False),
                                 ("single_change",k,True)):
            probe = decision.Intervention(fixed,cut,watch=k,once=once)
            e,r,_ = check(*args,primary,runtime=instrumented,probe=probe)
            events += e
            ranks += r
            runs += 1
            index = (item["task"]-1)%8 if item["task"] else None
            timing = decision.ledger(probe,index,metric == "slowest_prefill_ns")
            elapsed = timing["clock_ns"] - (timing["arrival_ns"] if index is not None else 0)
            require(elapsed == item[field]["target_ns"], "selected task clock is inconsistent")
        guard(production[0].parent,o.reserve_gib,o.min_free_percent)
    print(f"Prompt decisions · {runs} compiled runs, {events:,} events and {ranks:,} rank destinations.",flush=True)


def exercise(o):
    from decision_examples import example_cases
    rng = random.Random(70291)
    runs = events = ranks = 0
    def add(data):
        nonlocal runs, events, ranks
        runs += len(data)
        events += sum(r["count"] for r in data)
        ranks += sum(r["ranks"] for r in data)
    with driver(o) as (production, instrumented):
        exercise_prompts(o, production, instrumented)
        for model, plan, arms, sweep, price, wave, lane, item, metric in example_cases():
            k = item["decision"]-1
            branches = [(cut,False) for cut,_ in item["tested_boundaries"]] + [(k,True)]
            require((k,False) in branches and (k+1,False) in branches, "missing adjacent cuts")
            add(compare(o, production, instrumented, plan, wave, price, arms["adaptive"],
                        arms[item["control"]], sweep, branches))
            print(model, plan["lanes"], price, metric,
                  item["decision"], "checked", runs, flush=True)
        for n in range(1,17):
            layers, experts, top = rng.randint(1,6), rng.randint(6,15), rng.randint(1,6)
            slots = rng.randint(2, min(8, experts))
            plan = dict(layers=layers, experts=experts, top_k=top, slots=slots, lanes=n)
            sweep = 4 if n%5 == 0 else 0
            wave = [[rng.sample(range(experts), top) for _ in range(layers*rng.randrange(int(i==0),5))]
                    for i in range(n)]
            price = list(lab.PROFILES)[n%5]
            primary = dict(adaptive=True, ready=bool(n%2), width=slots, window=100)
            fixed = dict(adaptive=False, width=rng.randint(1,slots), window=0 if n%3 else 100,
                         deadline=not sweep and bool(n%4))
            a = decision.run(wave, plan, price, primary, sweep)
            cut = rng.randrange(a["turns"]+a["wait_calls"])
            add(compare(o, production, instrumented, plan, wave, price, primary, fixed, sweep,
                        [(cut,True), (cut,False), (cut+1,False)]))
            if n%4 == 0:
                print(n, "lanes checked", runs, flush=True)
    print(f"{runs} compiled runs agreed on {events:,} events, {ranks:,} original ranks and every completion.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--binary", type=Path)
    p.add_argument("--blood", type=Path, default=ROOT/".local/toolchain/blood")
    p.add_argument("--cxx", default=os.environ.get("CXX", "c++"))
    p.add_argument("--reserve-gib", type=int, default=2)
    p.add_argument("--min-free-percent", type=int, default=16 if sys.platform=="darwin" else 0)
    options = p.parse_args()
    if not __debug__ or options.reserve_gib < 1 or not 0 <= options.min_free_percent <= 100:
        p.error("enable assertions and choose valid reserves")
    if sys.platform == "darwin":
        os.environ.setdefault("MACOSX_DEPLOYMENT_TARGET","15.0")
    elif options.min_free_percent:
        p.error("--min-free-percent requires Darwin")
    exercise(options)
