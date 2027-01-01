"""Compare realized logical loads with limits imposed by a shared finite cache.

This is an offline analysis. Each wave starts cold, including partial waves.
Only count work that the selected replay scope actually contains.
"""
from __future__ import annotations

from itertools import combinations
import os
import sys
import subprocess
from types import SimpleNamespace

import cache_bound as cache
import pair_cache
import lifetime
from read_audit import require

# Keep long requests usable even without a compiler. Select entire waves,
# never a different prefix of requests for a particular scheduling policy.
PYTHON_STEPS = 1_000_000
NATIVE_STEPS = 400_000_000
MAX_ROWS = 8192
MAX_KEYS = 65536
MAX_RANKS = 1 << 20


def dimensions(groups, plan, mode):
    require(mode in ("python","native"), "unknown bound evaluator")
    h = min(plan["layers"],64)
    jobs = []
    for wave in groups:
        lengths = [len(t) for t in wave if t]
        cells = sum((x+1)*(y+1) for x,y in combinations(lengths,2))
        ranks = sum(len(keys) for seq in wave for keys in seq)
        jobs.append(dict(pairs=len(lengths)*(len(lengths)-1)//2, cells=cells, ranks=ranks,
                         steps=cells*2*h, rows=sum(lengths), longest=max(lengths)))
    limit = PYTHON_STEPS if mode=="python" else NATIVE_STEPS
    # This is an upper estimate. Actual distinct keys and repeat distances
    # depend on the routes. Prefer complete smaller waves under the budget.
    for job in sorted(jobs, key=lambda r:r["steps"]):
        used = job["steps"]
        job["eligible"] = (job["pairs"]>0 and used<=limit and job["longest"]<=MAX_ROWS)
        if job["eligible"]:
            limit -= used
    return dict(evaluator=mode, waves=jobs, ranks=sum(j["ranks"] for j in jobs),
                pairs=sum(j["pairs"] for j in jobs),
                planned_pairs=sum(j["pairs"] for j in jobs if j["eligible"]),
                states=sum(j["cells"] for j in jobs), horizon=h)


def routes(wave,plan):
    depth,e = plan["layers"],plan["experts"]
    seqs = []
    for seq in wave:
        if not seq:
            continue
        labels = seq.levels if hasattr(seq,"levels") else [i%depth for i in range(len(seq))]
        rows = [tuple(layer*e+k for k in dict.fromkeys(row))
                for layer,row in zip(labels,seq,strict=True)]
        seqs.append(rows)
    return seqs


