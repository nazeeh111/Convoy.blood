"""Find the smallest set of task IDs that proves a measured fixed-policy trade-off.

All differences are paired within the same randomized block, task and
condition. The witness is a subset of existing observations. Running only
that subset would change contention and would not reproduce the result.
"""
from __future__ import annotations

from collections import defaultdict
import csv
from dataclasses import dataclass
from fractions import Fraction
import io
from itertools import combinations
from statistics import median

from pressure import require
from readstudy import check


@dataclass(frozen=True)
class Loss:
    ns: Fraction
    task: int
    phase: str
    against: str
    blocks: tuple[int, ...]


def paired(study, scope):
    """Average repeated visits within a block first. Preserve missing tasks."""
    groups = {}
    for row in study["trials"]:
        if row["scope"] != scope:
            continue
        block = row["repeat"]+1
        values = groups.setdefault(row["policy"], defaultdict(dict))
        occurrences = defaultdict(list)
        for j, phase in enumerate(row["phases"]):
            part = "inbox" if scope == "engine" else ("first" if 2*j < len(row["phases"]) else "second")
            for observation in phase["samples"]:
                occurrences[observation["task"]+1, part].append(observation["elapsed_ns"])
        for key, visits in occurrences.items():
            require(block not in values[key], "repeated policy block")
            values[key][block] = Fraction(sum(visits),len(visits))
    return groups


def smallest_cover(sets, target):
    """At most sixteen distinct tasks. An integer bit records each obligation."""
    if not target:
        return ()
    ids = sorted(k for k,v in sets.items() if v)
    require(len(ids) <= 16, "more than sixteen task IDs")
    for size in range(1,len(ids)+1):
        for subset in combinations(ids,size):
            mask = 0
            for k in subset:
                mask |= sets[k]
            if mask == target:
                return subset
    raise ValueError("fixed policies are missing from the proof")


def comparison(times, fixed, omit=None):
    """Worst median paired delay against any one fixed rival in one condition."""
    cells = sorted(times["adaptive"])
    active = {cell:tuple(sorted(k for k in times["adaptive"][cell] if k!=omit)) for cell in cells}
    active = {cell:indices for cell,indices in active.items() if indices}
    require(active and fixed and "adaptive" not in fixed and "stall-only" not in fixed,
            "missing matched requests or fixed controls")
    def loss(name, cell):
        blocks = active[cell]
        def differences(other):
            return median([times[name][cell][b]-times[other][cell][b] for b in blocks])
        cost, opponent = max(((differences(f),f) for f in fixed),key=lambda v:v[0])
        return Loss(cost,*cell,opponent,blocks)
    values = {name:[loss(name,k) for k in active] for name in (*fixed,"adaptive")}
    worst = {name:max(rows,key=lambda x:x.ns) for name,rows in values.items()}
    best = min(fixed,key=lambda name:worst[name].ns)
    bound = worst[best].ns
    require(bound >= 0, "a fixed policy cannot beat itself")
    return dict(omitted=omit, bound=bound, best=best, adaptive=worst["adaptive"],
                policies=values, cells=len(active), tasks=len({i for i,_ in active}),
                min_blocks=min(map(len,active.values())))


def certificate(cases, fixed):
    """Cover each control in each positive-bound comparison. Tie break by task ID."""
    masks = defaultdict(int)
    constraints = []
    for result in cases:
        # Every fixed candidate is itself in the comparison. Zero needs no exhibit.
        if not result["bound"]:
            continue
        for name in fixed:
            bit = 1 << len(constraints)
            constraints.append((result,name))
            for item in result["policies"][name]:
                if item.ns >= result["bound"]:
                    masks[item.task] |= bit
    tasks = smallest_cover(masks, (1<<len(constraints))-1)
    proof = []
    for result, name in constraints:
        witness = max((t for t in result["policies"][name] if t.task in tasks), key=lambda x:x.ns)
        require(witness.ns >= result["bound"], "insufficient task witness")
        proof.append((result["omitted"],name,witness,result["bound"]))
    return tasks,proof


