"""Independently tally actual recipients, pairs and tiles on fully known schedules."""
from __future__ import annotations
from collections import Counter
from itertools import combinations,product
import json
from pathlib import Path
import random
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from consumer_bounds import ambiguous,bound


def different(a,b):
    return any(u!=v for u,v in zip(a,b))


def evaluate(answers,groups,n):
    # Each decoder entry is (request, step). A prefill entry is a list of
    # positions from a different lane, with one use regardless of its size.
    actual=Counter()
    stats=Counter(max_decoders_on_miss=0,additional_lanes_on_miss=0,f32_neon=True)
    seen=[]
    for missed,members in groups:
        decoding=[a for a in members if type(a) is tuple]
        d=len(decoding)
        assert len(members)<=n and len({a[0] for a in decoding})==d
        seen.extend(decoding)
        stats["additional_lanes"]+=len(members)-1
        stats["decode_rank_outputs"]+=d
        stats["decode_additional_lanes"]+=max(0,d-1)
        if missed:
            stats["max_decoders_on_miss"]=max(stats["max_decoders_on_miss"],d)
            stats["additional_lanes_on_miss"]+=len(members)-1
            stats["decode_misses"]+=int(d>0)
            stats["decode_shared_reads"]+=int(d>=2)
        peers=set()
        if d>1:
            actual["joint_uses"]+=d
            if missed:
                actual["fresh_uses"]+=d
                for a,b in combinations(decoding,2):
                    left,right=answers[a[0]][:a[1]],answers[b[0]][:b[1]]
                    if different(left,right):
                        actual["diverged_pairs"]+=1
                        peers.update((a,b))
                actual["diverged_loads"]+=bool(peers)
                actual["diverged_uses"]+=len(peers)
        jobs=[]
        for v in members:
            if type(v) is tuple:jobs.append(v)
            else:jobs.extend(v)
        stats["rank_outputs"]+=len(jobs)
        for i in range(0,len(jobs),8):
            block=jobs[i:i+8]
            if len(block)==1:continue
            stats["neon_vectors"]+=3*len(block)
            actual["tiled_decode"]+=sum(v is not None for v in block)
            actual["tiled_diverged"]+=sum(v in peers for v in block)
    assert sorted(seen)==[(i,j) for i,a in enumerate(answers) for j in range(1,len(a)+1)]
    q=sum(any(i!=k and b.startswith(a[:j]) for k,b in enumerate(answers))
          for i,a in enumerate(answers) for j in range(1,len(a)+1))
    assert ambiguous(answers,1)==q
    limits=bound(stats,n,q)
    for key in ("joint_uses","fresh_uses","tiled_decode"):
        assert limits[key+"_min"]<=actual[key]<=limits[key+"_max"],(key,actual,limits)
    for key in ("diverged_loads","diverged_uses","diverged_pairs","tiled_diverged"):
        assert limits[key+"_min"]<=actual[key],(key,actual,limits)
    return limits


def partitions(items):
    """All partitions, even those that violate graph order. No lane twice in a group."""
    if not items:
        yield []
        return
    for rest in partitions(items[1:]):
        yield [[items[0]]]+rest
        for i,group in enumerate(rest):
            if any(x[0]==items[0][0] for x in group):continue
            yield rest[:i]+[group+[items[0]]]+rest[i+1:]


