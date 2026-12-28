"""Check post-divergence consumers of actual fresh reads against independent routes.

Only the authored Cues prompts are accepted. The checked-in proof can be
verified with the standard library, without running a model or a service.
"""
from __future__ import annotations

import argparse
import scheduling
from collections import defaultdict
from itertools import combinations
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from measure import INPUTS, MODEL_SHA, digest, request
from parity import fingerprint, invoke, oracle

MODEL="examples/cues.gguf"
REFERENCE=json.loads((ROOT/"results/paired/parity.json").read_text())
PROMPTS=REFERENCE["prompts"]
PROFILES={"interleaved":("interleaved",1),"single":("convoy",1),"grouped":("convoy",4)}


def require(condition,message):
    if not condition:
        raise ValueError(message)


def generate(binary,sweep):
    require(digest(MODEL)==MODEL_SHA,"unexpected model")
    require(sorted(PROMPTS)==sorted(q+":" for q,_ in INPUTS),"use only public prompts")
    ref,_=oracle(MODEL,PROMPTS,12,16)
    require(fingerprint(ref)==REFERENCE["reference"],"independent routes changed")
    inputs=[json.dumps(request(p[:-1],False)) for p in PROMPTS]
    trials={}
    for name,(mode,width) in PROFILES.items():
        args=[binary,"engine","--model",MODEL,"--lanes",16,"--slots",4,"--ctx",256,
              "--batch",16,"--read-span",width,"--window-us",100,"--audit","--mode",mode,
              "--timeout-ms",300000]
        if width>1:args.extend(["--cache-layout","planes"])
        turns=sweep if mode=="convoy" else 0
        args.extend(scheduling.flags(turns))
        responses,stats=invoke(args,inputs)
        scheduling.verify(stats,16,turns)
        readers=defaultdict(list)
        for i,(record,expected) in enumerate(zip(responses,ref,strict=True)):
            body=record["body"]
            require(record["status"]==200 and body["done"] and body["done_reason"]=="stop",
                    "incomplete response")
            require(body["response"]==dict(INPUTS)[PROMPTS[i][:-1]] and
                    body["eval_count"]==len(expected["token_ids"]),"wrong answer")
            require(all(body[k]==v for k,v in expected.items()),"independent route or token mismatch")
            for q in body["shared_reads"]:
                key=tuple(q[k] for k in ("fetch","batch","width","layer","expert"))
                readers[key].append([i,q["step"],q["rank"]])
        events=[dict(fetch=f,batch=b,width=w,layer=l,expert=e,readers=v)
                for (f,b,w,l,e),v in sorted(readers.items())]
        trials[name]=dict(events=events,metrics={k:stats[k] for k in (
            "completed","rank_outputs","fetches","read_batches","pread_calls","decode_misses",
            "decode_shared_reads","decode_additional_lanes","accepted_tokens","max_turn_gap")})
    return dict(model=MODEL_SHA,engine=digest(binary),library=digest(
                "build/lib/libconvoy_native."+("dylib" if sys.platform=="darwin" else "so")),
                sweep_turns=sweep,reference=ref,trials=trials)


def diverged(a,b):
    """A shorter prefix of the other is not sufficient evidence."""
    return any(x!=y for x,y in zip(a,b))


