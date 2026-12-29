"""Measure real speculative routes and replay layer-by-layer prefix clipping."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import io
import json
from pathlib import Path
import subprocess
import sys

from fixtures import digest
from measure import guard
from read_audit import prefill_rows
from shakespeare import ROOT,LIMIT,corpus,dataset,decode,encode,fingerprint,need

POLICIES=("greedy","full","private","covered","one_extra")
LANES=(1,2,4,8,16)
DEPTH=3
LAYERS=3
TOP=2
EXPERTS=8


def lookup(history,room):
    """Search only earlier occurrences, using a different traversal than C++."""
    winner=(0,-1)
    if room>0:
        for start in range(len(history)):
            for length in range(2,min(8,len(history)-start-1)+1):
                if history[start:start+length]==history[-length:]:
                    winner=max(winner,(length,start))
    length,start=winner
    end=start+length
    return length,start,list(history[end:end+min(DEPTH,room)]) if length else []


def run_tap(binary,model,prompts,limit):
    payload="".join(p.encode().hex()+"\n" for p in prompts)
    proc=subprocess.run([binary,model,str(limit)],input=payload,capture_output=True,text=True,timeout=3600)
    need(proc.returncode==0,"branch evaluation failed: "+proc.stderr[-300:])
    rows=list(map(json.loads,proc.stdout.splitlines()))
    need([r["task"] for r in rows]==list(range(len(prompts))),"branch task order changed")
    return rows


def prefix_count(guesses,predictions):
    """The mismatch correction or final bonus always comes from the target."""
    for i,(proposed,chosen) in enumerate(zip(guesses,predictions)):
        if proposed!=chosen:return i
    return len(guesses)


def check(branches,reference,prompts=None):
    """Check causal equivalence at all widths, including every rejected branch."""
    need(len(branches)==len(reference)>0,"incomplete branch set")
    counts=Counter()
    for i,(record,q) in enumerate(zip(branches,reference,strict=True)):
        ids=q["token_ids"]
        prefill=prefill_rows(q["prompt_eval_count"],64,LAYERS)
        need(len(ids)>=2 and record["task"]==i and record["prompt_count"]==q["prompt_eval_count"]
             and record["first"]==ids[0],"wrong start")
        need(len(record["steps"])==len(ids)-1,"incomplete reference suffix")
        if prompts is not None:
            history=encode(prompts[i].encode("ascii"))
            need(len(history)==record["prompt_count"],"prompt tokenization mismatch")
        for j,step in enumerate(record["steps"],1):
            room=len(ids)-j-1
            guess=step["guess"]
            length,source=step["length"],step["source"]
            need(0<=len(guess)<=min(room,DEPTH) and all(0<=v<260 for v in guess),"overlong draft")
            if guess:
                need(2<=length<=8 and 0<=source and source+length+len(guess)<=record["prompt_count"]+j,
                     "out-of-prefix donor")
            else:need((length,source)==(0,-1),"spurious donor")
            if prompts is not None:
                history.append(ids[j-1])
                need((length,source,guess)==lookup(history,room),"draft differs from visible history")
            variants=step["passes"]
            need(len(variants)==len(guess)+1,"missing subpass")
            first=variants[0]
            counts["decisions"]+=1
            counts["offers"]+=bool(guess)
            counts["proposed"]+=len(guess)
            for v,sub in enumerate(variants):
                width=len(variants)-v
                need(sub["layers"]==list(range(LAYERS)) and len(sub["routes"])==LAYERS,
                     "missing verifier layer")
                choices=sub["choices"]
                need(len(choices)==width and all(0<=t<260 for t in choices),"invalid target output")
                same=choices==first["choices"][:width]
                retained=1+prefix_count(guess[:width-1],choices)
                valid=choices[:retained]==ids[j:j+retained]
                for l,row in enumerate(sub["routes"]):
                    need(len(row)==width*TOP and all(0<=e<8 for e in row)
                         and all(a!=b for a,b in zip(row[::2],row[1::2],strict=True)),"broken router output")
                    same&=row==first["routes"][l][:width*TOP]
                    for position in range(retained):
                        at=prefill+(j-1+position)*LAYERS+l
                        valid&=(q["layers"][at]==l and q["routes"][at]==row[2*position:2*position+2])
                counts["passes"]+=1
                counts["rollbacks"]+=int(width>1)
                counts["checked_rank_positions"]+=width*LAYERS*TOP
                counts["retained_ranks"]+=retained*LAYERS*TOP
                counts["prefix_mismatches"]+=int(not same)
                counts["retained_mismatches"]+=int(not valid)
                if width==1:counts["canonical_mismatches"]+=int(not valid)
    return dict(counts)


def ranges(keys):
    last=-2
    width=0
    batches=0
    for e in sorted(keys):
        if last+1!=e or width==4:
            batches+=1
            width=0
        width+=1
        last=e
    return batches


def keys(row,width):
    return set(row[:2*width])


def clip(row,limit,allowed):
    # This layer sees only positions surviving all preceding layers.
    for pos in range(1,limit):
        if row[2*pos] not in allowed or row[2*pos+1] not in allowed:return pos
    return limit


def choose(policy,rows,widths):
    mandatory=set().union(*(keys(row,1) for row in rows))
    if policy=="full":return widths.copy()
    if policy=="greedy":return [1]*len(rows)
    if policy=="private":
        return [clip(row,w,keys(row,1)) for row,w in zip(rows,widths,strict=True)]
    def admitted(allowed):
        return [clip(row,w,allowed) for row,w in zip(rows,widths,strict=True)]
    best=admitted(mandatory)
    if policy=="covered":return best
    need(policy=="one_extra","unknown policy")
    for e in range(EXPERTS):
        if e in mandatory:continue
        candidate=admitted(mandatory|{e})
        # No addition wins ties, then prefer the lowest expert ID.
        if sum(candidate)>sum(best):best=candidate
    return best


COLUMNS=("tokens","calls","steps","offered","drafted","cut","verified","accepted","rejected",
         "ranks","cut_ranks","discarded_ranks","mandatory_loads","loads","rejected_only_loads",
         "mandatory_ranges","ranges","committed_ranges","max_extra_per_layer","max_prefix")


def replay(branches,policy,observer=None):
    total=Counter({k:0 for k in COLUMNS})
    # The first output is generated from the prompt, outside this decode replay.
    positions=[0]*len(branches)
    streams=[b["steps"] for b in branches]
    while True:
        active=[i for i in range(len(streams)) if positions[i]<len(streams[i])]
        if not active:break
        steps=[streams[i][positions[i]] for i in active]
        offered=[len(z["guess"]) if policy!="greedy" else 0 for z in steps]
        widths=[w+1 for w in offered]
        total["calls"]+=1
        total["steps"]+=len(active)
        total["offered"]+=sum(v>0 for v in offered)
        total["drafted"]+=sum(offered)
        before=[]
        for l in range(LAYERS):
            rows=[step["passes"][0]["routes"][l] for step in steps]
            initial=widths.copy()
            widths=choose(policy,rows,widths)
            need(all(1<=w<=k for w,k in zip(widths,initial,strict=True)),"revived branch")
            mandatory=set().union(*(keys(row,1) for row in rows))
            actual=set().union(*(keys(row,w) for row,w in zip(rows,widths,strict=True)))
            extra=len(actual-mandatory)
            if policy!="full":need(extra<=int(policy=="one_extra"),"layer read budget exceeded")
            total["max_extra_per_layer"]=max(total["max_extra_per_layer"],extra)
            total["mandatory_loads"]+=len(mandatory)
            total["loads"]+=len(actual)
            total["mandatory_ranges"]+=ranges(mandatory)
            total["ranges"]+=ranges(actual)
            total["ranks"]+=TOP*sum(widths)
            total["cut_ranks"]+=TOP*l*(sum(initial)-sum(widths))
            before.append((rows,actual))
        commits=[]
        for lane,z,w,proposal in zip(active,steps,widths,offered,strict=True):
            # Use the actually measured target for this exact retained width.
            answers=z["passes"][-w]["choices"]
            accepted=prefix_count(z["guess"][:w-1],answers)
            consume=1+accepted
            commits.append(consume)
            total["max_prefix"]=max(total["max_prefix"],accepted)
            total["cut"]+=proposal+1-w
            total["verified"]+=w-1
            total["accepted"]+=accepted
            total["rejected"]+=w-consume
            total["tokens"]+=consume
            total["discarded_ranks"]+=(w-consume)*LAYERS*TOP
            if observer is not None:observer(lane,positions[lane],answers[:consume])
            positions[lane]+=consume
            need(positions[lane]<=len(streams[lane]),"generation overrun")
        for rows,actual in before:
            kept=set().union(*(keys(row,w) for row,w in zip(rows,commits,strict=True)))
            total["rejected_only_loads"]+=len(actual-kept)
            total["committed_ranges"]+=ranges(kept)
    need(total["tokens"]==sum(map(len,streams))==total["steps"]+total["accepted"],"different output count")
    need(total["ranks"]==total["tokens"]*TOP*LAYERS+total["cut_ranks"]+total["discarded_ranks"],
         "unpriced verifier work")
    need(total["drafted"]==total["cut"]+total["verified"] and
         total["verified"]==total["accepted"]+total["rejected"],"different proposal count")
    return total


def experiment(branches):
    for n in LANES:
        need(len(branches)%n==0,"incomplete cohort")
        for policy in POLICIES:
            aggregate=Counter({k:0 for k in COLUMNS})
            for left in range(0,len(branches),n):
                costs=replay(branches[left:left+n],policy)
                for field,value in costs.items():
                    if field.startswith("max_"):aggregate[field]=max(aggregate[field],value)
                    else:aggregate[field]+=value
            yield dict(agents=n,cohorts=len(branches)//n,policy=policy,**aggregate)


def render(rows):
    out=io.StringIO()
    writer=csv.DictWriter(out,list(rows[0]),lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def write(path,data):
    need(not path.is_symlink(),"linked output")
    if path.exists():need(path.read_text()==data,"different prior "+path.name)
    else:
        with path.open("x") as out:out.write(data)


def load(folder):
    path=folder/"branches.jsonl"
    meta=json.loads((folder/"branches.json").read_text())
    ref=json.loads((folder/"reference.json").read_text())
    need(meta["model"]==ref["model"] and meta["reference"]==ref["test"]["fingerprint"] and
         meta["routes"]==digest(path),"different target or branches")
    branches=list(map(json.loads,path.read_text().splitlines()))
    need(check(branches,ref["test"]["routes"])==meta["checks"],"changed verification evidence")
    return meta,branches


def main():
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("--model",type=Path)
    p.add_argument("--binary",type=Path,default=ROOT/"build/llama-branches")
    p.add_argument("--corpus",type=Path)
    p.add_argument("--reserve-gib",type=int,default=40)
    p.add_argument("--min-free-percent",type=int,default=16 if sys.platform=="darwin" else 0)
    a=p.parse_args()
    if a.model:
        if a.reserve_gib<1 or not 0<=a.min_free_percent<=100 or (sys.platform!="darwin" and a.min_free_percent):
            p.error("invalid resource limits")
        guard(a.folder,a.reserve_gib,a.min_free_percent)
        truth=json.loads((a.folder/"reference.json").read_text())
        need(a.model.stat().st_size<1600000 and digest(a.model)==truth["model"],"wrong checkpoint")
        cases=dataset(corpus(a.corpus))["test"]
        prompts=[x.prefix for x in cases]
        rows=run_tap(a.binary,a.model,prompts,LIMIT)
        scores=check(rows,truth["test"]["routes"],prompts)
        need(digest(a.model)==truth["model"],"checkpoint changed")
        write(a.folder/"branches.jsonl","".join(json.dumps(r,separators=(",",":"))+"\n" for r in rows))
        meta=dict(model=truth["model"],reference=truth["test"]["fingerprint"],binary=digest(a.binary),
                  routes=digest(a.folder/"branches.jsonl"),checks=scores)
        write(a.folder/"branches.json",json.dumps(meta,indent=2)+"\n")
    meta,branches=load(a.folder)
    counts=meta["checks"]
    print(counts,flush=True)
    if any(counts[k] for k in ("canonical_mismatches","prefix_mismatches","retained_mismatches")):
        raise SystemExit("observed numerical disagreements, skip exact replay")
    write(a.folder/"verification.csv",render(list(experiment(branches))))


if __name__=="__main__":main()