def measure(groups,plan,mode,offsets=None):
    """Bound each independent wave. A cheaper rank order can violate turn promises."""
    budget = dimensions(groups,plan,mode)
    slots = plan["slots"]
    if offsets is None:
        offsets=[i*plan["lanes"] for i in range(len(groups))]
    require(len(offsets)==len(groups), "incorrect wave offsets")
    require(budget["ranks"]<=MAX_RANKS, "load bounds support up to 1,048,576 selected ranks")
    rows, candidates = [], []
    for index,(wave,job) in enumerate(zip(groups,budget["waves"],strict=True)):
        lanes = routes(wave,plan)
        n = len(lanes)
        old,_ = cache.solve(lanes,slots,plan["experts"],plan["effective_span"],n)
        alignment = cache.optimum(cache.aligned(lanes,n),slots)
        ordered = alignment["min_loads"]
        memory = lifetime.limits(lanes,aligned=alignment["min_slots_no_reload"])
        # If S slots permit a schedule with r extra loads, r additional
        # slots suffice to keep the reloaded keys from their first use.
        floor = max(old["min_loads"],old["distinct"]+max(0,memory["lower"]-slots))
        attainable = old["distinct"] if slots>=memory["upper"] else ordered
        require(old["distinct"]<=floor<=attainable<=ordered, "slot or load bounds disagree")
        reason = "evaluated"
        if n==1:
            reason = "single"
        elif floor==attainable:
            reason = "closed"
        elif not job["eligible"]:
            reason = "work"
        elif old["distinct"]>MAX_KEYS or (
                mode=="python" and (job["rows"]+4)*(budget["horizon"]+1)*(48+old["distinct"]//7)>48<<20):
            reason = "size"
        else:
            candidates.append((index,lanes))
        rows.append(dict(wave=offsets[index]//plan["lanes"]+1,tasks=n,distinct=old["distinct"],baseline=old["min_loads"],
                         lower=ordered if n==1 else floor,aligned=ordered,attainable=attainable,
                         capacity=memory,pairs=0,reason=reason))
    h = budget["horizon"]
    if mode=="native" and candidates:
        import pair_host
        options=SimpleNamespace(reserve_gib=2, min_free_percent=16 if sys.platform=="darwin" else 0,
                                cxx=os.environ.get("CXX","c++"))
        try:
            with pair_host.compiled(options) as exe:
                results=pair_host.evaluate(exe, [(seqs,slots,h) for _,seqs in candidates])
        except (OSError,subprocess.SubprocessError) as exc:
            raise ValueError("native bounds failed. Check C++17 or use --bounds python") from exc
    else:
        results=[[pair_cache.pair(a,b,slots,h) for a,b in combinations(seqs,2)]
                 for _,seqs in candidates]
    for (index,lanes),values in zip(candidates,results,strict=True):
        r=rows[index]
        projection=pair_cache.project(lanes,values)
        r.update(pairs=len(values),projection=projection,lower=max(r["lower"],projection))
        require(r["lower"]<=r["attainable"], "pair floor excluded a feasible execution")
    for r in rows:
        if r["lower"]>r["distinct"]:
            m=r["capacity"]
            m["lower"]=max(m["lower"],slots+1)
            require(m["lower"]<=m["upper"],"slot limit contradicted by load count")
            m["exact"]=m["lower"]==m["upper"]
    totals={k:sum(z[k] for z in rows) for k in ("distinct","baseline","lower","aligned","attainable","pairs")}
    # The same S slots can be reused after each cold reset.
    capacity={k:max(z["capacity"][k] for z in rows) for k in ("lower","upper","aligned","distinct","individual")}
    capacity["exact"]=capacity["lower"]==capacity["upper"]
    if plan.get("slot_bytes",0)>0:
        capacity["slot_bytes"]=plan["slot_bytes"]
    return dict(totals,evaluator=mode,cohorts=rows,possible_pairs=budget["pairs"],capacity=capacity)


def attach(result,groups,plan,mode,offsets):
    """Use the best observed complete schedule and the constructive aligned order."""
    proof=measure(groups,plan,mode,offsets)
    best=min(row["loads"] for arms in result["costs"].values() for row in arms.values())
    upper=min(best,proof["attainable"])
    require(proof["lower"]<=upper, "an executed schedule falls below the cache limit")
    rows={}
    for profile,policies in result["costs"].items():
        actual=policies["adaptive"]["loads"]
        rows[profile]=dict(loads=actual,achievable_saving=actual-upper,maximum_saving=actual-proof["lower"])
    proof.update(upper=upper,best_observed=best,adaptive=rows)
    result["load_bound"]=proof


def describe(proof,profiles):
    low,high=proof["lower"],proof["upper"]
    limit=f"exactly {low:,}" if low==high else f"between {low:,} and {high:,}"
    lines=["",f"The minimum for these cold waves is {limit} logical expert loads.",
           f"Distinct keys per wave sum to {proof['distinct']:,}. The earlier floor was {proof['baseline']:,}.",
           f"An aligned schedule uses {proof['aligned']:,}. The fewest in the tested grid was {proof['best_observed']:,}."]
    c=proof["capacity"]
    lower,upper=c["lower"],c["upper"]
    size=f"{upper:,}" if lower==upper else f"{lower:,} to {upper:,}"
    lines.append(f"Minimum cache for zero reloads within each wave · {size} expert slots. "
                 f"Row alignment needs {c['aligned']:,}. Holding every key needs {c['distinct']:,}.")
    if "slot_bytes" in c:
        lo,hi=(k*c["slot_bytes"]/(1<<20) for k in (lower,upper))
        amount=f"{hi:,.2f}" if lower==upper else f"{lo:,.2f} to {hi:,.2f}"
        lines.append(f"Expert buffers alone would need {amount} MiB at that limit.")
    skipped=sum(r["reason"] in ("work","size") for r in proof["cohorts"])
    if proof["possible_pairs"]:
        lines.append(f"Checked {proof['pairs']:,} of {proof['possible_pairs']:,} pairs for load counts. "
                     "A wave with matching bounds needs no pair checks.")
    if skipped:
        lines.append(f"{skipped} {'wave retains' if skipped==1 else 'waves retain'} a bound without pair checks due to resource limits."+
                     (" Try --bounds native for a larger grid." if proof["evaluator"]=="python" else ""))
    lines.append("Feedback               Loads   Saving attained   Saving ceiling")
    for name,values in proof["adaptive"].items():
        lines.append(f"{profiles[name]:<20} {values['loads']:>7,} {values['achievable_saving']:>17,} "
                     f"{values['maximum_saving']:>16,}")
    lines.append("Offline schedules can use future routes and delay a request. Loads alone cannot predict SSD reads or time.")
    return lines
