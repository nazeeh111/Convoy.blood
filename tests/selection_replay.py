"""Round trip anonymous top-k arrays, including release receipts and unfamiliar shapes."""
from __future__ import annotations

import argparse
from io import BytesIO
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
import route_lab as lab
import selection_input as reader
import policy_model as pm


def encode(records):
    return b"".join((json.dumps(item,separators=(",",":"))+"\n").encode() for item in records)


def rejected(f,*a):
    try:
        f(*a)
    except ValueError:
        return
    raise AssertionError("invalid selections accepted")


def parser_checks():
    ok = dict(experts=6,prompt=[[[0,2],[1,3]],[[2,4],[0,3]]],decode=[[[4,3],[5,0]]])
    raw = encode([ok])
    traces,shape = reader.read(BytesIO(raw))
    one, = traces
    assert one.routes==[(0,2,2,4),(1,3,0,3),[4,3],[5,0]]
    assert one.prefill==2 and one.levels==[0,1,0,1] and one.top==2
    assert shape==dict(layers=2,top_k=2,experts=6)
    unsafe = [b"", b"\xff", b"null", b"{", b"NaN", b"[", raw.replace(b'{"experts"',b'{"experts":6,"experts"'),
              raw*17,b" "*(reader.MAX_BYTES+1),encode([dict(ok,experts=True)]),
              encode([dict(ok,experts=0)]),encode([dict(ok,experts=2**32)]),encode([dict(ok,text="private")]),
              encode([dict(ok,prompt=None)]),encode([dict(ok,prompt=[],decode=[])]),
              encode([ok,dict(ok,experts=7)]),encode([ok,dict(experts=6,prompt=[],decode=[[[0]]])])]
    for malformed in ([[0,1],[2,2]], [[0,1],[2,6]], [[0,1],[2,False]], [[0,1],[2,"3"]],
                      [[0,1],[2,3.0]], [[0,1],[-1,3]], [[0,1],[2]], [[0,1]], [], {}, [[{},1],[1,2]]):
        unsafe.append(encode([dict(ok,decode=[malformed])]))
    for text in unsafe:
        rejected(reader.read,BytesIO(text))
    for chunk in (-1,0,65,False):
        rejected(reader.read,BytesIO(raw),chunk)
    source=reader.read(BytesIO(encode([dict(ok,prompt=[])])))
    rejected(lambda:lab.selections(source,1,4,4,100,include_prefill=True))
    print(len(unsafe),"malformed or oversized streams rejected. Rank and chunk bounds enforced.")


