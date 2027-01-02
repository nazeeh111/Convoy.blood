"""How far must requests drift apart to beat an aligned cache schedule?

Count logical expert loads, starting cold. The lead is measured in graph
rows served out of order, never tokens, scheduling turns or milliseconds.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path

from cache_bound import require
from lead import Demand, certificate, inverse, pressure, required_slots

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT/"results/trace/frontier"
SAMPLES = ("olmoe", "olmoe-2", "granite")
MAX_RANKS = 1 << 18
MAX_LENGTH = 8192


def bundled(name):
    """Eight-slot aligned count from the earlier fixed-order study."""
    records = json.loads((ROOT/"results/trace/finite/runs.json").read_text())["runs"]
    model = name.split("-")[0]
    n = 12 if model == "granite" else 16
    start = 16 if name == "olmoe-2" else 0
    r, = [row for row in records if (row["scope"], row["model"], row["agents"], row["start"])
          == ("suffix", model, n, start)]
    gaps = Counter()
    for i, j, amount in json.loads((DATA/(name+".json")).read_text()):
        require(0 <= i < j < min(r["rows"]) and amount > 0 and not gaps[i, j], "invalid reuse histogram")
        gaps[i, j] = amount
    length = max(r["rows"])
    d = Demand(range(length), min(r["rows"]), r["distinct"], gaps)
    require(certificate(d, 8, 0)["floor"] == r["aligned"], "aligned reference and histogram disagree")
    return d, r["aligned"], n, 16 if n == 16 else 24, r["bound"]


def inputs(args):
    if args.selections:
        from selection_input import load
        from headroom import routes
        tasks, shape = load(args.selections, args.chunk or 64)
        lanes = routes(tasks, shape)
        depth = shape["layers"]
    elif args.archive:
        import pair_study
        samples, depth, experts = pair_study.traces(args.trace_dir or ROOT/".local/traces", args.archive)
        n = args.lanes or min(16, len(samples)-args.start)
        require(1 <= n <= 16 and 0 <= args.start <= len(samples)-n, "choose an available request range")
        lanes = [pair_study.route(task, experts, depth, args.scope)
                 for task in samples[args.start:args.start+n]]
    elif args.order or args.audit_log or args.example == "capacity":
        from audit_log import capacity, load
        from cache_bound import routes
        if args.order:
            from dispatch_order import reconstruct, chains
            records, shape, batch = load(args.order, args.experts, order=True)
            args.observed, args.positions = reconstruct(records, args.experts, batch)
            args.slots = args.observed["slots"]
        else:
            records, shape, _ = load(args.audit_log, args.experts) if args.audit_log else capacity(ROOT)
        lanes = chains(records, args.experts) if args.order else routes(records, shape["experts"])
        depth = shape["layers"]
    else:
        require(args.slots == 8, "bundled decoder summaries use eight slots. Use --archive for other sizes")
        return bundled(args.example)
    return study(lanes, args.slots, depth)


def study(lanes, slots, depth):
    require(max(map(len, lanes)) <= MAX_LENGTH and sum(len(row) for seq in lanes for row in seq) <= MAX_RANKS,
            "limit the cohort to 8,192 rows per lane and 262,144 per-row distinct demands")
    d = Demand.collect(lanes)
    aligned = d.cost(slots)
    unconditional = aligned if len(lanes) == 1 else d.distinct
    # Keep the unrestricted pair proof where it is cheap enough. It
    # can rule out a goal even when arbitrary skew would pass our test.
    if (len(lanes) == 2 and (len(lanes[0])+1)*(len(lanes[1])+1)*min(64,depth) <= 500_000
            and d.distinct <= 4096):
        from pair_cache import pair
        unconditional = max(unconditional, pair(*lanes, slots, min(64,depth)))
    return d, aligned, len(lanes), depth, unconditional


def answer(d, aligned, lanes, depth, slots, target, leads, unconditional):
    require(target >= 0, "negative target")
    length = len(d.waves)
    require(0 < d.distinct <= unconditional <= aligned, "invalid aligned workload")
    possible = target >= unconditional
    enough = required_slots(d, 0, target)
    if enough is not None:
        # One extra scratch slot makes the packed set of gaps feasible.
        enough = min(d.distinct, enough+1)
        if aligned <= target:
            enough = min(slots, enough)
        if not isinstance(d.waves, range):
            require(d.cost(enough) <= target, "could not realize the aligned slot budget")
            if enough > 1 and d.cost(enough-1) <= target:
                enough -= 1
    if not leads:
        leads = [min(length-1, i) for i in (0, 1, 3, depth//2, depth-2, depth-1, depth)]
        leads = [max(0, i) for i in leads]
    require(all(type(i) is int and 0 <= i < length for i in leads), "lead must be smaller than the row count")
    rows = []
    for limit in sorted(set(leads)):
        result = pressure(d, slots, limit, target)
        require(result["minimum_loads"] <= aligned, "floor excludes an aligned schedule")
        if limit == 0 or lanes == 1:
            # No cross-row interleaving is possible, so we also have the
            # exact answer from ordered cache replay at the supplied size.
            result["minimum_loads"] = aligned
            if target < aligned and limit == 0 and lanes > 1 and target >= d.distinct:
                result["late_prefixes"] = max(1, result["late_prefixes"])
            if target < aligned and target >= d.distinct:
                result["necessary_slots"] = max(slots+1, result["necessary_slots"])
        result["minimum_loads"] = max(unconditional, result["minimum_loads"])
        if enough is not None:
            if limit == 0 or lanes == 1:
                if not isinstance(d.waves, range):
                    result["necessary_slots"] = enough
            if result["minimum_loads"] > target:
                result["necessary_slots"] = max(result["necessary_slots"], slots+1)
            require(result["necessary_slots"] <= enough, "slot floor exceeds aligned witness")
        rows.append(result)
    necessary = inverse(d, slots, target) if possible else None
    if possible and target < aligned:
        necessary = max(1, necessary)
    if not possible:
        for r in rows:
            r["late_prefixes"] = None
    return dict(schema=1, requests=lanes, rows=length, layers=depth, slots=slots, distinct=d.distinct,
                aligned=aligned, target=target, necessary_lead=necessary, sufficient_slots=enough, bounds=rows)


def attach(doc, d, floor, run, positions):
    run["order_delta"] = run["same_order"]-doc["aligned"]
    require(floor <= run["same_order"] and certificate(d, doc["slots"], run["max_lead"])["floor"]
            <= run["same_order"], "observed execution contradicts the load floor")
    for r in doc["bounds"]:
        late = sum(x > r["lead"] for x in positions)
        r["observed_over"] = late
        if not late:
            require(run["same_order"] >= r["minimum_loads"], "invalid observed lead")
        if run["same_order"] <= doc["target"]:
            require(r["late_prefixes"] is not None and late >= r["late_prefixes"],
                    "execution contradicts the prefix count")
    doc["active_lanes"] = doc["requests"]
    doc["requests"] = run["requests"]
    doc["observed"] = run


def from_engine(rows, plan, metrics, batch):
    from dispatch_order import chains, reconstruct
    run, positions = reconstruct(rows, plan["experts"], batch)
    slots = plan["slots"]
    require(run["lanes"] == plan["lanes"] and run["decode_shared_reads"] == metrics["decode_shared_reads"]
            and run["slots"] == slots and run["loads"] == metrics["fetches"]
            and run["dispatches"] == metrics["dispatches"] and run["ranks"] == metrics["rank_outputs"]
            and run["batches"] == metrics["read_batches"]
            and metrics["hits"] + run["loads"] == run["dispatches"], "dispatch audit disagrees with engine")
    lanes = chains(rows, plan["experts"])
    d, aligned, _, depth, floor = study(lanes, slots, plan["layers"])
    doc = answer(d, aligned, len(lanes), depth, slots, aligned*95//100, None, floor)
    attach(doc, d, floor, run, positions)
    return doc


def describe(doc):
    lines = [f"{doc['requests']} requests · {doc['rows']:,} row positions · {doc['slots']:,} slots · cold cache",
             f"Aligned optimum {doc['aligned']:,} logical loads. Target {doc['target']:,}. "
             f"Distinct keys {doc['distinct']:,}."]
    if "observed" in doc:
        run = doc["observed"]
        lead_unit = "row" if run["max_lead"] == 1 else "rows"
        chain_unit = "lane" if doc["active_lanes"] == 1 else "lanes"
        lines += [f"Kept request order on each of {doc['active_lanes']} occupied {chain_unit}.",
                  f"Blood served {run['ranks']:,} ranks in {run['dispatches']:,} dispatches. "
                  f"Peak lead {run['max_lead']:,} {lead_unit}.",
                  f"Recorded {run['loads']:,} loads in {run['batches']:,} batches. With perfect replacement,",
                  f"keeping each group together needs {run['same_groups']:,} loads. "
                  f"Taking keys one by one in the same order needs {run['same_order']:,}.",
                  f"Difference from alignment in loads · replacement +{run['replacement_gap']:,} "
                  f"· simultaneous groups +{run['grouping_gap']:,} · dispatch order {run['order_delta']:+,}.",
                  "Offline alternatives relax cross-lane admission, pinning, timing and deadlines."]
    lead = doc["necessary_lead"]
    if lead is None:
        lines.append("Target impossible at this capacity, even with unlimited lead.")
    elif not lead:
        lines.append("An aligned schedule already meets the target.")
    else:
        unit = "row" if lead == 1 else "rows"
        lines.append(f"The target requires at least {lead:,} {unit} of lead. It may still be impossible.")
    if doc["sufficient_slots"] is not None:
        capacity = doc["sufficient_slots"]
        quantity = "1 slot suffices" if capacity == 1 else f"{capacity:,} slots suffice"
        lines.append(f"{quantity} for this target with no lead at all.")
    lines += ["", "  Lead cap    Load floor    Slots needed    Prefixes over cap" +
              ("    Observed" if "observed" in doc else "")]
    for r in doc["bounds"]:
        def show(k):
            v = r[k]
            return f"{v:,}" if v is not None else "—"
        lines.append(f"{show('lead'):>10} {show('minimum_loads'):>13} {show('necessary_slots'):>15} "
                     f"{show('late_prefixes'):>20}" + (f"{r['observed_over']:>12,}" if 'observed_over' in r else ''))
    lines += ["", "Each row asks two separate questions about the target.",
              "Keep the lead cap to read the minimum slots required. Keep the cache size to read",
              "how many prefixes must exceed the cap. Both are lower bounds. A dash means impossible.",
              "Lead counts graph rows served ahead of unfinished work. No time or SSD claim."]
    return lines


def main(argv=None):
    p = argparse.ArgumentParser(prog="./convoy frontier", description=__doc__)
    src = p.add_mutually_exclusive_group()
    src.add_argument("--example", choices=(*SAMPLES, "capacity"), default="olmoe")
    src.add_argument("--selections", type=Path, help="anonymous JSON Lines or - for stdin")
    src.add_argument("--audit-log", type=Path, help="engine audit or - for stdin, requires --experts")
    src.add_argument("--order", type=Path, help="verify engine --audit-order and explain actual loads")
    src.add_argument("--archive", choices=("olmoe", "granite"), help="use pinned local route archives")
    p.add_argument("--experts", type=int)
    p.add_argument("--chunk", type=int)
    p.add_argument("--trace-dir", type=Path)
    p.add_argument("--scope", choices=("suffix", "whole", "starts"))
    p.add_argument("--start", type=int, help="zero-based first request in the local archive")
    p.add_argument("--lanes", type=int, help="number of consecutive archive requests")
    p.add_argument("--slots", type=int, help="default 8, inferred with --order")
    goal = p.add_mutually_exclusive_group()
    goal.add_argument("--target", type=int, help="absolute logical load budget")
    goal.add_argument("--save-percent", type=int, default=5, help="reduction from aligned optimum, default 5")
    p.add_argument("--lead", type=int, nargs="+", help="row lead caps to check, up to 16 values")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    if not a.archive and any(v is not None for v in (a.trace_dir, a.scope, a.start, a.lanes)):
        p.error("use --trace-dir, --scope, --start and --lanes only with --archive")
    if bool(a.audit_log or a.order) != (a.experts is not None):
        p.error("supply --experts with --audit-log or --order only")
    if a.order and a.slots is not None:
        p.error("the order audit already specifies its slot count")
    if a.slots is None:
        a.slots = 8
    if a.chunk is not None and (not a.selections or not 1 <= a.chunk <= 64):
        p.error("use --chunk 1 to 64 with --selections")
    if not (1 <= a.slots <= 1 << 30 and 0 <= a.save_percent <= 100 and len(a.lead or []) <= 16):
        p.error("choose a positive slot count up to 2^30, 0 to 100 percent and up to sixteen lead caps")
    if a.lanes is not None and not 1 <= a.lanes <= 16:
        p.error("choose one to sixteen archive requests")
    a.scope, a.start = a.scope or "suffix", a.start or 0
    try:
        d, aligned, n, depth, floor = inputs(a)
        target = a.target if a.target is not None else aligned*(100-a.save_percent)//100
        doc = answer(d, aligned, n, depth, a.slots, target, a.lead, floor)
        if a.order:
            attach(doc, d, floor, a.observed, a.positions)
    except OSError:
        p.error("could not read the selected input")
    except ValueError as exc:
        p.error(str(exc))
    if a.json:
        print(json.dumps(doc, allow_nan=False, sort_keys=True))
    else:
        print(*describe(doc), sep="\n")


if __name__ == "__main__":
    main()
