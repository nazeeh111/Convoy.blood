"""Run the language workload in one private directory, from data to reports."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from fixtures import digest
from language_audit import identity,runtime
from measure import guard
from runtime_matrix import lock_manifest
from shakespeare import ROOT,SHA,corpus,dataset,fingerprint,inputs,need


def run(args,*,trainer=False,allow_failed_parity=False):
    python=[sys.executable,"-B","-u"]
    if not trainer:python+=["-E","-S"]
    print("running",args[0],flush=True)
    p=subprocess.run([*python,*map(str,args)],cwd=ROOT)
    if p.returncode:
        if allow_failed_parity and p.returncode==1:
            from verification import load
            meta,_=load(Path(args[1]))
            counts=meta["checks"]
            if any(counts[k] for k in ("canonical_mismatches","retained_mismatches","prefix_mismatches")):
                print("Branch disagreement recorded. Skipping exact replay.",flush=True)
                return
        raise SystemExit(f"{args[0]} exited with status {p.returncode}")


def prerequisites(o):
    programs=[o.binary,ROOT/"build/llama-server-fd",ROOT/"build/ollama-fd"]
    for path in programs+[ROOT/"build/convoy",ROOT/"build/llama-batch"]:
        need(path.is_file() and os.access(path,os.X_OK),"build the CPU inference and comparison binaries first")
    lib=ROOT/"build/lib"/("libconvoy_counters.dylib" if sys.platform=="darwin" else "libconvoy_counters.so")
    builds=runtime()
    builds.update({"llama-branches":digest(o.binary),**{q.name:digest(q) for q in [*programs[1:],lib]}})
    scripts=["tools/train_cues.py","tools/train_shakespeare.py","bench/shakespeare.py","bench/verification.py",
             "bench/language_audit.py","bench/language_runs.py","bench/branch_oracle.py",
             "bench/verification_budget.py"]
    return dict(version=1,corpus=SHA,binaries=builds,sources={f:digest(ROOT/f) for f in scripts},
                neon=o.neon,reserve_gib=o.reserve_gib,min_free_percent=o.min_free_percent)


def stages(o,source,model,limits,receipt):
    folder=o.folder
    timed=folder/"performance"
    info,_=identity(model,corpus(source))
    need(info["inputs"]==receipt,"training inputs changed")
    flags=["--neon"] if o.neon else []
    common=["--corpus",source]
    run(["bench/language_audit.py",model,folder,*common,*flags,*limits])
    run(["tests/language.py","--folder",folder,*common,*flags])
    run(["bench/language_report.py",folder,"quality"])
    if o.until=="audit":return
    run(["bench/verification.py",folder,"--binary",o.binary,"--model",model,*common,*limits],
        allow_failed_parity=True)
    checks=json.loads((folder/"branches.json").read_text())["checks"]
    if not any(checks[k] for k in ("canonical_mismatches","retained_mismatches","prefix_mismatches")):
        run(["tests/verification.py","--stored",folder])
        run(["bench/verification_budget.py",folder])
        run(["tests/branch_budget.py","--stored",folder])
    else:need(not (folder/"verification.csv").exists(),"unexpected previous branch replay")
    run(["bench/language_report.py",folder,"branches"])
    if o.until=="branches":return
    run(["bench/language_runs.py",model,folder/"reference.json",timed,*common,*limits])
    run(["bench/language_report.py",timed,"timing"])
    run(["tests/language_results.py",timed])
    run(["bench/language_io.py",timed])
    run(["tests/language_io.py",timed])
    run(["tests/effect_plot.py","results/runtime",timed])
    need(digest(model)==info["model"],"model changed during study")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path,help="fresh or matching study output directory")
    p.add_argument("--model",type=Path,help="reuse the trainer's checkpoint and adjacent model.json unchanged")
    p.add_argument("--binary",type=Path,default=ROOT/"build/llama-branches")
    p.add_argument("--corpus",type=Path,help="pinned Tiny Shakespeare file, otherwise fetch once")
    p.add_argument("--until",choices=("audit","branches","timing"),default="timing")
    p.add_argument("--preflight",action="store_true",help="check inputs and prerequisites without training or writing")
    p.add_argument("--neon",action="store_true",help="include opt-in F32 NEON in the route audit only")
    p.add_argument("--reserve-gib",type=int,default=40)
    p.add_argument("--min-free-percent",type=int,default=16 if sys.platform=="darwin" else 0)
    o=p.parse_args()
    if o.reserve_gib<1 or not 0<=o.min_free_percent<=100 or (sys.platform!="darwin" and o.min_free_percent):
        p.error("invalid resource limits")
    if not __debug__:p.error("run with assertions enabled")
    for key in ("model","binary","corpus","folder"):
        path=getattr(o,key)
        if path is None:continue
        need(not path.is_symlink(),"use unlinked paths for the study")
        setattr(o,key,path.absolute())
    if o.folder.exists():
        need(o.folder.is_dir() and (not any(o.folder.iterdir()) or (o.folder/"study.json").is_file()),
             "unrelated output directory")
    guard_root=next(q for q in (o.folder,*o.folder.parents) if q.is_dir())
    for q in (guard_root,Path(tempfile.gettempdir())):guard(q,o.reserve_gib,o.min_free_percent)
    for key in ("OMP_NUM_THREADS","MKL_NUM_THREADS","OPENBLAS_NUM_THREADS","VECLIB_MAXIMUM_THREADS"):
        os.environ[key]="1"
    meta=prerequisites(o)
    raw=corpus(o.corpus)
    receipt=inputs(raw,dataset(raw))
    if o.model:identity(o.model,raw)
    else:
        # Fail before training if a required Python dependency is absent.
        local=ROOT/".local/llama.cpp/gguf-py"
        if local.is_dir():
            os.environ["PYTHONPATH"]=str(local)+os.pathsep+os.getenv("PYTHONPATH","")
        subprocess.run([sys.executable,"-B","-c","import gguf, numpy, torch"],cwd=ROOT,check=True)
    if (o.folder/"study.json").exists():
        previous=o.folder/"study.json"
        need(not previous.is_symlink() and json.loads(previous.read_text())==meta,
             "previous build, data or settings differ")
    run(["tests/language_runs.py"])
    run(["tests/sampled_peak.py"])
    print("prepared",len(raw),"bytes with input fingerprint",fingerprint(receipt),flush=True)
    if o.preflight:return
    o.folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    limits=["--reserve-gib",o.reserve_gib,"--min-free-percent",o.min_free_percent]
    with lock_manifest(o.folder/"study.json",meta):
        with tempfile.TemporaryDirectory(prefix="convoy-text-") as temp:
            data=Path(temp)/"corpus.txt"
            with data.open("xb") as out:out.write(raw)
            model=o.model
            if model is None:
                work=Path(temp)/"target"
                run(["tools/train_shakespeare.py",work,"--corpus",data,*limits],trainer=True)
                model=work/"shakespeare.gguf"
            stages(o,data,model,limits,receipt)
            need(prerequisites(o)==meta,"changed inputs or binaries")
        need(not Path(temp).exists(),"study scratch cleanup failed")


if __name__=="__main__":main()
