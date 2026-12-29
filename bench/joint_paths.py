"""Check simultaneous savings on the same feasible schedules.

This diagnostic may choose between two already recorded paths per group
using full knowledge of future routes and the correct greedy answers.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from fixtures import digest
from shakespeare import need
from verification import load,render,write
from read_audit import prefill_rows


def outcome(branches,reference,plans):
    """Use ordered expert lists directly, independently of the mask optimizer."""
    need(len(plans)==len(branches)==len(reference),"incomplete cohort")
    progress=[0]*len(plans)
    loads=ranges=waves=accepted=positions=0
    for advances in zip(*plans,strict=True):
        if any(advances):waves+=1
        roots=[set(),set(),set()]
        all_keys=[set(),set(),set()]
        for i,amount in enumerate(advances):
            j=progress[i]
            need(type(amount) is int and 0<=amount<=4 and (amount==0)==(j==31),"idle or overshot lane")
            if not amount:continue
            q=reference[i]
            entry=branches[i]["steps"][j]
            need(j+amount<=31 and len(entry["guess"])>=amount-1,"missing proposal")
            target=entry["passes"][-amount]
            need(target["choices"]==q["token_ids"][j+1:j+amount+1] and
                 entry["guess"][:amount-1]==target["choices"][:-1],"proposal or output changed")
            base=prefill_rows(q["prompt_eval_count"],64,3)
            for l in range(3):
                row=target["routes"][l]
                need(len(row)==2*amount,"missing expert rank")
                for k in range(amount):
                    at=base+(j+k)*3+l
                    need(q["layers"][at]==l and q["routes"][at]==row[2*k:2*k+2],"retained route changed")
                roots[l].update(row[:2])
                all_keys[l].update(row)
            positions+=amount
            accepted+=amount-1
            progress[i]+=amount
        need(roots==all_keys,"extra speculative key")
        for keys in roots:
            loads+=len(keys)
            run=0
            for e in range(9):
                if e in keys:run+=1
                else:
                    ranges+=(run+3)//4
                    run=0
    need(all(len(x)==31 for x in plans) and all(v==31 for v in progress),"incomplete decision path")
    return dict(loads=loads,ranges=ranges,waves=waves,accepted=accepted,ranks=6*positions)


def frontier(groups):
    """Discard partial costs dominated in both additive objectives."""
    acc=[(0,0,"")]
    for pair in groups:
        new=sorted((a+p["loads"],b+p["ranges"],code+str(i))
                   for a,b,code in acc for i,p in enumerate(pair))
        acc=[]
        for x,y,key in new:
            if not acc or y<acc[-1][1]:acc.append((x,y,key))
    return acc


def choose(points,greedy):
    """Minimize the worse of the two cost ratios. Use integer products."""
    return min(points,key=lambda p:(max(p[0]*greedy[1],p[1]*greedy[0]),p))


def outputs(folder):
    doc=json.loads((folder/"prices.json").read_text())
    meta,branches=load(folder)
    need(doc["branches"]==digest(folder/"branches.jsonl")==meta["routes"] and doc["target"]==meta["model"],
         "different branch inputs")
    need(not any(meta["checks"][k] for k in ("canonical_mismatches","retained_mismatches","prefix_mismatches")),
         "prefix parity failed")
    refs=json.loads((folder/"reference.json").read_text())["test"]["routes"]
    lookup={(item["agents"],item["start"],item["metric"]):item["advances"] for item in doc["groups"]}
    need(len(lookup)==len(doc["groups"])==56,"missing or repeated price groups")
    lines=["# Can a single schedule save both loads and ranges?","",
        "The two [schedule searches](PATHS.md) minimize different costs. Taking the best number "
        "from each column would combine two different executions. Here each complete cohort takes "
        "one recorded path. Every count on a given row is for that same choice.","",
        "**These are feasible schedules with perfect foresight.** They know which guesses will "
        "succeed. The [online verifier](VERIFICATION.md) has no such knowledge. The result does "
        "not change the decision against a live speculative path.","",
        "| Agents | Path choice | Loads | Ranges | Loads saved | Ranges saved | Waves | Accepted guesses |",
        "| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    all_points=[]
    summaries=[]
    for n in (4,8,16):
        groups=[]
        direct=[]
        for j in range(0,len(branches),n):
            cohort=branches[j:j+n]
            truth=refs[j:j+n]
            direct.append(outcome(cohort,truth,[[1]*31 for _ in cohort]))
            groups.append([outcome(cohort,truth,lookup[n,j,k]) for k in ("loads","ranges")])
        def sum_cost(rows):
            return {k:sum(q[k] for q in rows) for k in rows[0]}
        g=sum_cost(direct)
        scores=(g["loads"],g["ranges"])
        points=frontier(groups)
        chosen=choose(points,scores)
        def values(code):
            return sum_cost([pair[int(bit)] for bit,pair in zip(code,groups,strict=True)])
        for a,b,v in points:
            item=values(v)
            need(a==item["loads"] and b==item["ranges"],"unattainable frontier point")
            all_points.append(dict(agents=n,choices="p"+v,**item))
        menus=[("Greedy",None),("Load search","0"*len(groups)),("Range search","1"*len(groups)),
               ("Balanced",chosen[2])]
        for label,code in menus:
            s=g if code is None else values(code)
            need(s["ranks"]==g["ranks"]==11904,"extra rank work")
            if label=="Balanced":need((s["loads"],s["ranges"])==chosen[:2],"different selected point")
            saves=1-s["loads"]/g["loads"],1-s["ranges"]/g["ranges"]
            summaries.append(dict(agents=n,rule=label,choices="p"+code if code else "",**s,
                                  load_saving=saves[0],range_saving=saves[1],weaker_gain=min(saves)))
            lines.append(f"| {n} | {label} | {s['loads']:,} | {s['ranges']:,} | {saves[0]:+.2%} | "
                         f"{saves[1]:+.2%} | {s['waves']} | {s['accepted']} |")
    lines.extend(["","[All table values](joint.csv) · [All nondominated combinations](frontier.csv) · "
                  "[Advance paths](prices.json) · [Verifier](../../bench/joint_paths.py)","",
                  "Each group has two candidate schedules, one from the load search and one from the "
                  "range search. In a choice string after the letter p, 0 selects the former and 1 "
                  "the latter. Digits follow ascending first request index. A balanced selection maximizes "
                  "the smaller relative saving, breaking ties by load count, range count and choice string. "
                  "After each group we discard paths with costs at least as high in both columns as "
                  "another retained path. Adding the same remaining groups cannot undo that dominance.","",
                  "The independent checker revisits every request, projection rank and committed output "
                  "directly in the real target observations. Every selected path uses 11,904 decoder "
                  "ranks. None pays for guesses known in advance to be wrong. This is a favorable feasibility "
                  "test for the original cohort order and lookup strings. It is neither an optimality "
                  "claim over all possible paths nor a timing or SSD measurement.",""])
    return {"joint.csv":render(summaries),"frontier.csv":render(all_points),"JOINT.md":"\n".join(lines)}


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("--check",action="store_true")
    a=p.parse_args()
    for name,text in outputs(a.folder).items():
        path=a.folder/name
        if a.check:need(text==path.read_text(),"joint report differs")
        else:write(path,text)
        print(name,len(text))
