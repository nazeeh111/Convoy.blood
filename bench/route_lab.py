"""Compare schedules on recorded expert choices with no further model reads.

Use the bundled public routes with ./convoy replay or probe a local checkpoint
with ./convoy doctor --model MODEL.gguf --replay. No measured latency or SSD
claim follows from these synthetic clocks.
"""
from __future__ import annotations

import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import sys

from policy_model import policies, simulate, PromptTrace
from read_audit import check_routes, prefill_rows, require

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = "23d06e74a424743e5efbcc497f3cb36c2af5700baeeb52302f849b5ea77b0c5a"
PROFILES = {"warm": "Warm throughout", "startup": "Cost per read",
            "payload": "Cost per expert", "one-stripe": "One slow matrix", "rotating": "Rotating delay"}
METRICS = ("elapsed_ns", "slowest_ns")


def settings(plan, window, sweep):
    width, slots = plan["effective_span"], plan["slots"]
    require(1 <= width <= min(16, slots, plan["experts"]) and 1 <= plan["lanes"] <= 16 and
            0 <= window <= 10000 and 0 <= sweep <= 4096, "invalid replay configuration")
    return policies(width, window, not sweep, plan.get("ready_groups", False), plan.get("progress_order", False))


def workload(plan, window, sweep):
    count = len(settings(plan, window, sweep))
    return dict(profiles=len(PROFILES), policies=count, comparisons=count*len(PROFILES))


def decode_waves(rows, plan, batch, *, offsets=None, include_prefill=False):
    """Keep uneven tails and original lane positions. Prompt work is optional."""
    depth, n = plan["layers"], plan["lanes"]
    require(1 <= n <= 16 and 1 <= len(rows) <= 16, "invalid number of tasks or lanes")
    groups = []
    for start in range(0, len(rows), n):
        group = [[] for _ in range(n)]
        for lane, row in enumerate(rows[start:start+n]):
            check_routes(row, batch, depth, plan["experts"], plan["top_k"])
            first = prefill_rows(row["prompt_eval_count"], batch, depth)
            group[lane] = (PromptTrace(row["routes"], row["layers"], plan["top_k"], first)
                           if include_prefill else row["routes"][first:])
        if any(group):
            groups.append(group)
            if offsets is not None:
                offsets.append(start)
    return groups


def evaluate(groups, plan, profile, arm, sweep):
    elapsed = stalls = waits = idle = loads = batches = grouped = shared = hits = 0
    slowest = max_gap = ranks = first = mixed = prompt = consumers = 0
    for wave in groups:
        _, m, times = simulate(wave, plan["layers"], profile, arm, plan["slots"], sweep=sweep)
        elapsed += m["elapsed_ns"]
        slowest = max(slowest, max(times["completion"]))
        stalls += m["read_ns"]
        waits += times["wait_ns"]
        idle += times["idle_ns"]
        loads += m["fetches"]
        hits += m["hits"]
        batches += m["read_batches"]
        grouped += times["groups"]
        shared += m["decode_shared_reads"]
        if "first_output" in times:
            first = max(first, max(times["first_output"]))
            mixed += times["mixed"]
            consumers += times["all_shared"]
            prompt += times["prompt_shared"]
        ranks += m["rank_outputs"]
        max_gap = max(max_gap, m["max_turn_gap"])
    require(stalls+waits+idle+5000*ranks == elapsed and 0 < max_gap <= plan["lanes"]+sweep,
            "time or service bound differs")
    require(batches+grouped <= loads <= batches+(arm["width"]-1)*grouped and
            0 <= shared <= loads and hits+loads+shared <= ranks, "replay lost work")
    result = dict(elapsed_ns=elapsed, slowest_ns=slowest, read_ns=stalls, wait_ns=waits, idle_ns=idle,
                  loads=loads, batches=batches, grouped=grouped, shared_loads=shared, hits=hits, gap=max_gap)
    if first:
        require(first <= slowest and max(mixed, prompt, shared) <= consumers <= min(loads, mixed+prompt+shared)
                and hits+loads+consumers <= ranks, "invalid cross-request accounting")
        result.update(slowest_prefill_ns=first, all_shared_loads=consumers,
                      prefill_shared_loads=prompt, mixed_loads=mixed)
    return result


