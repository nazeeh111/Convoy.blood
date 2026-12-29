"""Check target forks, clipping, rollback, range cost and greedy commitments."""
from __future__ import annotations

import argparse
from copy import deepcopy
from itertools import product
import json
from pathlib import Path
import random
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from verification import POLICIES,check,choose,experiment,load,lookup,ranges,render,replay,run_tap


def lookup_tests():
    tested=0
    for n in range(1,10):
        for history in product(range(2),repeat=n):
            for room in range(5):
                length,start,guess=lookup(history,room)
                candidates=[]
                for i in range(n-1):
                    for end in range(i+2,min(i+9,n)):
                        if history[i:end]==history[-(end-i):]:candidates.append((end-i,i))
                best=max(candidates) if candidates and room else (0,-1)
                assert best==(length,start)
                assert tuple(guess)==(history[start+length:start+length+min(room,3)] if length else ())
                tested+=1
    print(tested,"private suffix choices")


def exhaustive(rows,widths,budget):
    # Search the space of prefixes, not the simulator's space of added keys.
    root={k for r in rows for k in r[:2]}
    feasible=[]
    for lengths in product(*(range(1,w+1) for w in widths)):
        added={k for r,j in zip(rows,lengths,strict=True) for k in r[:j*2]}-root
        if len(added)>budget:continue
        score=sum(lengths),-len(added),-sum(added)
        feasible.append((score,lengths))
    best=max(feasible)
    assert sum(score==best[0] for score,_ in feasible)==1
    return list(best[1])


