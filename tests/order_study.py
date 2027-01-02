"""Record and verify complete dispatch orders on a public, independently routed workload."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"bench"))
from doctor import QUESTIONS, Task, invoke
from fixtures import digest
from frontier import from_engine
from measure import guard
from read_audit import require

REFERENCE=ROOT/"results/graphs/ready-feedback.json"
STORED=ROOT/"results/trace/frontier/cues.jsonl"
FIELDS=("dispatches","hits","fetches","read_batches","max_turn_gap","turn_gap_limit","rank_outputs",
        "completed","accepted_tokens","eviction_assists","merged_fetches","decode_shared_reads")
POLICIES={
    "interleaved":["--mode","interleaved"],
    "fixed":["--read-span","4","--deadline-order"],
    "adaptive":["--ready-groups","--read-span","4"]
}


def cases():
    for n in range(1,17):
        for name in POLICIES:
            yield n,name


def check(r, ref, n, name):
    assert (r["lanes"],r["policy"])==(n,name)
    m=r["metrics"]
    assert set(m)==set(FIELDS) and all(type(v) is int and v>=0 for v in m.values())
    assert m["completed"]==16 and m["accepted_tokens"]==sum(len(s["token_ids"]) for s in ref)
    assert 0<m["max_turn_gap"]<=n==m["turn_gap_limit"]
    assert m["merged_fetches"]==m["fetches"]-m["read_batches"]
    assert m["eviction_assists"] <= m["hits"]
    if name=="interleaved":
        assert m["dispatches"]==sum(len(set(x)) for row in ref for x in row["routes"])
    rows=[dict(s,order_slots=4,order_lanes=n,order_lane=lane,dispatch_order=marks)
          for s,lane,marks in zip(ref,r["assignment"],r["order"],strict=True)]
    doc=from_engine(rows,dict(slots=4,experts=8,layers=3,lanes=n),m,32)
    run=doc["observed"]
    assert run["ranks"]==2726 and doc["requests"]==16
    if n==1:
        assert doc["aligned"]==435 and run["order_delta"]>=0 and run["max_lead"]==0
    assert run["loads"]==doc["aligned"]+sum(run[k] for k in ("replacement_gap","grouping_gap","order_delta"))
    if name=="interleaved":
        assert run["grouping_gap"]==m["merged_fetches"]==m["decode_shared_reads"]==0
    return run


def collect(o, ref, meta):
    require(digest(o.model)==meta["models"]["cues"],"use the pinned Cues model")
    require(not o.out.is_symlink() and not o.out.exists(),"choose a new output")
    suffix="dylib" if sys.platform=="darwin" else "so"
    lib=o.binary.parent/"lib"/("libconvoy_native."+suffix)
    paths=(o.binary,lib,o.model,REFERENCE)
    ids=[digest(p) for p in paths]
    lines=[json.dumps(Task(q,bool(i%2)).body(8,False)) for i,q in enumerate(QUESTIONS)]
    with o.out.open("x") as out:
        print(json.dumps(dict(schema=1, hashes=ids)),file=out,flush=True)
        for n,name in cases():
            guard(o.out.parent,o.reserve_gib,o.min_free_percent)
            args=[o.binary,"engine","--model",o.model,"--lanes",n,"--audit-order","--ctx",256,
                  "--slots",4,"--batch",32,"--timeout-ms",1800000,*POLICIES[name]]
            rows,m=invoke(args,lines)
            for observed,expected in zip(rows,ref,strict=True):
                require(observed["order_slots"]==4 and observed["order_lanes"]==n and all(observed[k]==v for k,v in expected.items()),
                        "slot, token or ordered route mismatch")
            r=dict(lanes=n,policy=name,assignment=[s["order_lane"] for s in rows],
                   metrics={k:m[k] for k in FIELDS},order=[s["dispatch_order"] for s in rows])
            run=check(r,ref,n,name)
            print(json.dumps(r,separators=(",",":")),file=out,flush=True)
            print(n,name,run["loads"],run["same_groups"],run["same_order"],run["max_lead"],flush=True)
    require(ids==[digest(p) for p in paths],"inputs changed during collection")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--binary",type=Path,default=ROOT/"build/convoy")
    p.add_argument("--model",type=Path,default=ROOT/"examples/cues.gguf")
    p.add_argument("--reserve-gib",type=int,default=2)
    p.add_argument("--min-free-percent",type=int,default=16 if sys.platform=="darwin" else 0)
    src=p.add_mutually_exclusive_group()
    src.add_argument("--out",type=Path)
    src.add_argument("--check",type=Path,default=STORED)
    o=p.parse_args()
    if not __debug__ or o.reserve_gib<1 or not 0<=o.min_free_percent<=100:
        p.error("keep assertions enabled and use valid resource limits")
    meta=json.loads(REFERENCE.read_text())
    ref=meta["references"]["cues"]
    if o.out:
        collect(o,ref,meta)
    with (o.out or o.check).open() as f:
        header=json.loads(next(f))
        binary,lib,model,source=header["hashes"]
        assert len(bytes.fromhex(binary))==32 and len(bytes.fromhex(lib))==32
        assert source==digest(REFERENCE) and model==meta["models"]["cues"] and header["schema"]==1
        runs=[(n,name,check(json.loads(line),ref,n,name)) for line,(n,name) in zip(f,cases(),strict=True)]
    assert len(runs)==48
    # The reader can independently recover decoder membership even when
    # different lanes serve the same ordinal on a single fresh read.
    last=json.loads((o.out or o.check).read_text().splitlines()[-1])
    last["metrics"]["decode_shared_reads"]+=1
    try:
        check(last,ref,16,"adaptive")
    except ValueError as err:
        assert "disagrees with engine" in str(err)
    else:
        raise AssertionError("altered decoder sharing count passed")
    for name in POLICIES:
        rows=[r for n,k,r in runs if k==name]
        print(name, [sum(r[k] for r in rows) for k in
                     ("loads","same_groups","same_order","replacement_gap","grouping_gap","order_delta")],
              "at 16",rows[-1])
    print("Verified",sum(r["ranks"] for _,_,r in runs),"rank destinations across all 48 orders")


if __name__=="__main__":
    main()
