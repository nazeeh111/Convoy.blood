"""Recompute the splits, scoring denominators and local schedule evidence."""
from __future__ import annotations
import argparse
from collections import Counter,defaultdict
from itertools import combinations
import hashlib
import json
import math
from pathlib import Path
import random
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
sys.path.insert(0,str(ROOT/"bench"))
from shakespeare import (corpus,dataset,inputs,encode,decode,baseline,fingerprint,TRAIN,
                         SIZE,SPLIT,PROMPT,LIMIT,WINDOW)
from read_audit import check_routes,verify
from fixtures import digest
from language_audit import FLAGS,measure_accuracy
from language_consumers import charge,estimate
from shakespeare import sha
from train_shakespeare import starts,rate

PINNED="b1809515f8c70ac51fdc6b9ae039f5644207c4085951e5036d97f740e967e10b"


def rejected(call):
    try:call()
    except (TypeError,KeyError,ValueError):return
    raise AssertionError("unexpectedly valid input")


def planning():
    assert (TRAIN,SIZE,SPLIT,WINDOW,PROMPT,LIMIT)==(1003848,1115394,1003854,128,96,32)
    assert encode(b"fizz zzzzz")==[102,105,259,32,259,259,122]
    assert decode([65,259,10])=="Azz\n"
    rejected(lambda:encode(b"<|"))
    rejected(lambda:decode([257]))
    rejected(lambda:dataset(b"a"*SIZE))
    # Equal final bytes with different token counts and the "zz" merge
    # must never create evidence. The final output has no decoder step.
    for seq in ([97]*32,[122,122]+[99]*30,[259]+[97]*31):
        result=charge(seq,dict(text_sha256=sha(decode(seq).encode())))
        assert result==(b"a"*31 if seq==[97]*32 else None)
        assert charge(seq,dict(text_sha256=sha(b"unknown"))) is None
    state=random.Random(246011)
    receipt=hashlib.sha256()
    for step,ids in enumerate(starts(),1):
        assert ids==[state.randint(0,TRAIN-129) for i in range(8)]
        assert all(0<=i and i+128<TRAIN for i in ids)
        for item in ids:receipt.update(item.to_bytes(4,"little"))
        if step<128:assert rate(step)<rate(step+1)
        elif step<4096:assert rate(step)>rate(step+1)
    assert step==4096 and rate(128)==.003 and rate(4096)==.0003
    print("verified 32,768 training windows and the fixed schedule")
    return receipt.hexdigest()


def data_check(path):
    raw=corpus(path)
    sets=dataset(raw)
    assert fingerprint(inputs(raw,sets))==PINNED
    assert [len(sets[k]) for k in ("dev","quality","test")]==[32,128,64]
    items=sorted(q for series in sets.values() for q in series)
    assert len(set(q.prefix for q in items))==224
    for i,w in enumerate(items):
        start=SPLIT+i*(SIZE-SPLIT)//224
        stop=SPLIT+(i+1)*(SIZE-SPLIT)//224
        assert start<=w.offset and w.offset+128<=stop
        assert raw[w.offset-1]==10 and not raw[w.offset:w.offset+1].isspace()
        assert (w.prefix+w.suffix).encode()==raw[w.offset:w.offset+128]
        assert w.prefix.encode() not in raw[:SPLIT]
        assert "zz" not in w.prefix+w.suffix
    stream=encode(raw[:SPLIT])
    assert len(stream)==TRAIN and decode(stream).encode()==raw[:SPLIT]
    results=baseline(stream,sets["quality"])
    # Independent counts for all requested contexts. Avoid a dense 260^4 table.
    tests=[list((v.prefix+v.suffix).encode()) for v in sets["quality"]]
    for width,key in ((0,"unigram"),(3,"previous_three")):
        want=Counter((tuple(t[i-width:i]),t[i]) for t in tests for i in range(96,128))
        contexts={x for x,y in want}
        totals=defaultdict(Counter)
        if not width:totals[()]=Counter(stream)
        else:
            for i in range(width,len(stream)):
                context=tuple(stream[i-width:i])
                if context in contexts:totals[context][stream[i]]+=1
        correct=missing=0
        costs=[]
        for (ctx,y),m in want.items():
            counts=totals[ctx]
            den=sum(counts.values())*10+260
            costs.append(m*math.log2(den/(counts[y]*10+1)))
            correct+=m*int(max(range(260),key=lambda z:counts[z])==y)
            missing+=m*int(not counts)
        expected=results[key]
        assert expected["correct"]==correct and missing==expected["unseen_context"]
        assert math.isclose(math.fsum(costs)/4096,expected["bits_per_byte"],abs_tol=1e-10)
    print("224 separate public windows and 4,096 predictions per count baseline")
    return results,sets


