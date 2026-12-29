"""Check post-divergence consumers of actual fresh reads against independent routes.

Only the authored Cues prompts are accepted. The checked-in proof can be
verified with the standard library, without running a model or a service.
"""
from __future__ import annotations

import argparse
import scheduling
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from measure import INPUTS, MODEL_SHA, digest, request
from parity import fingerprint, invoke, oracle
from read_audit import diverged,group,require,verify

MODEL="examples/cues.gguf"
REFERENCE=json.loads((ROOT/"results/paired/parity.json").read_text())
PROMPTS=REFERENCE["prompts"]
PROFILES={"interleaved":("interleaved",1),"single":("convoy",1),"grouped":("convoy",4)}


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
        for i,(record,expected) in enumerate(zip(responses,ref,strict=True)):
            body=record["body"]
            require(record["status"]==200 and body["done"] and body["done_reason"]=="stop",
                    "incomplete response")
            require(body["response"]==dict(INPUTS)[PROMPTS[i][:-1]] and
                    body["eval_count"]==len(expected["token_ids"]),"wrong answer")
            require(all(body[k]==v for k,v in expected.items()),"independent route or token mismatch")
        events=group(record["body"] for record in responses)
        trials[name]=dict(events=events,metrics={k:stats[k] for k in (
            "completed","rank_outputs","fetches","read_batches","pread_calls","decode_misses",
            "decode_shared_reads","decode_additional_lanes","accepted_tokens","max_turn_gap")})
    return dict(model=MODEL_SHA,engine=digest(binary),library=digest(
                "build/lib/libconvoy_native."+("dylib" if sys.platform=="darwin" else "so")),
                sweep_turns=sweep,reference=ref,trials=trials)


def check_trial(ref,profile,trial,slack):
    events=trial["events"]
    require(not events if profile=="interleaved" else events,"unexpected presence or absence of sharing")
    result=verify(ref,trial["metrics"],events,lanes=16,layers=3,experts=8,top=2,
                  batch=64,span=PROFILES[profile][1],slack=slack)
    if events:require(result["diverged"]>0,"no evidence after divergence")
    return result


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
