"""Route and privacy checks for the zero-copy local sharing probe."""
from __future__ import annotations
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from probe import COUNTERS,prompts
from read_audit import check_routes,diverged,group,verify


def reject(fn):
    try:fn()
    except ValueError:return
    raise AssertionError("unexpectedly accepted invalid probe data")


def synthetic():
    assert not diverged([1],[1,2]) and diverged([1,2],[1,3])
    # Two prompt chunks. The first contributes no last-layer callback.
    # After the first generated token the two decoders select expert 4 at
    # different ranks. Indexing from the beginning would select a prefill.
    row=dict(prompt_eval_count=3,token_ids=[60,61],layers=[0,1,0,1,2,0,1,2],
             routes=[[1,2,0,1],[3,1,1,3],[0,1],[2,3],[2,3],[4,3],[3,2],[4,0]],
             shared_reads=[dict(fetch=9,batch=9,width=1,layer=0,expert=4,step=1,rank=0)])
    other=deepcopy(row)
    other["routes"][5]=[3,4]
    other["token_ids"][0]=72
    other["shared_reads"][0]["rank"]=1
    ref=[row,other]
    for r in ref:check_routes(r,2,3,5,2)
    metrics=dict(rank_outputs=40,accepted_tokens=4,completed=2,max_turn_gap=2,decode_shared_reads=1,
                 decode_misses=1,fetches=9,read_batches=9,pread_calls=27,decode_additional_lanes=1)
    def check(events):
        return verify(ref,metrics,events,lanes=2,layers=3,experts=5,top=2,batch=2,span=1)
    assert check(group(ref))==dict(shared=1,diverged=1,different_ranks=1,different_steps=0,extra_decode_consumers=1)
    other["token_ids"][0]=60
    assert check(group(ref))["diverged"]==0
    for key,value in (("layer",1),("step",0),("expert",3),("width",2),("rank",0)):
        bad=deepcopy(ref)
        bad[1]["shared_reads"][0][key]=value
        reject(lambda:check(group(bad)))
    for idx,ids in ((0,[1,2]),(5,[4,4]),(6,[5,2])):
        bad=deepcopy(row)
        bad["routes"][idx]=ids
        reject(lambda:check_routes(bad,2,3,5,2))
    opts=SimpleNamespace(agents=2,workload="stdin")
    for raw in (b"{}",b'{"prompt":"X"}\n'*2,b'{"prompt":1}\n',b'{"prompt":"x","other":1}\n',
                b'{"prompt":"x"}\n{"prompt":"y"}\n{}\n',b"x"*8193):
        reject(lambda:prompts(opts,BytesIO(raw)))
    print("checked multi-chunk route positions, repeated IDs, prefix divergence and input validation")


def check(summary,n):
    assert summary["agents"]==n and summary["same_tokens_and_routes"] is True
    assert summary["reference"]=="serial offloaded greedy"
    assert set(summary)=={"agents","same_tokens_and_routes","reference","sharing_after_divergence",
                         "eliminated_dispatches","fewer_hits","saved_loads","interleaved","convoy","solo"}
    i,c,b=(summary[k] for k in ("interleaved","convoy","solo"))
    assert summary["sharing_after_divergence"]==bool(c["diverged"])
    assert b["rank_outputs"]==i["rank_outputs"]==c["rank_outputs"]
    assert b["accepted_tokens"]==i["accepted_tokens"]==c["accepted_tokens"]
    assert summary["saved_loads"]==i["fetches"]-c["fetches"]
    assert summary["eliminated_dispatches"]==i["dispatches"]-c["dispatches"]==c["additional_lanes"]
    assert summary["fewer_hits"]==i["hits"]-c["hits"]
    for r in (b,i,c):
        assert set(r)==set(COUNTERS)|{"shared","diverged","different_steps","different_ranks","extra_decode_consumers"}
        assert all(type(x)==int and x>=0 for x in r.values())
        assert r["completed"]==n and r["max_turn_gap"]<=r["turn_gap_limit"]
        assert r["shared"]==r["decode_shared_reads"]<=r["decode_misses"]
        assert r["different_ranks"]<=r["diverged"]<=r["shared"]
        assert r["different_steps"]<=r["diverged"]
        assert r["hits"]+r["fetches"]==r["dispatches"]
        assert r is c or r["shared"]==0


def live():
    path="examples/cues.gguf"
    canary="PRIVATE-SYNTHETIC-CANARY"
    def invoke(args,data=b"",ok=True,model=path):
        run=subprocess.run([sys.executable,"-B","-E","-S","bench/probe.py","--model",model,*args],
                           cwd=ROOT,capture_output=True,input=data,timeout=900)
        raw=(run.stdout+run.stderr).decode()
        assert all(s not in raw for s in (canary,model,"Paris","NaCl:","France:","token_ids","prompt_eval_count"))
        if ok:
            assert run.returncode==0 and not run.stderr,raw
            return json.loads(run.stdout)
        assert run.returncode!=0 and not run.stdout and "Traceback" not in raw
    for args in (["--batch","1"],["--batch","64","--read-span","4","--sweep-turns","32"]):
        result=invoke(["--agents","16","--workload","cues",*args])
        check(result,16)
        assert result["sharing_after_divergence"]
    small=invoke(["--agents","4","--predict","1"])
    check(small,4)
    assert not small["sharing_after_divergence"] and small["convoy"]["decode_misses"]==0
    args=["--workload","stdin","--agents","2","--batch","3","--predict","3"]
    lines=[json.dumps({"prompt":canary+x}).encode()+b"\n" for x in (" left"," right")]
    check(invoke(args,b"".join(lines)),2)
    invoke(args,lines[0]*2,False)
    invoke(args,b'{"prompt":"'+canary.encode()+b'"',False)
    invoke(args,b"".join(lines),False,canary+".gguf")
    invoke(["--max-ranks","1"],ok=False)
    print("16 lanes twice, one-token negative control, private inputs and redacted failures passed")


if __name__=="__main__":
    synthetic()
    if sys.argv[1:]==["--live"]:live()
    elif len(sys.argv)==2:check(json.loads(Path(sys.argv[1]).read_text()),16)