def schedules():
    checked=0
    for groups in partitions(list(product(range(3),(1,2)))):
        for mask in product((False,True),repeat=len(groups)):
            for answers in (("00","00","00"),("00","01","02"),("00","01","10"),("00","10","20")):
                evaluate(answers,list(zip(mask,groups,strict=True)),3)
                checked+=1
    rng=random.Random(783154)
    nonzero=0
    for _ in range(512):
        n=rng.randint(1,16)
        answers=["".join(rng.choices("0123456789ABCDEF",k=rng.randint(1,6))) for i in range(n)]
        todo={i:list(range(1,len(text)+1)) for i,text in enumerate(answers)}
        groups=[]
        while todo:
            selected=rng.sample(list(todo),rng.randint(1,len(todo)))
            members=[]
            for lane in selected:
                members.append((lane,todo[lane].pop(0)))
                if not todo[lane]:del todo[lane]
            for j in range(rng.randint(0,n-len(members))):
                members.append([None]*rng.choice([1,2,3,7,8,9,15,16,17,63,64]))
            rng.shuffle(members)
            groups.append((rng.choice((True,False)),members))
        groups.append((True,[[None]*9 for i in range(n)]))
        nonzero+=evaluate(answers,groups,n)["tiled_diverged_min"]>0
    assert nonzero>0
    print(checked,"exhaustive schedules, 512 mixed prefill and decode cases,",nonzero,"positive intersection bounds")


def check_witnesses(answers,events,limits):
    uses=diverged_events=pairs=recipients=0
    for event in events:
        readers=event["readers"]
        uses+=len(readers)
        peers=set()
        for (i,t,_),(j,u,_) in combinations(readers,2):
            if different(answers[i][:t],answers[j][:u]):
                pairs+=1
                peers.update((i,j))
        diverged_events+=bool(peers)
        recipients+=len(peers)
    assert limits["fresh_uses_min"]<=uses<=limits["fresh_uses_max"]
    assert limits["diverged_loads_min"]<=diverged_events
    assert limits["diverged_pairs_min"]<=pairs
    assert limits["diverged_uses_min"]<=recipients
    return uses,diverged_events,recipients,pairs


def witnessed():
    # Older receipts record the decoder counters and every joint miss, but
    # omit the prefill lane counters. Use only the weaker cap from hit dispatches.
    record=json.loads((ROOT/"results/swatch/recall.json").read_text())
    answers=[bytes(q["token_ids"]) for q in record["reference"]]
    q=ambiguous(answers,6)
    for arm in ("single","grouped"):
        trial=record["engine"][arm]
        s=trial["metrics"]
        decoded=sum(len(ids) for r in record["reference"] for ids in r["routes"][3:])
        assert decoded==s["accepted_tokens"]*6==4608
        limits=bound(dict(s,decode_rank_outputs=decoded),16,q)
        check_witnesses(answers,trial["events"],limits)
    print("joint load membership checked against both earlier Swatch trace arms")


def live():
    from parity import invoke,oracle
    from measure import INPUTS,request
    from read_audit import group
    import subprocess
    model="examples/cues.gguf"
    neon=json.loads(subprocess.check_output(["build/convoy","inspect","--model",model]))["f32_neon_available"]
    prompts=[cue+":" for cue,_ in INPUTS[:16]]
    reference,_=oracle(model,prompts,12,16)
    answers=[tuple(r["token_ids"]) for r in reference]
    data=[json.dumps(request(cue,False)) for cue,_ in INPUTS[:16]]
    for mode,width,tile in (("interleaved",1,False),("convoy",1,False),("convoy",4,neon)):
        cmd=["build/convoy","engine","--model",model,"--mode",mode,"--lanes",16,"--slots",4,
             "--ctx",256,"--batch",16,"--audit","--sync","--timeout-ms",300000,"--read-span",width]
        if tile:cmd.append("--f32-neon")
        replies,stats=invoke(cmd,data)
        for r,q in zip(replies,reference,strict=True):
            assert r["status"]==200 and r["body"]["done_reason"]=="stop"
            assert all(r["body"][key]==v for key,v in q.items())
        assert stats["decode_rank_outputs"]==6*sum(map(len,answers))
        limits=bound(stats,16,ambiguous(answers,6))
        members=group(r["body"] for r in replies)
        counts=check_witnesses(answers,members,limits)
        print(mode,width,"lower",limits["diverged_uses_min"],"verified destinations",counts[2])
        if mode=="interleaved":assert counts==(0,0,0,0)
        else:assert counts[2]>0


if __name__=="__main__":
    if sys.argv[1:]==["--live"]:live()
    else:
        schedules()
        witnessed()