def variable():
    rng=random.Random(305183)
    work=0
    for n in range(1,17):
        # None of these cases assumes a power-of-two expert count.
        depth=1+n%5
        top=1+(n-1)%16
        experts=2*top+3
        chunk=1+n%6
        records=[]
        for i in range(n):
            def tensors(count):
                return [[rng.sample(range(experts),top) for _ in range(depth)] for _ in range(count)]
            records.append(dict(experts=experts,prompt=tensors(1+(i*11+n)%13),decode=tensors((i+n)%4)))
        tasks,shape=reader.read(BytesIO(encode(records)),chunk)
        for row,t in zip(records,tasks,strict=True):
            assert t.prefill==depth*((len(row["prompt"])+chunk-1)//chunk)
            assert len(t)==t.prefill+depth*len(row["decode"])
            for j,ids in enumerate(row["prompt"]):
                ix=(j//chunk)*depth
                for layer,k in enumerate(ids):
                    off=(j%chunk)*top
                    assert list(t.routes[ix+layer][off:off+top])==k
            assert t.routes[t.prefill:]==[s for token in row["decode"] for s in token]
        plan=lab.selections((tasks,shape),n,5,4,100,ready=True,include_prefill=True,plan_only=True)
        expected=sum((len(q["prompt"])+len(q["decode"]))*depth*top for q in records)
        assert plan["ranks"]==expected and plan["work"]["grid_ranks"]==expected*90
        _,metrics,times=pm.simulate(tasks,depth,"rotating",pm.policies(4,100,True,True)["adaptive"],5)
        assert metrics["rank_outputs"]==expected and metrics["max_turn_gap"]<=n
        assert all(0<a<=b for a,b in zip(times["first_output"],times["completion"],strict=True))
        work+=expected
    print(f"Preserved {work:,} ranks from 1–16 lanes and 1–16 experts per position, including partial chunks.")


def cli(*options, data=None, cwd=ROOT, fail=False):
    p=subprocess.run([ROOT/"convoy","replay",*map(str,options),"--json"],cwd=cwd,input=data,
                     capture_output=True,timeout=5400)
    assert b"PRIVATE" not in p.stderr+p.stdout and b"Traceback" not in p.stderr, p.returncode
    if fail:
        assert p.returncode and not p.stdout
        return
    assert p.returncode==0,p.stderr[-256:]
    assert all(k not in p.stdout for k in (b'"routes":',b'"token_ids":',b'"prompt":',b'"state":'))
    return json.loads(p.stdout)


def examples():
    a=dict(experts=6,prompt=[[[0,2],[1,3]],[[2,4],[0,3]]],decode=[[[4,3],[5,0]]])
    b=dict(experts=6,prompt=[[[1,4],[2,3]]],decode=[[[0,2],[0,1]]])
    raw=encode([a,b])
    with tempfile.TemporaryDirectory() as tmp:
        args=("--include-prefill","--ready-groups","--explain")
        plan=cli("--selections","-",*args,"--plan",data=raw,cwd=tmp)
        assert plan["status"]=="plan" and "costs" not in plan and "explanation" not in plan
        assert plan["work"]["grid_ranks"]==1800
        result=cli("--selections","-",*args,data=raw,cwd=tmp)
        assert result["prefill_ranks"]==12 and result["decode_ranks"]==8 and len(result["explanation"])==4
        assert result["chunk"]==64 and result["tasks"]==result["active"]==2
        loc=Path(tmp)/"PRIVATE.jsonl"
        loc.write_bytes(raw)
        assert cli("--selections",loc,*args,cwd=tmp)==result
        one=cli("--selections",loc,*args,"--chunk",1,cwd=tmp)
        assert one["ranks"]==20 and one["chunk"]==1 and one["costs"]!=result["costs"]
        for options in (("--selections","-","--experts",6),("--selections","-","--archive","olmoe"),
                        ("--selections","-","--chunk",3),("--example","cues","--trace-dir",tmp),
                        ("--archive","olmoe","--trace-dir",tmp),("--selections",Path(tmp)/"PRIVATE")):
            cli(*options,cwd=tmp,data=raw,fail=True)
        cli("--selections","-",cwd=tmp,data=encode([dict(a,secret="PRIVATE")]),fail=True)
        assert loc.read_bytes()==raw and list(Path(tmp).iterdir())==[loc]
    empty=dict(a,decode=[])
    d=cli("--selections","-","--lanes",2,data=encode([empty,empty,empty,b]))
    assert d["active"]==1 and d["waves"]==1 and d["tasks"]==4 and d["ranks"]==4
    assert cli("--selections","-",data=encode([empty]))["status"]=="empty"
    pre=cli("--selections","-","--include-prefill",data=encode([empty]))
    assert pre["active"]==1 and pre["ranks"]==8 and pre["decode_ranks"]==0
    print("Stdin and file replays agree. No private field or input path in the report.")


def public():
    ref=json.loads((ROOT/"results/graphs/deadline-feedback.json").read_text())["references"]
    for name,rows in ref.items():
        if name not in ("language","cues"):
            continue
        imported=[]
        for row in rows:
            data=row["routes"]
            start=lab.prefill_rows(row["prompt_eval_count"],32,3)
            # Keep the observed final prompt position as context for rows
            # ending at the first sample. The decode-only run skips it.
            last=[x[-2:] for x in data[start-3:start]]
            imported.append(dict(experts=8,prompt=[last],decode=[data[i:i+3] for i in range(start,len(data),3)]))
        new=cli("--selections","-","--ready-groups",data=encode(imported))
        original=lab.example(name,8,4,4,100,ready=True)
        assert new.pop("geometry")==dict(layers=3,experts=8,top_k=2)
        assert new==original
        print("Exact reproduction of",name,new["ranks"],"recorded decoder ranks and all policy costs.")


def archives(root,folder):
    # Compare live command output on actual archive bytes to released compiled runs.
    runs=json.loads((folder/"starts.json").read_text())["trials"]
    for name,n in (("olmoe",16),("granite",12)):
        args=("--archive",name,"--trace-dir",root,"--lanes",n,"--slots",8,"--include-prefill","--ready-groups")
        plan=cli(*args,"--plan")
        result=cli(*args)
        assert plan["work"]["grid_ranks"]==result["ranks"]*90
        count=0
        for r in runs:
            if r["model"]!=name or r["offset"]:
                continue
            assert result["ranks"]==r["ranks"]
            point=result["costs"][r["profile"]][r["policy"]]
            assert point["slowest_ns"]==max(r["finish"]) and point["slowest_prefill_ns"]==max(r["first"])
            assert point["elapsed_ns"]==r["elapsed"]
            assert all(point[k]==r[k] for k in ("batches","loads","hits","read_ns","idle_ns","wait_ns","gap"))
            assert point["all_shared_loads"]==r["shared"]["all_shared"]
            assert point["mixed_loads"]==r["shared"]["mixed"]
            assert point["shared_loads"]==r["shared"]["decoder_shared"]
            assert point["prefill_shared_loads"]==r["shared"]["prompt_shared"]
            count+=1
        assert count==72
        print(name,"live CLI matched",count,"compiled runs.",flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--routes",type=Path)
    p.add_argument("--receipts",type=Path,default=ROOT/"results/trace/prompts")
    args=p.parse_args()
    if not __debug__:
        p.error("enable assertions")
    parser_checks()
    variable()
    examples()
    public()
    if args.routes:
        archives(args.routes,args.receipts)
