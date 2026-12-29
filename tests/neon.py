"""Recompute the F32 tile decision with rational arithmetic."""
import csv
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]


def check(folder):
    raw=folder/"trials.csv"
    info=json.loads((folder/"manifest.json").read_text())
    assert info["timings"]==hashlib.sha256(raw.read_bytes()).hexdigest()
    for file in ("native/f32_neon.hpp","bench/neon.cpp"):
        assert info["sha256"][file]==hashlib.sha256((ROOT/file).read_bytes()).hexdigest()
    assert info["checks"]==7*17*3*4*6
    assert info["outputs"]==sum(range(2,9))*17*(1+3+17)*4*6
    assert info["fallbacks"]==6*9-6+1
    pairs={}
    with raw.open() as f:
        for row in csv.DictReader(f):
            r={k:int(v) for k,v in row.items()}
            key=n,width,rep=r["inputs"],r["cols"],r["pair"]
            assert key not in pairs
            assert r["rows"]==64 and r["tile_first"]==((rep+n)&1)
            elements=64*width*n
            assert r["iterations"]*elements<=2**24<(r["iterations"]+1)*elements
            assert all(d>0 for field,d in r.items() if field.endswith("_ns"))
            pairs[key]=r
    assert len(pairs)==336
    results=[]
    table=[line.split("|")[1:-1] for line in (folder/"REPORT.md").read_text().splitlines()
           if line.startswith("| ") and line[2].isdigit()]
    assert len(table)==14
    for n in range(2,9):
        for metric,index in (("cpu",n-2),("wall",n+5)):
            row=[q.strip() for q in table[index]]
            assert int(row[0])==n
            medians=[]
            wins=0
            for j,w in enumerate((64,256,1024,4096)):
                values=[pairs[n,w,i] for i in range(12)]
                fractions=sorted(Fraction(item["ggml_"+metric+"_ns"],item["tile_"+metric+"_ns"])
                                 for item in values)
                middle=(fractions[5]+fractions[6])/2
                medians.append(middle)
                wins+=sum(x>1 for x in fractions)
                assert abs(float(row[j+1])-float(middle))<=0.0005000001
            if metric=="cpu":
                product=math.prod(medians)
                eligible=product>=Fraction(11,10)**4 and min(medians)>=Fraction(98,100) and wins>24
                assert math.isclose(float(row[5]),float(product)**.25,abs_tol=.0005000001)
                assert row[6]==f"{wins}/48" and row[7]==("yes" if eligible else "no")
                if eligible:results.append(n)
            else:assert row[5]==f"{wins}/48"
    print("verified 336 paired NEON timings and eligibility at",results)


def live():
    import subprocess
    from parity import invoke
    from prompt_reference import independent,required,shape
    model="examples/cues.gguf"
    prefix=["build/convoy","inspect","--model",model]
    def inspect(*opts):
        return json.loads(subprocess.check_output([*prefix,*opts],text=True))
    initial=inspect()
    assert not initial["f32_neon"]
    denied=subprocess.run([*prefix,"--mode","llama","--f32-neon"],capture_output=True,text=True)
    assert denied.returncode==2 and "own kernels" in denied.stderr
    if not initial["f32_neon_available"]:
        unavailable=subprocess.run([*prefix,"--f32-neon"],capture_output=True,text=True)
        assert unavailable.returncode==3 and not json.loads(unavailable.stdout)["within_limits"]
        print("unsupported build rejects NEON before allocation")
        return
    assert inspect("--f32-neon")["within_limits"]
    prompts=["France:","NaCl:","17+25:","Copper:"]*4
    requests=[json.dumps(dict(model="convoy",prompt=q,raw=True,stream=False,
                              options=dict(temperature=0,num_predict=6))) for q in prompts]
    for batch,lanes,mode in ((1,1,"convoy"),(64,1,"interleaved"),(64,16,"convoy")):
        observed=independent(model,prompts,batch,6)
        # Non-final one-token prefill chunks expose an empty final-layer
        # callback in the reference. Check its exact location before removal.
        for prompt,record in zip(prompts,observed,strict=True):
            assert shape(prompt,record,batch,6)==sum(not row for row in record["routes"])
        truth=[required(r) for r in observed]
        for enabled in (False,True):
            args=["build/convoy","engine","--model",model,"--mode",mode,"--ctx",256,
                  "--audit","--batch",batch,"--lanes",lanes,"--timeout-ms",600000]
            if enabled:args.append("--f32-neon")
            actual,stats=invoke(args,requests)
            assert stats["completed"]==len(prompts) and stats["f32_neon"]==enabled
            assert 0<=stats["neon_vectors"]<=3*stats["rank_outputs"]
            assert bool(stats["neon_vectors"])==(enabled and batch>1)
            for row,ref in zip(actual,truth,strict=True):
                assert row["status"]==200 and row["body"]["done"]
                assert ref=={k:row["body"][k] for k in ref}
            print(batch,lanes,mode,enabled,stats["rank_outputs"],"ranks,",stats["neon_vectors"],"NEON vectors")


if __name__=="__main__":
    if sys.argv[1:]==["--live"]:live()
    else:check(Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/"results/neon")
