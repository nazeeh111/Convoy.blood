"""Causal per-request rank budgets and separate ideal-schedule bounds."""
from __future__ import annotations

import argparse
from collections import Counter
from fractions import Fraction
from pathlib import Path

from branch_oracle import Cost,dominance,exact,extract,relaxed
from shakespeare import need
from verification import LANES,LAYERS,TOP,load,ranges,render,replay,write

RULES=("greedy","covered","spend","save","private_save")
LIMITED=frozenset(RULES[2:])


def allowance(committed,spent):
    """Return a worst-case number of additional full-depth positions."""
    remaining=36*committed-5*spent
    need(remaining>=0,"work allowance overdrawn")
    return (remaining+6)//30


def width(rule,committed,spent,suffix,offered):
    if rule=="greedy":return 1
    if rule=="covered":return 1+offered
    need(rule in LIMITED,"unknown work rule")
    capacity=allowance(committed,spent)
    if rule!="spend":capacity=min(capacity,max(0,suffix-2))
    return 1+min(offered,capacity)


def simulate(cohort,rule,observe=None):
    n=len(cohort)
    totals=Counter({k:0 for k in ("tokens","calls","steps","proposals","withheld","cut","accepted","rejected",
                                    "loads","ranges","ranks","cut_ranks","discarded_ranks","budget_checks")})
    spent=[0]*n
    progress=[0]*n
    peak=Fraction(0)
    while True:
        active=[i for i in range(n) if progress[i]<len(cohort[i]["steps"])]
        if not active:break
        totals["calls"]+=1
        totals["steps"]+=len(active)
        current={i:cohort[i]["steps"][progress[i]] for i in active}
        # No router or acceptance data are visible to the width policy.
        sizes={i:width(rule,progress[i],spent[i],r["length"],len(r["guess"])) for i,r in current.items()}
        for i,r in current.items():
            totals["proposals"]+=len(r["guess"])
            totals["withheld"]+=len(r["guess"])+1-sizes[i]
        for l in range(LAYERS):
            # Query exactly the surviving prefix of the measured target.
            rows={i:r["passes"][-sizes[i]]["routes"][l] for i,r in current.items()}
            mandatory=set().union(*(v[:2] for v in rows.values()))
            used=set()
            for i,row in rows.items():
                permitted=set(row[:TOP]) if rule=="private_save" else mandatory
                keep=1
                while keep<sizes[i] and set(row[2*keep:2*keep+2])<=permitted:keep+=1
                used.update(row[:2*keep])
                removed=sizes[i]-keep
                totals["cut"]+=removed
                totals["cut_ranks"]+=2*removed*l
                sizes[i]=keep
                spent[i]+=2*keep
            need(used==mandatory,"changed expert union")
            totals["loads"]+=len(used)
            totals["ranges"]+=ranges(used)
        for i,r in current.items():
            count=sizes[i]
            predictions=r["passes"][-count]["choices"]
            accepted=0
            while accepted<count-1 and r["guess"][accepted]==predictions[accepted]:accepted+=1
            rejected=count-1-accepted
            totals["accepted"]+=accepted
            totals["rejected"]+=rejected
            totals["discarded_ranks"]+=6*rejected
            before=progress[i]
            progress[i]+=accepted+1
            line=cohort[i]["steps"][before:progress[i]]
            expected=[item["passes"][-1]["choices"][0] for item in line]
            need(predictions[:accepted+1]==expected,"changed greedy choices")
            for l in range(LAYERS):
                ordered=[expert for item in line for expert in item["passes"][-1]["routes"][l]]
                need(ordered==r["passes"][-count]["routes"][l][:2*(accepted+1)],"changed retained ranks")
            need(spent[i]>=6*progress[i],"unpriced progress")
            peak=max(peak,Fraction(spent[i],6*progress[i]))
            if rule in LIMITED:
                need(5*spent[i]<=36*progress[i],"rank cap violated")
                totals["budget_checks"]+=1
            if observe is not None:observe(i,before,spent[i],predictions[:accepted+1])
    totals["ranks"]=sum(spent)
    totals["tokens"]=sum(progress)
    need(totals["tokens"]==totals["steps"]+totals["accepted"],"extra output")
    need(totals["ranks"]==6*totals["tokens"]+totals["cut_ranks"]+totals["discarded_ranks"],
         "unreconciled rank costs")
    need(totals["proposals"]==sum(totals[k] for k in ("withheld","cut","accepted","rejected")),
         "unreconciled guesses")
    return totals,peak