def score(grid, arms):
    """Smallest worst time ratio over two objectives and all price profiles."""
    fixed = [name for name in arms if name not in ("adaptive", "stall-only")]
    worst = {name: Fraction(0) for name in arms}
    winners, witness = {}, {}
    for profile in PROFILES:
        values = grid[profile]
        require(values.keys() == arms.keys(), "incomplete pricing comparison")
        winners[profile] = {}
        for metric in METRICS:
            winner = min(fixed, key=lambda name: values[name][metric])
            winners[profile][metric] = winner
            base = values[winner][metric]
            require(base > 0, "no completed work")
            for name in arms:
                value = values[name][metric]
                require(value > 0, "invalid completion time")
                ratio = Fraction(value, base)
                if ratio > worst[name]:
                    worst[name] = ratio
                    witness[name] = dict(profile=profile, metric=metric, fixed=winner)
    robust = min(fixed, key=lambda name: worst[name])
    return dict(winners=winners, fixed=robust, worst_extra_pct={k:float((v-1)*100) for k,v in worst.items()},
                limiting_case={k:witness[k] for k in (robust, "adaptive")})


def analyze(rows, plan, batch, window, sweep=0, *, explain=False, include_prefill=False, plan_only=False, bounds=None):
    offsets = []
    groups = decode_waves(rows, plan, batch, offsets=offsets, include_prefill=include_prefill)
    return compare(groups, offsets, len(rows), plan, window, sweep, explain, include_prefill, plan_only, bounds)


def selections(source, lanes, slots, width, window, sweep=0, *, ready=False, progress=False,
               explain=False, include_prefill=False, plan_only=False, bounds=None):
    """Run each externally observed position once. Do not synthesize a terminal token."""
    tasks, shape = source
    require(1 <= lanes <= 16 and 1 <= len(tasks) <= 16, "invalid number of lanes or tasks")
    if include_prefill:
        require(all(task.prefill for task in tasks), "include prompt positions for every request or omit --include-prefill")
    plan = dict(shape, lanes=lanes, slots=min(slots,shape["layers"]*shape["experts"]),
                effective_span=min(shape["experts"],width,slots), ready_groups=ready, progress_order=progress)
    groups, offsets = [], []
    for start in range(0,len(tasks),lanes):
        wave = [t if include_prefill else t.routes[t.prefill:] for t in tasks[start:start+lanes]]
        if any(wave):
            groups.append(wave + [[] for _ in range(lanes-len(wave))])
            offsets.append(start)
    result = compare(groups,offsets,len(tasks),plan,window,sweep,explain,include_prefill,plan_only,bounds)
    result["geometry"] = shape
    return result


def compare(groups, offsets, tasks, plan, window, sweep, explain, include_prefill, plan_only, bounds):
    arms = settings(plan, window, sweep)
    tokens = sum(len(seq)-(seq.prefill if include_prefill else 0)
                 for group in groups for seq in group if seq)//plan["layers"]
    common = dict(schema=1, clock="synthetic", scope="decode", waves=len(groups),
                  tasks=tasks, active=sum(bool(seq) for group in groups for seq in group),
                  decoder_steps=tokens, ranks=tokens*plan["layers"]*plan["top_k"],
                  lanes=plan["lanes"], slots=plan["slots"], width=plan["effective_span"],
                  grace_us=window, sweep_turns=sweep, ready_groups=plan.get("ready_groups", False))
    if plan.get("progress_order"):
        common["progress_order"] = True
    if include_prefill:
        prefill = sum(sum(len(x) for x in seq.routes[:seq.prefill]) for group in groups for seq in group if seq)
        common.update(scope="prefill+decode", decode_ranks=common["ranks"], prefill_ranks=prefill,
                      ranks=common["ranks"]+prefill)
    if not groups:
        return dict(common, status="empty")
    if plan_only:
        work = workload(plan, window, sweep)
        work.update(grid_ranks=common["ranks"]*work["comparisons"], explain=explain)
        if bounds:
            from headroom import dimensions
            work["bounds"] = dimensions(groups,plan,bounds)
        return dict(common, status="plan", work=work)
    if bounds:
        import headroom
        require(common["ranks"] <= headroom.MAX_RANKS, "load bounds support up to 1,048,576 selected ranks")
    grid = {p:{name:evaluate(groups, plan, p, arm, sweep) for name, arm in arms.items()} for p in PROFILES}
    result = dict(common, status="ok", costs=grid, **score(grid, arms))
    if include_prefill:
        # Preserve the original two-objective fixed candidate for a fair
        # comparison across scopes. Identify the prefill winner separately.
        fixed = [k for k, a in arms.items() if not a["adaptive"]]
        for price, values in grid.items():
            result["winners"][price]["slowest_prefill_ns"] = min(fixed, key=lambda k: values[k]["slowest_prefill_ns"])
    if bounds:
        headroom.attach(result,groups,plan,bounds,offsets)
    if explain:
        import decision
        result["explanation"] = decision.explain(result, groups, offsets, plan, arms, sweep)
    return result


