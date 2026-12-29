"""Independent path enumeration, adversarial allowance tests and target parity."""
from __future__ import annotations

import argparse
from fractions import Fraction
from itertools import product
import json
from pathlib import Path
import random
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from branch_oracle import exact,extract,relaxed,envelopes,Cost
from verification import load,run_tap
from verification_budget import RULES,LIMITED,allowance,simulate,width,outputs,experiment,report


def arithmetic():
    cases=0
    for committed in range(32):
        for spent in range(6*committed,36*committed//5+1):
            m=allowance(committed,spent)
            assert 5*(spent+6*(m+1))<=36*(committed+1)<5*(spent+6*(m+2))
            for suffix,offered in product(range(2,9),range(4)):
                assert width("spend",committed,spent,suffix,offered)==1+min(m,offered)
                for name in ("save","private_save"):
                    cap=width(name,committed,spent,suffix,offered)
                    assert cap==1+min(m,offered,suffix-2)
                    cases+=1
        try:allowance(committed,36*committed//5+1)
        except ValueError:pass
        else:raise AssertionError("accepted an overdrawn balance")
    print(cases,"widths checked at every legal integer allowance")


def lane(routes,offers,*,wrong=False):
    steps=[]
    for j,w in enumerate(offers):
        guesses=[0 if wrong else 1]*w
        passes=[]
        for k in range(w+1,0,-1):
            rows=[[u for t in routes[j:j+k] for u in t[l]] for l in range(3)]
            passes.append(dict(choices=[1]*k,routes=rows))
        steps.append(dict(guess=guesses,length=8 if w else 0,passes=passes))
    return dict(steps=steps)


def adversarial():
    a,b,c=[[(2*i,2*i+1)]*3 for i in range(3)]
    # One perfect, covered guess breaks two later meetings. Add four
    # mandatory steps first so even the capped policy can choose that guess.
    one=lane([a]*5+[b,c],[0]*4+[1,0,0])
    two=lane([a]*4+[b,b,c],[0]*7)
    group=[one,two]
    greedy,_=simulate(group,"greedy")
    assert greedy["loads"]==48
    for name in ("covered","spend","save"):
        stats,ratio=simulate(group,name)
        assert stats["accepted"]==1 and stats["loads"]==54 and ratio==1
    optimum,_=exact(extract(group))
    assert optimum.loads==48 and simulate(group,"private_save")[0]["loads"]==48
    for rule in LIMITED:
        g=[lane([a]*31,[min(3,30-i) for i in range(31)],wrong=True)]
        stats,ratio=simulate(g,rule)
        assert ratio==Fraction(6,5) and stats["accepted"]==0
        assert stats["rejected"]==6 and stats["tokens"]==31 and stats["ranks"]==222
        # A key absent only in the final layer must cost four already-run ranks.
        late=lane([a]*5+[[a[0],a[1],b[2]]],[0]*4+[1,0])
        stats,ratio=simulate([late],rule)
        assert stats["cut_ranks"]==4 and stats["ranks"]==40 and stats["cut"]==1
    # Even one lane can make the relaxed range bound unattainable. The
    # relaxation charges the same cheap position at two successive waves.
    sparse=[(0,7)]*3
    solo=extract([lane([sparse,sparse,a,sparse],[1,0,0,0])])
    assert relaxed(solo).ranges==12 and exact(solo)[0].ranges==15
    print("verified 48 vs 54 loads despite perfect acceptance, rejection and partial cuts")


def ways(line,j=0):
    """Enumerate complete paths per lane before combining requests."""
    if j==len(line):
        yield ()
        return
    for k in range(len(line[j]["guess"])+1):
        if k and line[j]["guess"][k-1]!=line[j]["passes"][0]["choices"][k-1]:break
        for tail in ways(line,j+k+1):
            yield ((j,k+1),*tail)


def independent(cohort):
    def intervals(keys):
        total=0
        left=sorted(keys)
        while left:
            total+=1
            start=left.pop(0)
            for j in range(start+1,start+4):
                if not left or left[0]!=j:break
                left.pop(0)
        return total
    costs=[]
    trials=0
    for plan in product(*(ways(row["steps"]) for row in cohort)):
        trials+=1
        calls=max(map(len,plan))
        loads=blocks=0
        ok=True
        for wave in range(calls):
            active=[(i,row[wave]) for i,row in enumerate(plan) if wave<len(row)]
            for l in range(3):
                base=set()
                work=set()
                for i,(start,size) in active:
                    decision=cohort[i]["steps"][start]
                    base.update(decision["passes"][-1]["routes"][l])
                    work.update(decision["passes"][-size]["routes"][l])
                if work!=base:
                    ok=False
                    break
                loads+=len(base)
                blocks+=intervals(base)
            if not ok:break
        if ok:costs.append((loads,blocks,calls))
    return Cost(*(min(v) for v in zip(*costs,strict=True))),trials


def optima():
    rng=random.Random(916352)
    cases=trials=0
    for _ in range(128):
        n=rng.randint(1,6)
        masks=[{rng.randrange(256) for _ in range(rng.randint(1,3))} for i in range(n)]
        def brute(values):
            def unite(sequence):
                mask=0
                for x in sequence:mask|=x
                return mask
            return {unite(row) for row in product(*values)}
        all_masks,peers=envelopes(masks)
        assert all_masks==brute(masks)
        assert all(peers[i]==brute(masks[:i]+masks[i+1:]) for i in range(n))
    for n in range(1,5):
        for j in range(48):
            cohort=[]
            for i in range(n):
                length=rng.randint(2,5 if n<4 else 4)
                experts=(2,3,4,6,8)[j%5]
                routes=[[rng.sample(range(experts),2) for l in range(3)] for _ in range(length)]
                offers=[rng.randint(0,min(3,length-1-k)) for k in range(length)]
                cohort.append(lane(routes,offers,wrong=(j%7==0 and i%2==1)))
            paths=extract(cohort)
            optimum,count=independent(cohort)
            actual,states=exact(paths)
            assert actual==optimum and states>0
            lower=relaxed(paths)
            assert all(a<=b for a,b in zip(lower,actual,strict=True))
            if n==1:assert lower.loads==actual.loads and lower.waves==actual.waves
            for rule in RULES:
                observed,_=simulate(cohort,rule)
                assert actual.loads<=observed["loads"] and actual.ranges<=observed["ranges"]
                assert actual.waves<=observed["calls"]
            trials+=count
            cases+=1
    print(cases,"small cohorts,",trials,"candidate schedules, 128 independent mask products")


def matrix():
    # Dry-run all report paths independently of any measured evaluation rows.
    rng=random.Random(21387)
    group=[]
    for i in range(64):
        routes=[[rng.sample(range(8),2) for l in range(3)] for _ in range(31)]
        offers=[min(rng.randrange(4),30-k) for k in range(31)]
        group.append(lane(routes,offers,wrong=i%2==0))
    policies,bounds,details=experiment(group)
    assert len(policies)==25 and len(bounds)==15 and len(details)==124
    assert all(r["tokens"]==1984 for r in policies)
    assert all(r["remaining_gap"]>=0 for r in bounds)
    assert all((r["agents"]<=4)==(r["exact"] is not None) for r in bounds)
    assert len(report(policies,bounds,details).splitlines())>40
    print("all policy, cost and per-cohort report paths passed")


def live(binary):
    from fixtures import F32,digest
    prompts=["France:Paris France:","France:Paris France:Paris France:","NaCl:salt NaCl:","France:"]
    assert digest(F32.label)==F32.sha
    rows=run_tap(binary,Path(F32.label),prompts,5)
    for k in (1,2,4):
        paths=extract(rows[:k])
        cost,states=exact(paths)
        assert cost==independent(rows[:k])[0] and states>0
        for name in RULES:
            x,r=simulate(rows[:k],name)
            assert cost.loads<=x["loads"]
            if name in LIMITED:assert r<=Fraction(6,5)
    print("live target prefixes checked at one, two and four lanes")


def stored(folder):
    doc=json.loads((folder/"reference.json").read_text())
    _,branches=load(folder)
    checks=0
    for n in (1,2,4,8,16):
        for first in range(0,64,n):
            for name in RULES:
                progress=[[] for _ in range(n)]
                def visit(i,j,ranks,tokens):
                    assert len(progress[i])==j
                    progress[i]+=tokens
                    if name in LIMITED:assert Fraction(ranks,6*len(progress[i]))<=Fraction(6,5)
                c,_=simulate(branches[first:first+n],name,visit)
                checks+=c["budget_checks"]
                assert progress==[x["token_ids"][1:] for x in doc["test"]["routes"][first:first+n]]
    for path,text in outputs(folder).items():assert (folder/path).read_text()==text
    print(checks,"capped request prefixes and 49,600 reconstructed outputs")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--stored",type=Path)
    p.add_argument("--live",type=Path)
    a=p.parse_args()
    arithmetic()
    adversarial()
    optima()
    matrix()
    if a.live:live(a.live)
    if a.stored:stored(a.stored)
