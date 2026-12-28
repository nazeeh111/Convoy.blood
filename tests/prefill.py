"""Compare every prefill rank across chunk boundaries with clean llama.cpp.

Run --legacy only with a build that asks for logits on every chunk. This
mode keeps the extra ranks visible and requires them to occur exactly where
the independent graph reported zero output tokens.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from fixtures import F32,digest
from conversations import CASES,render
from parity import invoke,fingerprint
from prompt_reference import independent,required,shape

BATCHES=(1,16,64)
LIMIT=4
PROMPTS=[render(case) for case in CASES]


def run(legacy):
    model=ROOT/F32.label
    assert model.stat().st_size==F32.size and digest(model)==F32.sha
    args=["build/convoy","engine","--model",F32.label,"--audit","--ctx",256,
          "--slots",4,"--read-span",4,"--cache-layout","planes","--sync",
          "--window-us",0,"--timeout-ms",600000]
    inputs=[json.dumps(dict(model="convoy",prompt=s,raw=True,stream=False,
                            options=dict(temperature=0,num_predict=LIMIT))) for s in PROMPTS]
    studies=[]
    for batch in BATCHES:
        ref=independent(F32.label,PROMPTS,batch,LIMIT)
        extra=sum(2*shape(p,r,batch,LIMIT) for p,r in zip(PROMPTS,ref,strict=True))
        expected=sum(len(ids) for r in ref for ids in r["routes"])
        runs=[]
        for lanes in (1,16):
            observed,m=invoke([*args,"--batch",batch,"--lanes",lanes],inputs)
            assert m["completed"]==len(inputs) and m["max_turn_gap"]<=lanes
            assert m["rank_outputs"]==expected+(extra if legacy else 0)
            assert m["expert_bytes"]==F32.stride*m["fetches"]
            actual=[]
            for response,truth in zip(observed,ref,strict=True):
                assert response["status"]==200 and response["body"]["done"]
                item={k:response["body"][k] for k in truth}
                if legacy:
                    assert item["layers"]==truth["layers"]
                    for row,want in zip(item["routes"],truth["routes"],strict=True):
                        if want:assert row==want
                        else:assert len(row)==2
                    assert item["token_ids"]==truth["token_ids"]
                    assert item["prompt_eval_count"]==truth["prompt_eval_count"]
                else:
                    assert item==required(truth)
                actual.append(item)
            runs.append(dict(lanes=lanes,observed=fingerprint(actual),metrics={k:m[k] for k in
                ("completed","rank_outputs","fetches","expert_bytes","read_batches","max_turn_gap","accepted_tokens")}))
            print(batch,lanes,"required",expected,"actual",m["rank_outputs"],"loads",m["fetches"],flush=True)
        studies.append(dict(batch=batch,reference=ref,extra_ranks=extra,runs=runs))
    library="build/lib/libconvoy_native."+("dylib" if sys.platform=="darwin" else "so")
    return dict(legacy=legacy,model=F32.sha,prompts=fingerprint(PROMPTS),library=digest(library),
                engine=digest("build/convoy"),oracle=digest("build/llama-batch"),studies=studies)


def check(doc):
    assert doc["model"]==F32.sha and doc["prompts"]==fingerprint(PROMPTS)
    assert type(doc["legacy"]) is bool
    for batch,study in zip(BATCHES,doc["studies"],strict=True):
        assert batch==study["batch"]
        ref=study["reference"]
        extra=sum(2*shape(p,r,batch,LIMIT) for p,r in zip(PROMPTS,ref,strict=True))
        ranks=sum(len(ids) for r in ref for ids in r["routes"])
        assert study["extra_ranks"]==extra
        for n,item in zip((1,16),study["runs"],strict=True):
            assert n==item["lanes"]
            m=item["metrics"]
            assert m["completed"]==16 and 0<m["max_turn_gap"]<=n
            assert m["rank_outputs"]==ranks+(extra if doc["legacy"] else 0)
            assert m["accepted_tokens"]==sum(len(r["token_ids"]) for r in ref)
            assert 0<m["read_batches"]<=m["fetches"]<=4*m["read_batches"]
            assert m["expert_bytes"]==m["fetches"]*F32.stride
            if not doc["legacy"]:assert item["observed"]==fingerprint([required(r) for r in ref])


def pair(folder):
    old,new=(json.loads((folder/(name+".json")).read_text()) for name in ("before","after"))
    check(old)
    check(new)
    assert old["legacy"] and not new["legacy"]
    assert old["library"]!=new["library"]
    assert all(old[k]==new[k] for k in ("engine","model","oracle","prompts"))
    counts=set()
    for a,b in zip(old["studies"],new["studies"],strict=True):
        assert a["reference"]==b["reference"] and a["extra_ranks"]==b["extra_ranks"]
        for x,y in zip(a["runs"],b["runs"],strict=True):
            assert x["metrics"]["rank_outputs"]-y["metrics"]["rank_outputs"]==b["extra_ranks"]
            counts.add(y["metrics"]["rank_outputs"])
    assert counts=={6082}
    earlier=json.loads((ROOT/"results/paired/conversations.json").read_text())
    now=json.loads((folder/"conversations.json").read_text())
    assert now["model"]==earlier["model"]==F32.sha and now["cases"]==earlier["cases"]==16
    for kind in ("raw","chat"):
        assert all(now[kind][k]==earlier[kind][k] for k in ("match","accepted"))
    chat=now["chat"]
    assert chat["completed"]==32 and chat["streamed"]==chat["nonstreamed"]==16
    assert chat["ordered_ranks"]==6136 and 0<chat["max_turn_gap"]<=16+now["sweep_turns"]
    assert len(bytes.fromhex(chat["rank_reference"]))==32


if __name__=="__main__":
    p=argparse.ArgumentParser()
    g=p.add_mutually_exclusive_group()
    g.add_argument("--out",type=Path)
    g.add_argument("--check",type=Path)
    p.add_argument("--legacy",action="store_true")
    a=p.parse_args()
    if a.out and a.out.exists():p.error("use a fresh output")
    if a.check and a.check.is_dir():pair(a.check)
    else:
        doc=json.loads(a.check.read_text()) if a.check else run(a.legacy)
        check(doc)
        if a.out:
            with a.out.open("x") as f:
                json.dump(doc,f,separators=(",",":"))
                f.write("\n")
    print("verified 16 histories at three prefill chunk sizes and two lane counts")
