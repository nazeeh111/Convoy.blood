"""Test logical-load limits on anonymous, bundled and live engine inputs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
import headroom


def invoke(*flags,raw=None,env=None):
    with tempfile.TemporaryDirectory() as tmp:
        p=subprocess.run([ROOT/"convoy","replay",*map(str,flags),"--json"],cwd=tmp,input=raw,env=env,
                         capture_output=True,timeout=900)
        assert p.returncode==0,p.stderr[-500:]
        assert not list(Path(tmp).iterdir())
        result=json.loads(p.stdout)
        def check(obj,path=()):
            if isinstance(obj,dict):
                for k,value in obj.items():
                    assert k not in ("routes","prompt","keys","response")
                    if k=="token_ids":
                        # Live audit reports the count, never the generated sequence.
                        assert path==("audit",) and type(value) is int and value>=0
                    check(value,(*path,k))
            elif isinstance(obj,list):
                for v in obj:
                    check(v,path)
        check(result)
        return result


def verify(result):
    bound = result["load_bound"]
    stats = list(bound["cohorts"])
    totals = ("distinct","baseline","lower","aligned","attainable","pairs")
    c=bound["capacity"]
    assert c["individual"]<=c["lower"]<=c["upper"]<=c["aligned"]<=c["distinct"]
    assert c["exact"]==(c["lower"]==c["upper"])
    assert all(c[k]==max(w["capacity"][k] for w in stats) for k in
               ("lower","upper","aligned","individual","distinct"))
    for k in totals:
        assert bound[k]==sum(w[k] for w in stats)
    assert sum(w["tasks"] for w in stats)==result["active"]
    assert len(stats)==result["waves"]
    assert 0<bound["distinct"]<=bound["baseline"]<=bound["lower"]<=bound["upper"]<=bound["aligned"]
    best = min(v["loads"] for p in result["costs"].values() for v in p.values())
    assert bound["best_observed"]==best
    assert bound["upper"]==min(best,bound["attainable"])
    for p,v in bound["adaptive"].items():
        assert result["costs"][p]["adaptive"]["loads"]==v["loads"]
        assert 0<=v["achievable_saving"]<=v["maximum_saving"]<v["loads"]
        assert v["loads"]-v["achievable_saving"]==bound["upper"]
        assert v["loads"]-v["maximum_saving"]==bound["lower"]
    for wave in stats:
        if wave["reason"]=="evaluated":
            n=wave["tasks"]
            assert wave["pairs"]==n*(n-1)//2
            assert wave["lower"]==max(wave["baseline"],wave["projection"],
                                      wave["distinct"]+wave["capacity"]["lower"]-result["slots"])
        elif wave["reason"] in ("single","closed"):
            assert wave["lower"]==wave["attainable"] and not wave["pairs"]
        else:
            assert wave["reason"] in ("work","size") and wave["baseline"]==wave["lower"]
    return bound


def sample(native):
    flags=("--example","capacity","--include-prefill","--bounds")
    plan=invoke(*flags,"--plan")
    assert plan["work"]["bounds"]["states"]==7225 and plan["status"]=="plan"
    assert plan["work"]["bounds"]["planned_pairs"]==1
    clean=invoke(*flags)
    proof=verify(clean)
    assert [proof[k] for k in ("baseline","lower","upper","best_observed")]==[427,437,443,571]
    assert proof["capacity"]["lower"]==proof["capacity"]["upper"]==83
    assert "load_bound" not in invoke(*flags[:-1])
    at_limit=verify(invoke(*flags,"--slots",83))
    assert at_limit["lower"]==at_limit["upper"]==318 and at_limit["aligned"]>318
    short=verify(invoke(*flags,"--slots",82))
    assert short["lower"]>318
    via_file=invoke("--audit-log",ROOT/"results/capacity/first.jsonl","--experts",224,"--lanes",2,
                    "--include-prefill","--bounds")
    assert clean==via_file
    if native:
        other=invoke(*flags,"native")
        other["load_bound"]["evaluator"]="python"
        assert other==clean
    print("Capacity fixture bounded at 437–443. Aligned example, file and selected evaluators agree.",flush=True)


def synthetic():
    def lane(keys,decode):
        return dict(experts=4,prompt=[[[k]] for k in keys],decode=[[[k]] for k in decode])
    records=[lane([0],[]),lane([3],[]),lane([1,2],[2,3,0]),lane([0],[1,3]),lane([1,1,2],[1,3])]
    args=("--selections","-","--lanes",2,"--slots",1,"--bounds","--ready-groups")
    data=b"".join((json.dumps(q)+"\n").encode() for q in records)
    decoder=invoke(*args,raw=data)
    d=verify(decoder)
    assert decoder["active"]==3 and len(d["cohorts"])==2
    assert d["cohorts"][0]["wave"]==2 and d["cohorts"][1]["wave"]==3
    full=invoke(*args,"--include-prefill","--chunk",1,"--explain",raw=data)
    f=verify(full)
    assert full["active"]==5 and len(f["cohorts"])==3 and f["cohorts"][-1]["reason"]=="single"
    dense=invoke("--selections","-","--include-prefill","--slots",4,"--bounds",raw=data)
    perfect=verify(dense)
    assert perfect["lower"]==perfect["upper"]==4 and perfect["pairs"]==0
    # A large pair must not accidentally cause a high-cost search in --plan.
    big=[lane([0],[0,1,2,3]*256)]*2
    stream=b"".join((json.dumps(q)+"\n").encode() for q in big)
    check=invoke(*args,"--plan",raw=stream)
    assert check["work"]["bounds"]["planned_pairs"]==0
    # Opposite order with one slot has a loose distinct-key floor.
    rows=[[[0],[1],[0],[1]],[[1],[0],[1],[0]]]
    settings=dict(layers=1,slots=1,experts=4,effective_span=1,lanes=2)
    old=headroom.PYTHON_STEPS
    try:
        headroom.PYTHON_STEPS=0
        small=headroom.measure([rows],settings,"python")
        assert not small["pairs"] and small["cohorts"][0]["reason"]=="work"
    finally:
        headroom.PYTHON_STEPS=old
    print("Preserved original wave numbers, including empty decoder waves. Resource and all-fit cases passed.")


def live():
    common=("--model",ROOT/"examples/cues.gguf","--prompts",ROOT/"examples/workload.json",
            "--tokens",4,"--batch",32,"--lanes",2,"--slots",4,"--include-prefill","--ready-groups","--bounds")
    plan=invoke(*common,"--plan")
    assert plan["work"]["replay"]["bounds"]=="python" and "replay" not in plan
    running=invoke(*common)
    bound=verify(running["replay"])
    assert bound["capacity"]["slot_bytes"]==running["plan"]["slot_bytes"]
    assert running["audit"]["observed_ranks"]==running["replay"]["ranks"]
    assert running["http"]["streams"]==running["replay"]["active"]==5
    print("Live Cues",running["audit"]["observed_ranks"],"ranks, five streams, replay loads",
          bound["lower"],bound["upper"],flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--compiled",action="store_true")
    p.add_argument("--live",action="store_true")
    args=p.parse_args()
    if not __debug__:
        p.error("enable assertions")
    synthetic()
    sample(args.compiled)
    if args.live:
        live()
