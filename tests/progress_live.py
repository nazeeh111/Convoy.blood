"""Read-only progress priority checks on Cues and a locally trained language model.

Compare with frozen independent routes, then check 16 real HTTP replies per
configuration. No ports, timed sweeps, checkpoint copies or output files.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
import doctor
from fixtures import digest
from frontier import from_engine
from measure import guard
from read_audit import require, group, verify
from readstudy import fingerprint

BASE=ROOT/"results/graphs/ready-feedback.json"
STORE=ROOT/"results/trace/frontier/live.json"
TASKS=[doctor.Task(q,bool(i%2)) for i,q in enumerate(doctor.QUESTIONS)]
COUNTERS=("max_turn_gap","turn_gap_limit","rank_outputs","accepted_tokens","fetches",
          "read_batches","decode_shared_reads","adaptive_wait_calls","adaptive_ready_groups",
          "tight_turns","layer_turns","progress_order","ready_groups")


def run(o, name, path, n, ref):
    guard(ROOT,0,o.min_free_percent)
    argv=["--binary",o.binary,"--model",path,"--progress-order","--ready-groups",
          "--slots",4,"--lanes",n,"--ctx",256,"--tokens",8,"--batch",32,
          "--cache-layout","planes" if n%4<2 else "slots"]
    if n%3==0:
        argv.append("--sync")
    x=doctor.options(list(map(str,argv)))
    cap=doctor.Cap(path)
    plan=doctor.inspect(x,cap)
    require(plan["within_limits"] and plan["slots"]==4 and plan["progress_order"], "wrong payload or order")
    lines=[json.dumps(t.body(8,False)) for t in TASKS]
    records,m=doctor.invoke([*doctor.common(x,"engine",path),"--audit-order"],lines,cap=cap)
    doctor.validate(m,x)
    for r,s in zip(records,ref,strict=True):
        require(all(r[k]==v for k,v in s.items()), "rank or token mismatch")
    proof=verify(ref,m,group(records),lanes=n,layers=3,experts=8,top=2,batch=32,span=4,slack=0)
    front=from_engine(records,plan,m,32)
    http=doctor.live(x,TASKS,records,cap)
    require(http["streams"]==16 and http["chat"]==8, "missing HTTP replies")
    def take(stats):
        return {k:stats[k] for k in COUNTERS}
    return dict(name=name,lanes=n,engine=take(m),http=take(http["metrics"]),
                reference=fingerprint(ref),diverged=proof["diverged"],
                observed=front["observed"],aligned=front["aligned"])


def check(doc,base):
    require(doc["reference"]==digest(BASE) and doc["models"]==base["models"],"different reference")
    require(len(doc["runs"])==32 and len(bytes.fromhex(doc["binary"]))==32, "missing program or trials")
    for i,row in enumerate(doc["runs"]):
        name,n=("cues" if i<16 else "language"),1+i%16
        ref=base["references"][name]
        require((row["name"],row["lanes"],row["reference"])==(name,n,fingerprint(ref)), "trial mismatch")
        for s in (row["engine"],row["http"]):
            require(s["progress_order"] and s["ready_groups"] and not s["layer_turns"],"wrong policy")
            require(0<s["max_turn_gap"]<=s["turn_gap_limit"]==n,"missed service deadline")
            require(s["rank_outputs"]==sum(len(k) for r in ref for k in r["routes"]) and
                    s["accepted_tokens"]==sum(len(r["token_ids"]) for r in ref),"different task sizes")
            require(0<=s["decode_shared_reads"]<=s["fetches"]<=4*s["read_batches"], "impossible loads")
            if n==1:
                require(not (s["adaptive_wait_calls"] or s["decode_shared_reads"] or
                             s["adaptive_ready_groups"]), "solo lane shared or waited")
        a,m=row["observed"],row["engine"]
        require(a["loads"]==m["fetches"] and a["batches"]==m["read_batches"] and a["lanes"]==n and
                0<=row["diverged"]<=a["decode_shared_reads"]==m["decode_shared_reads"],"audit mismatch")
        require(a["loads"]-a["same_groups"]==a["replacement_gap"]>=0 and
                a["same_groups"]-a["same_order"]==a["grouping_gap"]>=0 and
                a["same_order"]-row["aligned"]==a["order_delta"],"invalid decomposition")
    print(sum(r["engine"]["rank_outputs"] for r in doc["runs"]), "ranks,",
          sum(r["engine"]["accepted_tokens"] for r in doc["runs"]), "IDs, 512 streams,",
          sum(r["diverged"] for r in doc["runs"]), "of",
          sum(r["engine"]["decode_shared_reads"] for r in doc["runs"]), "diverged",file=sys.stderr)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--binary",type=Path,default=ROOT/"build/convoy")
    p.add_argument("--language",type=Path,help="run fresh checks and print public aggregate JSON on stdout")
    p.add_argument("--min-free-percent",type=int,default=16 if sys.platform=="darwin" else 0)
    o=p.parse_args()
    base=json.loads(BASE.read_text())
    if not o.language:
        check(json.loads(STORE.read_text()),base)
        return
    files={"cues":ROOT/"examples/cues.gguf","language":o.language}
    def identity():
        require(all(f.is_file() and f.stat().st_size==1525408 for f in files.values()),"expected both tiny files")
        hashes={key:digest(f) for key,f in files.items()}
        require(hashes==base["models"],"use the recorded models")
        return dict(reference=digest(BASE),models=hashes,binary=digest(o.binary))
    doc=identity()
    trials=[]
    for name,path in files.items():
        for n in range(1,17):
            trials.append(run(o,name,path,n,base["references"][name]))
            print(name,n,file=sys.stderr,flush=True)
    require(identity()==doc,"inputs changed")
    doc["runs"]=trials
    check(doc,base)
    print(json.dumps(doc,separators=(",",":")))


if __name__=="__main__":
    main()