def label(policy, sweep):
    rule, width, grace = policy.split("-")
    name = "sweep" if sweep else {"deadline":"layer", "progress":"progress", "fixed":"cyclic"}[rule]
    return f"{name} {width}/{grace}"


def describe(result):
    if result["status"] == "empty":
        return ["No decoder rows to replay. Include prompt work with --include-prefill or use a longer continuation."]
    def count(field, noun):
        return f"{result[field]} {noun}" + ("" if result[field] == 1 else "s")

    if result["status"] == "plan":
        w = result["work"]
        lines = [f"Validated {count('tasks','request')} across {count('waves','nonempty wave')}. "
                f"{result['ranks']:,} ranks per comparison.",
                f"{w['policies']} policies × {w['profiles']} prices = {w['comparisons']} comparisons. "
                f"{w['grid_ranks']:,} rank destinations in the grid.",
                "Additional decision replays depend on the observed losses." if w["explain"]
                else "No additional decision replays requested.",
                "No policy simulations or model reads performed."]
        if "bounds" in w:
            b=w["bounds"]
            lines.append(f"Load bounds can check up to {b['planned_pairs']:,} of {b['pairs']:,} pairs "
                         f"using {b['evaluator']}. The complete pair grid has {b['states']:,} cells.")
        return lines

    lines = ["CPU replay of decoder routes with synthetic time and a cold start per wave.",
             f"{result['active']} of {count('tasks','task')} contributed {result['ranks']:,} selected ranks. "
             f"{count('waves','wave')}, {count('slots','slot')} and {count('lanes','lane')}.",
             "Each fixed label gives order, width and wait ceiling in μs. Lower times are better.",
             "Price                 Best total      Best slowest   Feedback time vs best fixed",
             "                                                        Total   Slowest"]
    if result.get("progress_order"):
        lines.insert(2, "Feedback favors the least advanced eligible request. Fixed controls include this order.")
    if result.get("ready_groups"):
        lines.insert(2, "Feedback can immediately group selected keys for lanes already on the same layer.")
    if result["scope"] == "prefill+decode":
        lines[0] = "CPU replay of prompt and decoder routes with synthetic time and a cold start per wave."
        lines.insert(2, f"{result['prefill_ranks']:,} prompt ranks and {result['decode_ranks']:,} decoder ranks. "
                        "A repeat within one request cannot count as sharing.")
    for profile, title in PROFILES.items():
        winners = result["winners"][profile]
        values = result["costs"][profile]
        names = [label(winners[k], result["sweep_turns"]) for k in METRICS]
        delta = [100*(values["adaptive"][k]/values[winners[k]][k]-1) for k in METRICS]
        lines.append(f"{title:<21} {names[0]:<15} {names[1]:<15} {delta[0]:+7.1f}% {delta[1]:+7.1f}%")
    robust = result["fixed"]
    row = result["limiting_case"]["adaptive"]
    metric = "total time" if row["metric"] == "elapsed_ns" else "slowest request"
    best = result["worst_extra_pct"]
    rule, width, grace = robust.split("-")
    extra = (f" --{rule}-order" if rule in ("deadline","progress") else "") + (
        f" --sweep-turns {result['sweep_turns']}" if result["sweep_turns"] else "")
    lines.extend([f"Smallest worst fixed overhead {best[robust]:.1f}% across both times and all five prices.",
                  f"Fixed candidate to benchmark  --read-span {width} --window-us {grace}{extra}",
                  f"Worst feedback difference {best['adaptive']:+.1f}% for {metric} "
                  f"under {PROFILES[row['profile']].lower()}.",
                  "Only a live comparison can test throughput, memory pressure and physical reads."])
    if result["scope"] == "prefill+decode":
        lines.extend(["", "Feedback · distinct requests served on one fresh load",
                      "Price                 Any pair   Two prompts   Two decoders   Mixed   Last prefill μs   vs fixed"])
        for profile, title in PROFILES.items():
            v = result["costs"][profile]["adaptive"]
            winner = result["winners"][profile]["slowest_prefill_ns"]
            fixed = result["costs"][profile][winner]["slowest_prefill_ns"]
            diff = 100*(v["slowest_prefill_ns"]/fixed-1)
            lines.append(f"{title:<21} {v['all_shared_loads']:>8,} {v['prefill_shared_loads']:>13,} "
                         f"{v['shared_loads']:>14,} {v['mixed_loads']:>7,} {v['slowest_prefill_ns']/1000:>16,.1f} {diff:>+9.1f}%")
        lines.append("Pair types can overlap. Last prefill is the longest time to finish prompt ranks.")
    if "load_bound" in result:
        import headroom
        lines.extend(headroom.describe(result["load_bound"],PROFILES))
    if "explanation" in result:
        import decision
        lines.extend(decision.describe(result["explanation"], PROFILES,
                                       lambda k: label(k, result["sweep_turns"])))
    return lines