def experiment(branches):
    need(len(branches)==64,"expected 64 continuations")
    policies=[]
    bounds=[]
    details=[]
    for n in LANES:
        totals={k:Counter() for k in RULES}
        peaks={k:Fraction(0) for k in RULES}
        for start in range(0,len(branches),n):
            group=branches[start:start+n]
            paths=extract(group)
            lower=relaxed(paths)
            optimum,states=exact(paths) if n<=4 else (None,None)
            if optimum:need(dominance(lower,optimum),"invalid optimistic bound")
            data={}
            for rule in RULES:
                counts,ratio=simulate(group,rule)
                if rule in ("greedy","covered"):
                    original=replay(group,rule)
                    for k in ("calls","steps","tokens","cut","accepted","rejected","loads","ranges",
                              "cut_ranks","discarded_ranks","ranks"):
                        need(original[k]==counts[k],"different primary control "+k)
                data[rule]=Cost(counts["loads"],counts["ranges"],counts["calls"])
                need(dominance(optimum or lower,data[rule]),"observed policy beat a lower bound")
                totals[rule].update(counts)
                peaks[rule]=max(peaks[rule],ratio)
            item=dict(agents=n,first_request=start,states=states)
            for key in Cost._fields:
                item["relaxed_"+key]=getattr(lower,key)
                item["exact_"+key]=getattr(optimum,key) if optimum else None
                for rule in RULES:item[rule+"_"+key]=getattr(data[rule],key)
            details.append(item)
        for rule in RULES:
            t=totals[rule]
            expected=t["steps"] if rule in LIMITED else 0
            need(t["tokens"]==1984 and t["budget_checks"]==expected,"missing wave checks")
            policies.append(dict(agents=n,policy=rule,**t,
                                 peak_numerator=peaks[rule].numerator,peak_denominator=peaks[rule].denominator))
        group=[q for q in details if q["agents"]==n]
        for key in Cost._fields:
            # A feasible comparison here is one *fixed* policy used for all cohorts.
            def total(prefix):return sum(q[prefix+"_"+key] for q in group)
            policy=min(RULES,key=total)
            base=total("greedy")
            floor=total("exact" if n<=4 else "relaxed")
            bounds.append(dict(agents=n,metric=key,greedy=base,relaxed=total("relaxed"),
                               exact=floor if n<=4 else None,best_fixed=policy,observed=total(policy),
                               cost_lower_bound=floor,remaining_gap=total(policy)-floor))
    return policies,bounds,details


def report(policies,bounds,details):
    lines=["# Can a verifier limit wasted work?","",
        "Each profile emits 1,984 greedy tokens after prefill. Every request gets the same mandatory "
        "progress as a one-token call and can accept up to three guesses. A saved load is one fewer "
        "distinct expert needed in a cold layer and wave. Ranges group up to four adjacent experts. "
        "Only the experts selected by mandatory inputs in that wave are allowed.","",
        "[Design and derivation](../../docs/verification-budget.md) · [Measured branches](VERIFICATION.md) · "
        "[Policy totals](budget.csv) · [Cost bounds](ceilings.csv) · [All cohorts](cohorts.csv)","",
        "## Work at every request prefix","",
        "Spend makes the largest offer the work allowance permits. Save also requires longer matches for "
        "longer offers. Private save admits only experts already present in the same request. Covered has "
        "no work cap. All four use exactly the target's original ordered ranks for retained positions.","",
        "| Agents | Rule | Accepted | Rejected | Cut | Loads saved | Ranges saved | Extra ranks | Worst prefix overhead |",
        "| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for r in policies:
        if r["policy"]=="greedy":
            g=r
            continue
        worst=r["peak_numerator"]/r["peak_denominator"]-1
        lines.append(f"| {r['agents']} | {r['policy']} | {r['accepted']} | {r['rejected']} | {r['cut']} | "
                     f"{1-r['loads']/g['loads']:+.2%} | {1-r['ranges']/g['ranges']:+.2%} | "
                     f"{r['ranks']/g['ranks']-1:+.2%} | {worst:.2%} |")
    checks=sum(r["budget_checks"] for r in policies)
    lines.extend(["",f"All {checks:,} completed request steps under the capped rules stayed within the 20% rank "
                  "limit. This count includes repeated inputs across policies and agent counts. The worst "
                  "prefix uses each request's own cumulative work divided by six times its own committed tokens. "
                  "A negative saving means higher cost. Withheld guesses were never offered. Cuts include work "
                  "partially executed before a layer veto. Rejections include every position in a verified "
                  "suffix discarded after a wrong guess.","",
                  "## Cold cost with perfect foresight","",
                  f"The exact search evaluated {sum(r['states'] or 0 for r in details):,} nonterminal cohort "
                  "states at one, two and four agents. At eight and 16, the relaxation permits incompatible "
                  "choices across layers and waves. Its lower cost bound is an upper bound on savings. "
                  "A gap is room left by a bound, with no guarantee that a better policy exists.","",
                  "| Agents | Metric | Greedy | Lowest observed | Rule | Cost floor | Method | Savings ceiling | Gap |",
                  "| ---: | --- | ---: | ---: | --- | ---: | --- | ---: | ---: |"])
    for b in bounds:
        method="exact" if b["exact"] is not None else "relaxed"
        lines.append(f"| {b['agents']} | {b['metric']} | {b['greedy']:,} | {b['observed']:,} | "
                     f"{b['best_fixed']} | {b['cost_lower_bound']:,} | {method} | "
                     f"{1-b['cost_lower_bound']/b['greedy']:.2%} | {b['remaining_gap']:,} |")
    lines.extend(["","The lowest observed cost uses one fixed rule over all cohorts at a given agent count. "
                  "Ties keep the first rule in the CSV. Each cost is minimized separately. The ideal verifier can "
                  "discard every failed proposal before spending ranks because it already knows the answers. "
                  "An online implementation has no such information.","",
                  "This is a secondary CPU replay. It leaves the original decision on live implementation "
                  "unchanged. The calculation excludes drafting, attention, KV operations, cache retention, "
                  "queueing and physical I/O. Fewer cold loads can still take longer.",""])
    return "\n".join(lines)


def outputs(folder):
    meta,data=load(folder)
    need(not any(meta["checks"][k] for k in ("canonical_mismatches","prefix_mismatches","retained_mismatches")),
         "no budget replay after a parity failure")
    policies,bounds,details=experiment(data)
    return {"budget.csv":render(policies),"ceilings.csv":render(bounds),"cohorts.csv":render(details),
            "BUDGET.md":report(policies,bounds,details)}


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("--check",action="store_true")
    o=p.parse_args()
    for name,text in outputs(o.folder).items():
        path=o.folder/name
        if o.check:need(path.read_text()==text,"budget report differs")
        else:write(path,text)
        print(name,len(text))
