"""Match every routed rank and accepted token against independent llama.cpp.

Audit callbacks are enabled only here, never for a throughput comparison.
"""
from __future__ import annotations
import argparse
import scheduling
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from measure import INPUTS, request, digest


def invoke(argv,rows,trace=False):
    env=os.environ.copy()
    if trace: env["CONVOY_TRACE_ROUTES"]="1"
    p=subprocess.run(list(map(str,argv)),input="\n".join(rows)+"\n",text=True,capture_output=True,
                     env=env,timeout=3600)
    if p.returncode: raise RuntimeError((argv,p.returncode,p.stderr[-2048:],p.stdout[-512:]))
    data=sorted(map(json.loads,p.stdout.splitlines()),key=lambda r:r["id"])
    if [r["id"] for r in data]!=list(range(1,len(rows)+1)):raise AssertionError("task loss")
    return data,json.loads(p.stderr.strip().splitlines()[-1])


def fingerprint(items):
    return hashlib.sha256(json.dumps(items,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def oracle(model,prompts,limit,batch):
    result,stats=invoke(["build/llama-batch",model,1,1,batch,256,limit,1],prompts,trace=True)
    out=[]
    for q,r in zip(prompts,result,strict=True):
        assert r["layers"] and r["routes"] and len(r["layers"])==len(r["routes"])
        if str(model)=="examples/cues.gguf":
            expected=dict(INPUTS).get(q[:-1])
            if expected: assert bytes(r["token_ids"]).decode()==expected[:limit],(q,r["token_ids"])
        out.append({k:r[k] for k in ("layers","routes","token_ids")})
    return out,stats


def trial(model,prompts,ref,mode,agents,batch,limit,slots,sync,threads,uncached=False,sweep=0):
    args=["build/convoy","engine","--model",model,"--mode",mode,"--lanes",agents,
          "--audit","--ctx",256,"--batch",batch,"--slots",slots,"--threads",threads,"--timeout-ms",1800000]
    args.extend(scheduling.flags(sweep))
    if sync:args.append("--sync")
    if uncached:args.append("--uncached")
    tasks=[]
    for prompt in prompts:
        body=request("",False)
        body["prompt"]=prompt
        body["options"]["num_predict"]=limit
        tasks.append(json.dumps(body))
    observed,stats=invoke(args,tasks)
    actual=[]
    ranks=0
    for i,(r,target) in enumerate(zip(observed,ref,strict=True)):
        body=r["body"]
        assert r["status"]==200 and body["done"]
        assert body["eval_count"]==len(target["token_ids"])
        if mode=="llama":
            assert body["token_ids"]==target["token_ids"]
            continue
        obs={k:body[k] for k in target}
        for field in target:
            if obs[field]!=target[field]:
                raise AssertionError((mode,agents,i,field,obs[field][:10],target[field][:10]))
        ranks+=sum(map(len,obs["routes"]))
        actual.append(obs)
    scheduling.verify(stats,agents,sweep)
    assert stats["completed"]==len(ref)
    assert stats["rank_outputs"]==ranks
    if mode=="interleaved" or agents==1: assert stats["additional_lanes"]==0
    if mode!="llama":
        assert stats["dispatches"]==stats["fetches"]+stats["hits"]
        assert stats["pread_calls"]>=3*stats["fetches"]
    return dict(mode=mode,agents=agents,batch=batch,slots=slots,sync=sync,threads=threads,uncached=uncached,
                match=fingerprint(actual) if actual else "tokens-only",metrics=stats,
                responses=[x["body"]["response"] for x in observed])


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,default=Path("build/runs/parity.json"))
    parser.add_argument("--model",default="examples/cues.gguf")
    parser.add_argument("--quant",action="store_true",help="use two general-language prompts")
    parser.add_argument("--quick",action="store_true")
    a=parser.parse_args()
    a.out.parent.mkdir(exist_ok=True,parents=True)
    prompts=[cue+":" for cue,_ in INPUTS]
    random.Random(7049).shuffle(prompts)
    limit=12
    if a.quant:
        prompts=["The capital of France is","def fibonacci(n):"]
        limit=3
    batch=16
    sha=digest(a.model)
    oracle_rows,baseline=oracle(a.model,prompts,limit,batch)
    doc=dict(model=sha,independent="stock llama.cpp CPU, one sequence, top-k callback",
             prompts=prompts,reference=fingerprint(oracle_rows),baseline=baseline,
             rank_outputs=sum(len(ids) for r in oracle_rows for ids in r["routes"]),
             token_ids=[r["token_ids"] for r in oracle_rows],trials=[])
    tests=[]
    if a.quant:
        tests=[("convoy",2,8,False,1),("interleaved",2,8,False,1)]
    else:
        for n in ([1,4,16] if a.quick else range(1,17)):
            tests.append(("convoy",n,1 if n%3==1 else 2,n%2==0,1))
        tests.extend([("interleaved",16,2,False,1),("convoy",16,24,False,1),
                      ("convoy",4,1,True,2),("llama",1,1,True,1)])
    for mode,n,slots,sync,threads in tests:
        row=trial(a.model,prompts,oracle_rows,mode,n,batch,limit,slots,sync,threads)
        doc["trials"].append(row)
        print(mode,n,slots,"match",row["metrics"]["decode_shared_reads"],flush=True)
    if not a.quant:assert any(t["metrics"]["decode_shared_reads"]>0 for t in doc["trials"])
    a.out.write_text(json.dumps(doc,indent=2)+"\n")
    print("matched",len(tests),"trials",doc["rank_outputs"],"rank destinations per offloaded trial")


if __name__=="__main__":main()
