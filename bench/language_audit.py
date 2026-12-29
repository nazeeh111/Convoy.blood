"""Read actual routes for the natural-text experiment, using only public data."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from shakespeare import ROOT,PROMPT,LIMIT,corpus,dataset,decode,fingerprint,inputs,need
from fixtures import digest
from measure import guard
from read_audit import check_routes,group,verify

sys.path.insert(0,str(ROOT/"tests"))
from parity import invoke
from prompt_reference import independent,shape,required

CHUNK=64
SLOTS=4
FLAGS={"solo":(1,"interleaved",1),"interleaved":(16,"interleaved",1),
       "single":(16,"convoy",1),"grouped":(16,"convoy",4)}
FIELDS=("accepted_tokens","completed","dispatches","hits","fetches","rank_outputs","expert_bytes",
        "read_batches","pread_calls","decode_shared_reads","decode_misses","decode_rank_outputs",
        "decode_additional_lanes","additional_lanes","additional_lanes_on_miss","max_decoders_on_miss",
        "max_turn_gap","turn_gap_limit","cache_bytes","neon_vectors","f32_neon","max_lanes_on_miss")


def runtime():
    lib="build/lib/libconvoy_native."+("dylib" if sys.platform=="darwin" else "so")
    return {k:digest(ROOT/k) for k in ("build/convoy",lib,"build/llama-batch")}


def identity(model,source):
    info=json.loads((model.parent/"model.json").read_text())
    need(1500000<=model.stat().st_size==info["model_bytes"]<1600000 and
         info["model"]==digest(model),"different small checkpoint")
    data=dataset(source)
    need(info["inputs"]==inputs(source,data),"different data")
    return info,data


def request(item,stream):
    return dict(model="convoy",prompt=item.prefix,stream=stream,raw=True,
                options=dict(temperature=0,repeat_penalty=1,num_predict=LIMIT))


def measure_accuracy(records,windows):
    """Compare free-running generation to actual suffix bytes at each distance."""
    correct=[0]*LIMIT
    common=[]
    for q,item in zip(records,windows,strict=True):
        predicted=decode(q["token_ids"])
        size=0
        for i,(a,b) in enumerate(zip(predicted,item.suffix)):
            if a==b:
                correct[i]+=1
                if size==i:size+=1
        common.append(size)
    return dict(requests=len(common),positions=LIMIT*len(common),exact=sum(x==LIMIT for x in common),
                correct_at_distance=correct,common_prefix_bytes=common,
                distinct_generations=len(set(tuple(q["token_ids"]) for q in records)))


def oracle(model,rows):
    answers=independent(model,[item.prefix for item in rows],CHUNK,LIMIT)
    for item,r in zip(rows,answers,strict=True):
        need(shape(item.prefix,r,CHUNK,LIMIT)==1 and sum(not v for v in r["routes"])==1,
             "unexpected independent prefill layout")
        need(len(r["token_ids"])==LIMIT,"early EOS changes the planned study")
        decode(r["token_ids"])
    # Only remove the independently checked empty prefill callback.
    return [required(r) for r in answers]


def local_trial(model,name,cases,ref):
    policy=name.removesuffix("-neon")
    lanes,mode,width=FLAGS[policy]
    args=["build/convoy","engine","--model",model,"--lanes",lanes,"--mode",mode,
          "--batch",CHUNK,"--ctx",256,"--window-us",0,"--sync","--read-span",width,
          "--slots",SLOTS,"--audit","--timeout-ms",600000]
    if name!=policy:args.append("--f32-neon")
    responses,s=invoke(args,[json.dumps(request(q,False)) for q in cases])
    observed=[]
    for row,truth in zip(responses,ref,strict=True):
        body=row["body"]
        need(row["status"]==200 and body["done"] and body["done_reason"]=="length" and
             body["eval_count"]==LIMIT and body["response"]==decode(body["token_ids"]),"invalid response")
        observed.append({k:body[k] for k in truth})
    differences=[]
    for i,(actual,truth) in enumerate(zip(observed,ref,strict=True)):
        bad=[k for k in truth if actual[k]!=truth[k]]
        if bad:differences.append(dict(task=i,fields=bad))
    events=group(row["body"] for row in responses)
    for body in observed:check_routes(body,CHUNK,3,8,2)
    audit=verify(observed,s,events,lanes=lanes,layers=3,experts=8,top=2,batch=CHUNK,span=width)
    metrics={k:s[k] for k in FIELDS}
    need(s["failures"]==s["cancelled"]==s["rejected"]==0 and metrics["turn_gap_limit"]==lanes,
         "service failure")
    data=dict(policy=name,digest=fingerprint(observed),differences=differences,metrics=metrics,
              audit=audit,events=events)
    # If a numerical difference occurs, preserve only the differing rows.
    if differences:data["different_rows"]=[observed[v["task"]] for v in differences]
    return data


def record(folder,reference):
    path=folder/"reference.json"
    if path.exists() or path.is_symlink():
        need(not path.is_symlink() and json.loads(path.read_text())==reference,"changed independent reference")
    else:
        with path.open("x") as out:
            json.dump(reference,out,separators=(",",":"))
            out.write("\n")


def run(model,folder,source,reserve,percent,neon):
    folder.mkdir(exist_ok=True,parents=True)
    need(not folder.is_symlink(),"choose an output directory")
    guard(folder,reserve,percent)
    weights,sets=identity(model,source)
    def make_record(which):
        requests=sets[which] if which=="test" else sets[which][:8]
        ref=oracle(model,requests)
        return dict(routes=ref,fingerprint=fingerprint(ref),accuracy=measure_accuracy(ref,requests))
    # Regenerate and check the reference even after interruption.
    reference=dict(model=weights["model"],binaries=runtime(),inputs=fingerprint(weights["inputs"]),
                   training=digest(model.parent/"model.json"),dev=make_record("dev"),test=make_record("test"))
    record(folder,reference)
    training=folder/"model.json"
    if training.exists() or training.is_symlink():
        need(not training.is_symlink() and digest(training)==reference["training"],"different training receipt")
    else:
        with training.open("xb") as out:out.write((model.parent/"model.json").read_bytes())
    truth=reference["test"]["routes"]
    print("independent",len(truth),"outputs",sum(len(x) for q in truth for x in q["routes"]),"ranks",
          reference["test"]["accuracy"]["distinct_generations"],"different continuations",flush=True)
    for policy in [*FLAGS,*([p+"-neon" for p in FLAGS] if neon else [])]:
        guard(folder,reserve,percent)
        path=folder/(policy+".json")
        need(not path.is_symlink(),"linked result")
        if path.exists():
            previous=json.loads(path.read_text())
            need(previous["reference"]==digest(folder/"reference.json") and previous["policy"]==policy,
                 "different prior audit")
            name=policy.removesuffix("-neon")
            lanes,mode,width=FLAGS[name]
            observed=list(truth)
            for bad,replacement in zip(previous["differences"],previous.get("different_rows",[]),strict=True):
                observed[bad["task"]]=replacement
            need(previous["digest"]==fingerprint(observed),"different response history")
            stats=previous["metrics"]
            need(stats["f32_neon"]==(name!=policy) and stats["turn_gap_limit"]==lanes,
                 "policy changed in prior audit")
            audit=verify(observed,stats,previous["events"],lanes=lanes,layers=3,experts=8,top=2,
                         batch=CHUNK,span=width)
            need(audit==previous["audit"],"different prior counters")
            continue
        trial=local_trial(model,policy,sets["test"],truth)
        trial["reference"]=digest(folder/"reference.json")
        with path.open("x") as out:
            json.dump(trial,out,separators=(",",":"))
            out.write("\n")
        print(policy,"differences",len(trial["differences"]),"fetches",trial["metrics"]["fetches"],
              "shared",trial["audit"]["shared"],"diverged",trial["audit"]["diverged"],flush=True)
    need(runtime()==reference["binaries"] and digest(model)==reference["model"],"inputs changed")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("model",type=Path)
    p.add_argument("folder",type=Path)
    p.add_argument("--corpus",type=Path)
    p.add_argument("--neon",action="store_true")
    p.add_argument("--reserve-gib",type=int,default=40)
    p.add_argument("--min-free-percent",type=int,default=16 if sys.platform=="darwin" else 0)
    a=p.parse_args()
    if a.reserve_gib<1 or not 0<=a.min_free_percent<=100 or (sys.platform!="darwin" and a.min_free_percent):
        p.error("invalid resource limits")
    run(a.model,a.folder,corpus(a.corpus),a.reserve_gib,a.min_free_percent,a.neon)