def analyze(study, scope):
    times = paired(study,scope)
    fixed = tuple(sorted(set(times)-{"adaptive","stall-only"}))
    blocks = study["settings"]["repeats"]
    pooled = comparison(times, fixed)
    omissions = [comparison(times,fixed,b) for b in range(1,blocks+1)] if blocks>1 else []
    single,proof = certificate([pooled],fixed)
    stable,joint = certificate([pooled,*omissions],fixed)
    return pooled,omissions,single,stable,{"pooled":proof,"all":joint}


def ms(value):
    return f"{float(value)/1e6:,.3f}"


def ids(values):
    return ", ".join(map(str,values)) or "none needed"


def csv_table(names, rows):
    stream = io.StringIO()
    writer = csv.writer(stream,lineterminator="\n")
    writer.writerow(names)
    writer.writerows(rows)
    return stream.getvalue()


def outputs(receipts, *, terminal=False):
    require(receipts, "supply complete matched receipts")
    seen = set()
    reference = None
    overview, certificates, losses, details = [], [], [], []
    notes = ["Measured task delays · smaller is better",
             "Compare the same task and condition across blocks. Times are median paired delays.",
             "Every comparison keeps the whole workload. Only the evidence is reduced."]
    for doc in sorted(receipts,key=lambda r:r["comparison"]["settings"]["lanes"]):
        check(doc)
        study = doc["comparison"]
        config = study["settings"]
        n = config["lanes"]
        require(n not in seen, "one matched comparison per lane count")
        seen.add(n)
        common = {k:v for k,v in config.items() if k!="lanes"}
        common["cap"] = doc["cap"]
        if reference is None:
            reference = common
        require(reference==common, "different inputs, limits, controller or comparison method")
        for scope, label in (("http","HTTP"),("engine","Engine")):
            pooled, others, small, stable, evidence = analyze(study,scope)
            a, best = pooled["adaptive"], pooled["best"]
            gap = pooled["bound"]-a.ns
            deltas = [o["bound"]-o["adaptive"].ns for o in others]
            sensitivity = f"{ms(min(deltas))} to {ms(max(deltas))}" if deltas else "one block"
            overview.append(f"| {label} | {n} | {best} | {ms(pooled['bound'])} | {ms(a.ns)} | "
                            f"{ms(gap)} | {sensitivity} |")
            rows = study["summary"]["results"][scope]["arms"]
            part = "in the engine inbox" if a.phase == "inbox" else f"in the {a.phase} half"
            stable_note = (f" Across the full comparison and every block omission together, the smallest set "
                           f"is **{ids(stable)}**." if others else " Only one block ran.")
            basis = ("in the only matched block" if len(a.blocks)==1 else
                     f"at the median over {len(a.blocks)} matched blocks")
            worst = (f"Task **{a.task}** {part} had the largest adaptive delay. "
                     f"It took {ms(a.ns)} ms longer than with {a.against} {basis}." if a.ns > 0 else
                     "The adaptive policy had no positive median paired delay.")
            notes.extend(["", f"{label} · {n} lanes · {best} {ms(pooled['bound'])} ms · adaptive {ms(a.ns)} ms",
                          f"  Adaptive advantage {ms(gap)} ms" +
                          (f" · after dropping one block {sensitivity} ms" if others else " · one block only"),
                          f"  {worst.replace('**','')}",
                          f"  Task IDs proving the fixed limit · {ids(small)}"])
            if others:
                notes.append(f"  Task IDs covering all omissions too · {ids(stable)}")
            details.extend([f"## {label} at {n} lanes","",worst,"",
                            f"Smallest set of task numbers proving the pooled fixed limit · **{ids(small)}**."
                            f"{stable_note} The pooled data contain {pooled['tasks']} distinct tasks and "
                            f"{pooled['cells']} task conditions. Minimum block count per condition · "
                            f"{pooled['min_blocks']}.","",
                            "Keep the full workload. These task numbers identify observations to inspect in context. "
                            "Submitting just these tasks would change which requests compete for the same experts.","",
                            "| Policy | Tasks/h | p95 ms | Slowest ms |",
                            "| --- | ---: | ---: | ---: |"])
            rate = study["summary"]["results"][scope]["best_fixed"]["elapsed_ns"]
            for name in dict.fromkeys(("adaptive",best,rate)):
                stats = rows[name]
                details.append(f"| {name} | {stats['tasks_per_hour']:,.1f} | {ms(stats['p95_ns'])} | "
                               f"{ms(stats['slowest_ns'])} |")
            details.append("")
            for method, proof in evidence.items():
                for omit,name,item,bound in proof:
                    certificates.append((scope,n,method,omit or 0,name,item.task,item.phase,item.against,
                                         len(item.blocks),item.ns,bound))
            for row in (pooled,*others):
                x = row["adaptive"]
                losses.append((scope,n,row["omitted"] or 0,row["tasks"],row["cells"],row["min_blocks"],
                               row["best"],row["bound"],x.ns,row["bound"]-x.ns,x.task,x.phase,x.against))
    if terminal:
        return "\n".join([*notes, "",
                           "Use --out NEW_FOLDER for times, actual slowest completions and supporting task rows.",
                           "This diagnostic cannot change the serving default."])
    lines = ["# Which requests force a trade-off?", "",
             "This is an analysis of recorded completion times. No model runs during this check. "
             "The same fixed policy must handle every input in a comparison. A positive advantage means "
             "adaptive had a smaller worst median paired delay. Raw slowest completions appear below.", "",
             "| Scope | Lanes | Best fixed for delay | Fixed ms | Adaptive ms | Advantage ms | Advantage after omitting one block, ms |",
             "| --- | ---: | --- | ---: | ---: | ---: | ---: |",
             *overview, "", "For each input, compare two policies at matching positions in each block. "
             "Average repeated visits within a block and take the median of the signed differences between "
             "blocks. Keep HTTP halves separate. The engine has one inbox. For each policy take its largest "
             "median delay over inputs, conditions and individual fixed rivals. The fixed limit is the lowest "
             "such value across all tested fixed policies. Recompute it after omitting each block. "
             "When a task disappears entirely after an omission, exclude it from that comparison.", "",
             "This exploratory measure does not replace throughput, p95, p99 or the maximum, and cannot "
             "qualify a policy for promotion. The observed differences can include host interference. "
             "They say nothing about untested fixed settings.", "",
             "Fixed names give the order, width and allowed wait in microseconds. The fixed prefix means "
             "cyclic order, or the explicit sweep if configured. The deadline prefix means layer preference "
             "within the original lane limit. Task and block IDs start at one. Omitted block zero means "
             "the pooled comparison. CSV times are exact nanoseconds, written as fractions where needed.", "",
             "In proof.csv, `pooled` covers the full comparison. Rows marked `all` cover the full comparison "
             "and its omissions. Each row shows one task where a fixed policy lost at least the displayed "
             "limit to another fixed control. A zero limit follows from comparison with the policy itself. "
             "It needs no witness rows.", "",
             "[Limits and omissions](limits.csv) · [One witness per fixed policy and comparison](proof.csv)", "",
             *details]
    return {"CASES.md":"\n".join(lines),
            "limits.csv":csv_table(("scope","lanes","omitted_block","tasks","conditions","min_blocks",
                                    "fixed","bound_ns","adaptive_ns","advantage_ns","task","phase","against"),losses),
            "proof.csv":csv_table(("scope","lanes","subset","omitted_block","fixed","task","phase","against","blocks",
                                   "delay_ns","bound_ns"),certificates)}