def training(doc):
    assert doc["training_starts"]==planning()
    assert fingerprint(doc["inputs"])==PINNED
    assert (doc["seed"],doc["batch"],doc["window"],doc["updates"])==(246011,8,128,4096)
    assert doc["observations"]==4194304 and doc["params"]==379520
    assert 1500000<=doc["model_bytes"]<1600000 and len(bytes.fromhex(doc["model"]))==32
    assert len(doc["history"])==32
    for i,point in enumerate(doc["history"],1):
        assert point["step"]==128*i
        assert math.isclose(point["rate"],rate(i*128)) and 0<point["mean_bits"]<20
    scores=doc["quality"]
    for v in scores.values():
        assert v["positions"]==4096 and 0<=v["correct"]<=4096
        assert 0<v["bits_per_byte"]<32
    assert scores["unigram"]["correct"]==592 and scores["previous_three"]["correct"]==1950
    assert math.isclose(scores["unigram"]["bits_per_byte"],4.864867976992797,abs_tol=1e-10)
    assert math.isclose(scores["previous_three"]["bits_per_byte"],2.7691218523097545,abs_tol=1e-10)
    pred=scores["model"]
    detail=pred["windows"]
    assert [r["offset"] for r in detail]==doc["inputs"]["partitions"]["quality"]
    assert all(0<=v["correct"]<=32 and 0<v["bits"]<1024 for v in detail)
    assert sum(v["correct"] for v in detail)==pred["correct"]
    assert math.isclose(math.fsum(r["bits"] for r in detail)/4096,pred["bits_per_byte"])
    print(pred["correct"],"of 4096 held-out next tokens,",round(pred["bits_per_byte"],5),"bits/byte")


def reference(folder,doc,sets=None):
    ref=json.loads((folder/"reference.json").read_text())
    assert ref["model"]==doc["model"] and ref["inputs"]==PINNED
    assert ref["training"]==digest(folder/"model.json")
    for subset,size in (("dev",8),("test",64)):
        expected=ref[subset]
        records=expected["routes"]
        assert len(records)==size and expected["fingerprint"]==fingerprint(records)
        for record in records:
            assert record["prompt_eval_count"]==96 and len(record["token_ids"])==32
            assert 32<=len(decode(record["token_ids"]))<=64
            check_routes(record,64,3,8,2)
            assert record["layers"]==[0,1,0,1,2]+[0,1,2]*31
            assert list(map(len,record["routes"]))==[128,128,64,64,2]+[2]*93
        score=expected["accuracy"]
        assert score["requests"]==size and score["positions"]==size*32
        assert score["distinct_generations"]==len({tuple(q["token_ids"]) for q in records})
        prefixes=score["common_prefix_bytes"]
        assert len(prefixes)==size and min(prefixes)>=0 and max(prefixes)<=32
        assert score["exact"]==prefixes.count(32)
        assert len(score["correct_at_distance"])==32
        for j,c in enumerate(score["correct_at_distance"]):
            assert sum(k>j for k in prefixes)<=c<=size-prefixes.count(j)
        if sets:assert score==measure_accuracy(records,sets[subset][:size])
    return ref