def archived(source, lanes, slots, width, window, sweep=0, *, ready=False, progress=False, explain=False, include_prefill=False, plan_only=False, bounds=None):
    rows, shape, batch = source
    plan = dict(shape, lanes=lanes, slots=min(slots,shape["layers"]*shape["experts"]),
                effective_span=min(shape["experts"], width, slots), ready_groups=ready, progress_order=progress)
    result = analyze(rows, plan, batch, window, sweep, explain=explain, include_prefill=include_prefill, plan_only=plan_only, bounds=bounds)
    result["geometry"] = shape
    return result


def example(name, lanes, slots, width, window, sweep=0, root=ROOT, ready=False, progress=False, explain=False, include_prefill=False, plan_only=False, bounds=None):
    if name == "capacity":
        from audit_log import capacity
        return archived(capacity(root), lanes, slots, width, window, sweep, ready=ready, progress=progress, explain=explain,
                        include_prefill=include_prefill, plan_only=plan_only, bounds=bounds)
    path = root/"results/graphs/deadline-feedback.json"
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == SAMPLE, "the public example changed")
    rows = json.loads(raw)["references"][name]
    plan = dict(layers=3, experts=8, top_k=2, lanes=lanes, slots=min(24, slots),
                effective_span=min(8, width, slots), ready_groups=ready, progress_order=progress)
    return analyze(rows, plan, 32, window, sweep, explain=explain, include_prefill=include_prefill, plan_only=plan_only, bounds=bounds)


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if any(arg == "--model" or arg.startswith("--model=") for arg in argv):
        from doctor import main as diagnose
        return diagnose(["--replay", *argv])
    p = argparse.ArgumentParser(prog="./convoy replay", description=__doc__)
    source = p.add_mutually_exclusive_group()
    source.add_argument("--example", choices=["language", "cues", "capacity"], default="language")
    source.add_argument("--audit-log", type=Path,
                        help="Convoy engine --audit JSONL, or - for stdin. Requires --experts.")
    source.add_argument("--selections", type=Path, help="local JSON Lines of selected expert IDs or - for stdin")
    source.add_argument("--archive", choices=("olmoe","granite"),
                        help="first four decoder inputs per lane from an existing local route archive")
    p.add_argument("--trace-dir", type=Path, help="local directory for --archive, defaults to .local/traces in the checkout")
    p.add_argument("--chunk", type=int, help="prompt positions per callback in --selections, default 64")
    p.add_argument("--experts", type=int, help="actual experts per layer in an engine audit")
    p.add_argument("--lanes", type=int, help="1–16, defaults to eight or the smaller task count")
    p.add_argument("--slots", type=int, default=4)
    p.add_argument("--read-span", type=int, default=4)
    p.add_argument("--window-us", type=int, default=100)
    p.add_argument("--sweep-turns", type=int, default=0)
    p.add_argument("--progress-order", action="store_true", help="prefer fewer revealed rows, also add fixed controls")
    p.add_argument("--ready-groups", action="store_true", help="group already waiting lanes on warm turns too")
    p.add_argument("--explain", action="store_true", help="isolate and retest a decision behind each simulated loss")
    p.add_argument("--include-prefill", action="store_true", help="include all selected ranks in prompt chunks")
    p.add_argument("--plan", action="store_true", help="validate work and count ranks without simulating the policies")
    p.add_argument("--bounds", nargs="?", const="python", choices=("python","native"),
                   help="bound remaining expert loads offline. Native compiles a temporary C++ checker for larger grids")
    p.add_argument("--json", action="store_true")
    o = p.parse_args(argv)
    if not 1 <= o.slots <= 65536 or not 1 <= o.read_span <= 16:
        p.error("choose 1–65536 slots and a read width of 1–16")
    if bool(o.audit_log) != (o.experts is not None):
        p.error("provide --audit-log and --experts together")
    if o.lanes is not None and not 1 <= o.lanes <= 16:
        p.error("choose 1–16 lanes")
    if o.chunk is not None and (not o.selections or not o.include_prefill or not 1 <= o.chunk <= 64):
        p.error("use --chunk 1 to 64 with --selections and --include-prefill")
    if o.trace_dir is not None and not o.archive:
        p.error("use --trace-dir with --archive")
    try:
        if o.selections or o.archive:
            import selection_input as reader
            if o.selections:
                source = reader.load(o.selections, o.chunk or 64)
            else:
                source = reader.archive(o.trace_dir or ROOT/".local/traces", o.archive, o.lanes or 8)
            result = selections(source, o.lanes or min(8,len(source[0])), o.slots, o.read_span, o.window_us,
                                o.sweep_turns, ready=o.ready_groups, progress=o.progress_order, explain=o.explain,
                                include_prefill=o.include_prefill, plan_only=o.plan, bounds=o.bounds)
            if o.archive:
                result.update(archive=o.archive, decode_inputs_per_request=4)
            elif o.include_prefill:
                result.update(chunk=o.chunk or 64)
        elif o.audit_log:
            from audit_log import load
            source = load(o.audit_log, o.experts)
            result = archived(source, o.lanes or min(8, len(source[0])), o.slots, o.read_span, o.window_us,
                              o.sweep_turns, ready=o.ready_groups, progress=o.progress_order, explain=o.explain, include_prefill=o.include_prefill, plan_only=o.plan, bounds=o.bounds)
        else:
            result = example(o.example, o.lanes or (2 if o.example == "capacity" else 8), o.slots, o.read_span,
                             o.window_us, o.sweep_turns, ready=o.ready_groups, progress=o.progress_order, explain=o.explain,
                             include_prefill=o.include_prefill, plan_only=o.plan, bounds=o.bounds)
    except (OSError, ValueError) as err:
        p.error(str(err))
    if o.json:
        print(json.dumps(result, allow_nan=False, separators=(",", ":")))
    else:
        if o.archive:
            print("Local archive ·", o.archive, "· first four recorded decoder inputs per request")
        elif o.selections:
            print("Local expert selections · supplied routes only, no inference or token check")
        elif o.audit_log:
            print("Local engine audit · routing structure only, weight identity and token parity unverified")
        elif o.example == "capacity":
            print("Public sample · generated capacity fixture · two requests from a 36.23 GB file")
        else:
            print("Public sample ·", o.example)
        print(*describe(result), sep="\n")
        if not o.audit_log:
            print("Use --model MODEL.gguf for a live check or --audit-log FILE --experts N for saved routes.")


if __name__ == "__main__":
    sys.exit(main())
