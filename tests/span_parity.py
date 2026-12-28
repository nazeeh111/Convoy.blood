"""Exercise grouped I/O against an independent router for every concurrency."""
import argparse
import scheduling
import json
from pathlib import Path
import random
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from measure import INPUTS, MODEL_SHA, digest, request
from parity import invoke, oracle, fingerprint

MODEL="examples/cues.gguf"


def accounting(metrics,n,width,sweep):
    stats=metrics
    assert stats["failures"]==stats["cancelled"]==stats["rejected"]==0
    assert stats["dispatches"]==stats["hits"]+stats["fetches"]
    assert stats["read_batches"]+stats["merged_fetches"]==stats["fetches"]
    assert stats["read_batches"]*3<=stats["pread_calls"]
    assert 0<stats["widest_read"]<=width
    assert stats["max_dispatches_per_turn"]<=2*width
    scheduling.verify(stats,n,sweep)
    assert stats["owner_turns"]<=stats["dispatches"]
    assert stats["expert_bytes"]==49152*stats["fetches"]
    assert stats["eviction_assists"]<=stats["hits"]
    assert stats["decode_shared_reads"]<=stats["decode_misses"]<=stats["fetches"]


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--out",type=Path)
    ap.add_argument("--cache-layout",choices=["slots","planes"],default="slots")
    scheduling.options(ap)
    args=ap.parse_args()
    assert digest(MODEL)==MODEL_SHA
    prompts=[cue+":" for cue,_ in INPUTS]
    random.Random(7049).shuffle(prompts)
    expected,_=oracle(MODEL,prompts,12,16)
    ref=fingerprint(expected)
    assert ref==json.loads((ROOT/"results/paired/parity.json").read_text())["reference"]
    ranks=sum(len(row) for q in expected for row in q["routes"])
    tokens=sum(len(r["token_ids"]) for r in expected)
    bodies=[json.dumps(request(q[:-1],False)) for q in prompts]
    configurations=[(n,4,4,n%2==0,False) for n in range(1,17)]
    configurations+=[(16,1,16,False,False),(16,2,2,True,True),(16,8,16,False,False),
                     (16,4,1,True,False),(4,4,3,True,False)]
    trials=[]
    for n,slots,width,sync,uncached in configurations:
        cmd=["build/convoy","engine","--model",MODEL,"--lanes",n,"--slots",slots,
             "--batch",16,"--ctx",256,"--audit","--timeout-ms",300000,"--read-span",width]
        cmd.extend(["--cache-layout",args.cache_layout,*scheduling.flags(args.sweep_turns)])
        if width==1:cmd.append("--drain-victims")
        if sync:cmd.append("--sync")
        if uncached:cmd.append("--uncached")
        rows,stats=invoke(cmd,bodies)
        actual=[]
        for row,target in zip(rows,expected,strict=True):
            b=row["body"]
            assert row["status"]==200 and b["done"] and b["done_reason"]=="stop"
            assert b["eval_count"]==len(target["token_ids"])
            assert b["response"]==bytes(target["token_ids"]).decode()
            sample={k:b[k] for k in target}
            assert sample==target,(n,row["id"])
            actual.append(sample)
        assert stats["rank_outputs"]==ranks and stats["accepted_tokens"]==tokens
        assert stats["completed"]==len(prompts)
        accounting(stats,n,min(width,slots),args.sweep_turns)
        assert stats["cache_bands"]==(3 if args.cache_layout=="planes" else 1)
        assert stats["io_segments"]>=stats["pread_calls"]
        if args.cache_layout=="planes" and min(slots,width)>1:
            assert stats["contiguous_reads"]>0
        if min(slots,width)==1:assert stats["merged_fetches"]==0
        else:assert stats["merged_fetches"]>0
        if n==1:assert stats["additional_lanes"]==0
        result=dict(agents=n,slots=slots,width=width,sync=sync,uncached=uncached,match=fingerprint(actual))
        for key in ("cache_bands","io_segments","contiguous_reads","read_batches","fetches","pread_calls","widest_read","max_turn_gap",
                    "max_dispatches_per_turn","owner_turns","urgent_turns","turn_gap_limit","merged_fetches","eviction_assists",
                    "joined_during_read","decode_shared_reads","decode_misses"):
            result[key]=stats[key]
        trials.append(result)
        print(n,slots,width,"matched",stats["merged_fetches"],"merged",stats["eviction_assists"],"assists",flush=True)
    assert any(r["eviction_assists"] for r in trials)
    assert any(r["decode_shared_reads"] for r in trials)
    doc=dict(layout=args.cache_layout,sweep_turns=args.sweep_turns,model=MODEL_SHA,oracle="stock llama.cpp CPU, one sequence, ordered router callback",
             reference=ref,prompts=len(prompts),rank_count=ranks,accepted_tokens=tokens,
             engine=digest("build/convoy"),library=digest("build/lib/libconvoy_native."+("dylib" if sys.platform=="darwin" else "so")),
             trials=trials)
    if args.out:
        args.out.parent.mkdir(parents=True,exist_ok=True)
        with args.out.open("x") as f:json.dump(doc,f,indent=2); f.write("\n")
    print("all trials matched",ref)


if __name__=="__main__":main()