def witnesses(truth,stats,events,n):
    answers=[r["token_ids"] for r in truth]
    samples=[dict(task=i,text_sha256=sha(decode(ans).encode())) for i,ans in enumerate(answers)]
    row=dict(stats=stats,agents=n,samples=samples)
    proof=estimate(row,answers)
    uses=pairs=loads=joint=0
    for event in events:
        peers=set()
        joint+=len(event["readers"])
        for (a,s,_),(b,t,_) in combinations(event["readers"],2):
            assert s<=31 and t<=31
            if answers[a][:min(s,t)]!=answers[b][:min(s,t)]:
                pairs+=1
                peers.update((a,b))
        uses+=len(peers)
        loads+=bool(peers)
    assert proof["fresh_uses_min"]<=joint<=proof["fresh_uses_max"]
    assert proof["diverged_uses_min"]<=uses
    assert proof["diverged_pairs_min"]<=pairs
    assert proof["diverged_loads_min"]<=loads
    # Withhold every third answer and make sure every lower bound still holds.
    for q in samples[::3]:q["text_sha256"]="00"*32
    weak=estimate(row,answers)
    assert weak["uncertain_replies"]>=len(samples[::3])
    assert weak["diverged_uses_min"]<=uses and weak["diverged_pairs_min"]<=pairs
    assert weak["diverged_loads_min"]<=loads


def audited(folder,ref,neon):
    baseline=ref["test"]["routes"]
    for policy in [*FLAGS,*([name+"-neon" for name in FLAGS] if neon else [])]:
        name=policy.removesuffix("-neon")
        lanes,mode,span=FLAGS[name]
        data=json.loads((folder/(policy+".json")).read_text())
        assert policy==data["policy"] and data["reference"]==digest(folder/"reference.json")
        truth=list(baseline)
        errors=data["differences"]
        assert len(errors)==len({q["task"] for q in errors})
        for err,actual in zip(errors,data.get("different_rows",[]),strict=True):
            i=err["task"]
            assert err["fields"]==[k for k in truth[i] if actual[k]!=truth[i][k]]
            assert 0<=i<64 and err["fields"]
            check_routes(actual,64,3,8,2)
            truth[i]=actual
        assert data["digest"]==fingerprint(truth)
        m=data["metrics"]
        assert m["completed"]==64 and m["accepted_tokens"]==2048 and m["rank_outputs"]==36608
        assert m["decode_rank_outputs"]==11904 and m["turn_gap_limit"]==lanes
        assert m["cache_bytes"]==196608 and m["fetches"]*49152==m["expert_bytes"]
        assert bool(m["neon_vectors"])==m["f32_neon"]==(policy!=name)
        assert m["neon_vectors"]%3==0 and m["neon_vectors"]<=3*m["rank_outputs"]
        assert verify(truth,m,data["events"],lanes=lanes,layers=3,experts=8,top=2,batch=64,span=span)==data["audit"]
        witnesses(truth,m,data["events"],lanes)
        if mode=="interleaved":assert m["additional_lanes"]==len(data["events"])==0
        print(policy,len(errors),"mismatches,",m["rank_outputs"],"ranks,",data["audit"]["diverged"],"diverged loads")


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--folder",type=Path)
    p.add_argument("--corpus",type=Path)
    p.add_argument("--data-only",action="store_true")
    p.add_argument("--neon",action="store_true")
    a=p.parse_args()
    if a.corpus:results,sets=data_check(a.corpus)
    if a.data_only or not a.folder:
        planning()
        return
    model=json.loads((a.folder/"model.json").read_text())
    training(model)
    if a.corpus:
        assert all(model["quality"][k]==v for k,v in results.items())
    ref=reference(a.folder,model,sets if a.corpus else None)
    audited(a.folder,ref,a.neon)


if __name__=="__main__":main()