def clipping():
    rng=random.Random(34560)
    cases=0
    for _ in range(640):
        rows=[]
        for j in range(rng.randrange(1,5)):
            row=[]
            for pos in range(rng.randrange(1,5)):row+=rng.sample(range(8),2)
            rows.append(row)
        widths=[rng.randint(1,len(row)//2) for row in rows]
        for budget,policy in ((0,"covered"),(1,"one_extra")):
            assert choose(policy,rows,widths)==exhaustive(rows,widths,budget)
            cases+=1
        assert choose("private",rows,widths)==[exhaustive([r],[w],0)[0] for r,w in zip(rows,widths,strict=True)]
        # Vary a previously cut suffix. A later layer cannot consult it.
        truncated=[row[:w*2] for row,w in zip(rows,widths,strict=True)]
        for name in POLICIES:assert choose(name,rows,widths)==choose(name,truncated,widths)
    for mask in range(256):
        ids={i for i in range(8) if mask>>i&1}
        # Minimum interval cover of exact active positions, via bitmask DP.
        costs={0:0}
        for state in range(mask+1):
            if state not in costs:continue
            for start in range(8):
                for width in range(1,5):
                    block=((1<<width)-1)<<start
                    if block&mask!=block:continue
                    fresh=state|block
                    costs[fresh]=min(costs.get(fresh,9),costs[state]+1)
        assert ranges(ids)==costs[mask]
    print(cases,"independent prefix optima, 256 interval cover optima")


def hand():
    # One guessed position needs the peer's keys. An incorrect prediction
    # must never be emitted, even with all of its costs already paid.
    def path(key,proposal,match):
        def trial(width):
            keys=([0,1] if not key else [2,3])+([2,3] if not key else [0,1])
            return dict(layers=[0,1,2],choices=[5,7][:width],routes=[keys[:2*width]]*3)
        steps=[dict(guess=[5 if match else 99],passes=[trial(2),trial(1)]),
               dict(guess=[],passes=[dict(choices=[7],layers=[0,1,2],routes=[[0,1]]*3)])]
        return dict(steps=steps[:proposal])
    a,b=path(0,2,True),path(1,2,False)
    committed=[[],[]]
    totals=replay([a,b],"covered",lambda i,start,t:committed[i].extend(t))
    assert committed==[[5,7],[5,7]]
    assert totals["loads"]==totals["mandatory_loads"]==18
    assert totals["steps"]==3 and totals["accepted"]==totals["rejected"]==1
    assert totals["ranks"]==30 and totals["discarded_ranks"]==6
    alone=replay([a],"covered")
    assert alone["cut"]==1 and alone["accepted"]==0
    # The speculative branch survives the first two layers only. It pays
    # for four ranked multiplies and releases no output beyond the owner.
    for l in (0,1):a["steps"][0]["passes"][0]["routes"][l]=[0,1,1,0]
    clipped=replay([a],"covered")
    assert clipped["cut_ranks"]==4 and clipped["ranks"]==16 and clipped["accepted"]==0
    # Correct proposals may avoid a later wave without changing the current union.
    assert replay([a,b],"private")["accepted"]==0
    print("hand-counted correction, whole-branch cut and partially spent ranks")


def delivered(runs,truth):
    for n in (1,2,4,8,16):
        if len(runs)%n:continue
        for start in range(0,len(runs),n):
            for policy in POLICIES:
                received=[[x["first"]] for x in runs[start:start+n]]
                def visit(i,step,tokens):
                    assert len(received[i])==step+1
                    received[i].extend(tokens)
                c=replay(runs[start:start+n],policy,visit)
                assert received==[q["token_ids"] for q in truth[start:start+n]]
                assert c["drafted"]==c["accepted"]+c["cut"]+c["rejected"]
                assert c["rejected_only_loads"]<=c["loads"]-c["mandatory_loads"]
                if policy in ("covered","private","greedy"):
                    assert c["mandatory_loads"]==c["loads"] and c["mandatory_ranges"]==c["ranges"]
                if policy=="greedy":assert c["tokens"]==c["steps"] and not c["drafted"]
                if policy=="full":assert not c["cut_ranks"] and not c["cut"]
                if policy=="one_extra":assert c["max_extra_per_layer"]<=1


def live(binary):
    from prompt_reference import independent,required
    model=ROOT/"examples/cues.gguf"
    prompts=["France:Paris France:","France:Paris France:Paris France:","NaCl:salt NaCl:","France:"]
    seq=prompts+list(reversed(prompts))
    truth=[required(q) for q in independent(model,seq,64,5)]
    runs=run_tap(binary,model,seq,5)
    counts=check(runs,truth,seq)
    assert all(runs[i]["steps"]==runs[-1-i]["steps"] for i in range(4))
    assert counts["canonical_mismatches"]==counts["retained_mismatches"]==counts["prefix_mismatches"]==0
    assert counts["rollbacks"]>0 and counts["decisions"]==32
    delivered(runs,truth)
    bad=deepcopy(runs)
    bad[0]["steps"][0]["passes"][-1]["choices"][0]^=1
    failed=check(bad,truth,seq)
    assert failed["canonical_mismatches"]==failed["prefix_mismatches"]==1
    bad=deepcopy(runs)
    bad[0]["steps"][0]["source"]+=1
    try:check(bad,truth,seq)
    except ValueError:pass
    else:raise AssertionError("a false donor was accepted")
    print("live rollback, private history, rejected routes, corrupted decisions and donors checked",counts)


def stored(folder):
    meta,branches=load(folder)
    reference=json.loads((folder/"reference.json").read_text())["test"]["routes"]
    counts=meta["checks"]
    assert counts["decisions"]==64*31
    assert counts["rollbacks"]==counts["proposed"]==counts["passes"]-counts["decisions"]
    assert counts["retained_mismatches"]==counts["prefix_mismatches"]==counts["canonical_mismatches"]==0
    delivered(branches,reference)
    rows=list(experiment(branches))
    assert len(rows)==25 and render(rows)==(folder/"verification.csv").read_text()
    assert all(r["tokens"]==1984 for r in rows)
    for n in (1,2,4,8,16):
        cells={r["policy"]:r for r in rows if r["agents"]==n}
        assert len(cells)==5
        assert cells["greedy"]["ranks"]==11904
        if n==1:
            assert dict(cells["covered"],policy="private")==cells["private"]
    print("all 25 replays reconstructed the greedy continuations, including rejection corrections")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--live",type=Path)
    p.add_argument("--stored",type=Path)
    args=p.parse_args()
    lookup_tests()
    clipping()
    hand()
    if args.live:live(args.live.resolve())
    if args.stored:stored(args.stored)