def check_trial(ref,profile,trial,slack):
    stats=trial["metrics"]
    events=trial["events"]
    require(stats["rank_outputs"]==sum(len(row) for q in ref for row in q["routes"])
            and stats["completed"]==len(ref) and
            stats["accepted_tokens"]==sum(len(q["token_ids"]) for q in ref),"work differs")
    require(stats["max_turn_gap"]<=16+slack,"turn limit exceeded")
    require(len(events)==stats["decode_shared_reads"]<=stats["decode_misses"]<=stats["fetches"],
            "missing or extra shared reads")
    limit=PROFILES[profile][1]
    require(0<stats["read_batches"]<=stats["fetches"]<=stats["read_batches"]*limit and
            stats["pread_calls"]>=3*stats["read_batches"],"invalid transfer counts")
    require(not events if profile=="interleaved" else events,"unexpected presence or absence of sharing")
    prev=prev_batch=services=disjoint=different_rank=asynchronous=0
    used=set()
    grouped=defaultdict(list)
    for event in events:
        fetch,batch,width,layer,expert,readers=(event[k] for k in
            ("fetch","batch","width","layer","expert","readers"))
        require(prev<fetch<=stats["fetches"] and 0<batch<=stats["read_batches"] and
                prev_batch<=batch<=fetch and 0<width<=limit,"invalid load ordering")
        prev,prev_batch=fetch,batch
        grouped[batch].append(event)
        require(0<=layer<3 and 0<=expert<8 and len({r[0] for r in readers})==len(readers)>=2,
                "invalid key or duplicate request")
        prefixes=[]
        for i,step,rank in readers:
            require(0<=i<len(ref) and 0<step<=len(ref[i]["token_ids"]) and 0<=rank<2,
                    "invalid destination")
            # Every cue fits one prompt microbatch. Decode after step accepted
            # tokens therefore occupies rows [3*step, 3*step+3).
            at=3*step+layer
            q=ref[i]
            require(at<len(q["layers"]) and q["layers"][at]==layer and
                    len(q["routes"][at])==2 and q["routes"][at][rank]==expert,
                    "wrong independent expert or rank")
            destination=i,step,layer,rank
            require(destination not in used,"rank served more than once")
            used.add(destination)
            prefixes.append(q["token_ids"][:step])
        services+=len(readers)-1
        pairs=[(i,j) for i,j in combinations(range(len(readers)),2) if diverged(prefixes[i],prefixes[j])]
        disjoint+=bool(pairs)
        different_rank+=any(readers[i][2]!=readers[j][2] for i,j in pairs)
        asynchronous+=any(readers[i][1]!=readers[j][1] for i,j in pairs)
    for group in grouped.values():
        require(len({(q["width"],q["layer"],q["fetch"]-q["expert"]) for q in group})==1 and
                group[-1]["fetch"]-group[0]["fetch"]<group[0]["width"],"inconsistent extent")
    require(services<=stats["decode_additional_lanes"],"more readers than accounted for")
    if events:
        require(disjoint>0,"no evidence after divergence")
    return dict(shared=len(events),diverged=disjoint,different_ranks=different_rank,
                different_steps=asynchronous,extra_decode_consumers=services)


def check(doc):
    ref=doc["reference"]
    require(doc["model"]==REFERENCE["model"]==MODEL_SHA and
            fingerprint(ref)==REFERENCE["reference"],"independent oracle mismatch")
    require(len(set(PROMPTS))==len(ref)==32 and max(len(p.encode()) for p in PROMPTS)<=16,
            "unexpected prompt partition")
    require(set(doc["trials"])==set(PROFILES) and 0<=doc["sweep_turns"]<=4096,"unexpected comparison")
    for i,prompt in enumerate(PROMPTS):
        require(bytes(ref[i]["token_ids"]).decode()==dict(INPUTS)[prompt[:-1]],"answer changed")
    return {name:check_trial(ref,name,t,0 if name=="interleaved" else doc["sweep_turns"])
            for name,t in doc["trials"].items()}


def reject_corruption(doc):
    from copy import deepcopy
    for change in ("duplicate","missing","prefill","wrong_rank","wrong_expert","reuse"):
        bad=deepcopy(doc["trials"]["grouped"])
        event=bad["events"][0]
        if change=="duplicate":event["readers"].append(event["readers"][0])
        if change=="missing":bad["events"].pop()
        if change=="prefill":event["readers"][0][1]=0
        if change=="wrong_rank":event["readers"][0][2]^=1
        if change=="wrong_expert":event["expert"]^=1
        if change=="reuse":
            bad["events"].insert(0,deepcopy(event))
            bad["metrics"]["decode_shared_reads"]+=1
        try:
            check_trial(doc["reference"],"grouped",bad,doc["sweep_turns"])
        except ValueError:
            continue
        raise AssertionError("accepted "+change)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--binary",type=Path,default=Path("build/convoy"))
    source=p.add_mutually_exclusive_group(required=True)
    source.add_argument("--live",action="store_true",help="test the engine without saving the record")
    source.add_argument("--out",type=Path)
    source.add_argument("--check",type=Path)
    scheduling.options(p)
    a=p.parse_args()
    if a.out and a.out.exists():
        raise FileExistsError(a.out)
    doc=json.loads(a.check.read_text()) if a.check else generate(a.binary,a.sweep_turns)
    counts=check(doc)
    reject_corruption(doc)
    print(json.dumps(counts,indent=2))
    if a.out:
        a.out.parent.mkdir(parents=True,exist_ok=True)
        with a.out.open("x") as f:
            json.dump(doc,f,separators=(",",":"))
            f.write("\n")
