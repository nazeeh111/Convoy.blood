"""Calibration selection, separate workloads and resumable capacity comparisons."""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from capacity import BACKENDS,PROMPTS,LIMIT,receive,validate_reference
from capacity_report import read,outputs,aggregate
import capacity_tuning as auto
from fixtures import digest,F32
from measure import INPUTS,guard

PAIRS={(s,m) for s,arms in BACKENDS.items() for m in arms}


def reject(call):
    try:call()
    except (ValueError,FileNotFoundError):return
    raise AssertionError("bad calibration accepted")


def unit():
    assert not set(PROMPTS).intersection(auto.prompts(False))
    assert not {q+":" for q,_ in INPUTS[:16]}.intersection(auto.prompts(True))
    assert [len(INPUTS[i][1]) for i in auto.CUES].count(1)==1
    schedule=list(auto.plan(PAIRS,16,2))
    assert len(schedule)==100 and len({c for c,tasks in schedule})==100
    assert sum(len(t) for c,t in schedule)==450
    assert len(list(auto.plan(PAIRS,1,2)))==50
    assert {n for (_,_,n,_,_),_ in auto.plan(PAIRS,4,1)}=={1,4}
    orders={}
    rows=[]
    for (s,m,n,r,k),ids in schedule:
        assert len(set(ids))==n and min(ids)>=0 and max(ids)<8
        assert orders.setdefault((r,n),ids)==ids
        t=1+auto.SETTINGS[m].index(k)
        rows.append(dict(scope=s,mode=m,agents=n,repeat=r,tuning=k,order=ids,matches=n,stats=dict(elapsed_ns=t)))
    chosen=auto.select(PAIRS,16,2,rows)
    assert all(chosen[s][m]==auto.SETTINGS[m][0] for s,m in PAIRS)
    reject(lambda:auto.select(PAIRS,16,2,rows[:-1]))
    reject(lambda:auto.select(PAIRS,16,2,rows+[rows[0]]))
    for row in rows:
        if row["stats"]["elapsed_ns"]==1:row["matches"]=0
    chosen=auto.select(PAIRS,16,2,rows)
    assert all(chosen[s][m]==auto.SETTINGS[m][1] for s,m in PAIRS)
    altered=deepcopy(rows)
    altered[0]["order"]=[]
    reject(lambda:auto.select(PAIRS,16,2,altered))
    print("100 deterministic calibration trials, separate task sets and selection controls")


def early():
    class Stream(list):
        status=200
        def start(self,path,body):return self
    def sse(ids,pred=2):
        final=dict(content="7",tokens=ids,stop=True,stop_type="eos",
                   timings=dict(prompt_n=6,cache_n=0,predicted_n=pred))
        return Stream([b"data:"+json.dumps(final).encode()+b"\n"])
    for ids in ([55],[55,257]):
        row=receive(sse(ids),"llama-server",0)
        assert row["tokens"]==1 and row["ids"]==[55]
    reject(lambda:receive(sse([55,257,99]),"llama-server",0))
    for name,count in (("ollama",2),("convoy",1),("interleaved",1)):
        reply=dict(response="7",done=True,done_reason="stop",prompt_eval_count=6,eval_count=count)
        assert receive(Stream([json.dumps(reply).encode()]),name,0)["tokens"]==1
    sample=dict(task=0,text="7",tokens=1,prefill=6,ids=[55])
    validate_reference([sample],count=1)
    reject(lambda:validate_reference([dict(sample,ids=[])],count=1))
    reject(lambda:validate_reference([dict(sample,tokens=0,ids=[],text="")],count=1))
    print("early EOS excluded on native and Ollama replies")


def stored(folder):
    """Independently reconstruct the pinned Cues replies and rate winners."""
    meta,rows=read(folder,False)
    assert meta["model"]==F32.sha and meta["model_bytes"]==F32.size and meta["cue_check"]
    assert len(rows)==112 and sum(r["matches"] for r in rows)==952
    assert {(r["scope"],r["mode"],r["agents"]) for r in rows}=={
        (s,m,n) for s,m in PAIRS for n in range(1,17)}
    files=auto.paths(folder,False)
    raw=[json.loads(line) for line in files["trials"].read_text().splitlines()]
    assert len(raw)==50 and sum(r["matches"] for r in raw)==225
    for trials,indices in ((raw,auto.CUES),(rows,range(16))):
        for r in trials:
            assert len(r["samples"])==r["agents"]
            for response in r["samples"]:
                expected=INPUTS[indices[response["task"]]][1][:LIMIT]
                assert response["tokens"]==len(expected.encode())
                if response["text"] is not None:assert response["text"]==expected
                if response["ids"] is not None:assert response["ids"]==list(expected.encode())
            assert r["stats"]["completed"]==r["agents"]
    assert {p["tokens"] for r in raw for p in r["samples"]}=={1,2,3}
    winner=json.loads(files["selection"].read_text())
    for s,m in PAIRS:
        times={}
        for key in auto.SETTINGS[m]:
            trials=[r for r in raw if (r["scope"],r["mode"],r["tuning"])==(s,m,key)]
            assert sorted(r["agents"] for r in trials)==[1,8] and all(r["matches"]==r["agents"] for r in trials)
            # All choices completed the same number of correct tasks.
            times[key]=trials[0]["stats"]["elapsed_ns"]*trials[1]["stats"]["elapsed_ns"]
        assert winner[s][m]==min(times,key=times.get)
    assert len(list(aggregate(meta,rows)))==112
    assert "112 of 112" in outputs(folder,False)["REPORT.md"]
    print("7 independently selected settings, 225 calibration and 952 evaluation replies checked")


def integration(args):
    model=ROOT/F32.label
    source=model.stat()
    assert source.st_size==F32.size and digest(model)==F32.sha and LIMIT==3
    guard(Path(tempfile.gettempdir()),args.reserve_gib,args.min_free_percent)
    with tempfile.TemporaryDirectory(prefix="convoy-config-") as temp:
        folder=Path(temp)/"capacity"
        argv=[sys.executable,"-B","-E","-S","bench/capacity.py",F32.label,
              "--out",str(folder),"--agents",*map(str,range(1,17)),"--cue-check","--calibrate",
              "--calibration-repeats","1","--reserve-gib",str(args.reserve_gib),
              "--min-free-percent",str(args.min_free_percent)]
        draft=subprocess.check_output([*argv,"--plan-only"],text=True)
        plan=json.loads(draft)
        assert plan["metadata_only"] and plan["calibration_trials"]==50 and not folder.exists()
        assert plan["evaluation_trials"]==112 and plan["evaluation_requests"]==952
        assert plan["calibration_requests"]==225 and plan["reference_requests"]==48
        assert plan["offload_requests"]==4*136+14*9
        assert plan["offload_logical_payload_upper_bytes"]==(4*136+14*9)*256*3*2*49152
        assert str(ROOT) not in draft and str(temp) not in draft
        print("metadata planning completed before the first output write",flush=True)
        if args.stored:
            # All restart and mutation checks operate on disposable copies.
            # Only use a complete, independently verified, same-build run.
            folder.mkdir()
            # A live run keeps its empty advisory lock beside the receipts.
            # It is never distributed with a recorded study.
            (folder/".capacity.lock").touch(mode=0o600,exist_ok=False)
            paths=[args.stored/name for name in ("reference.json","sweep.manifest.json","sweep.jsonl")]
            for path in [*paths,*auto.paths(args.stored,False).values()]:
                auto.private(path)
                assert path.stat().st_size<=1<<20
                with (folder/path.name).open("xb") as f:f.write(path.read_bytes())
        else:
            subprocess.run(argv,check=True,timeout=14400)
        stored(folder)
        files=auto.paths(folder,False)
        assert all(str(ROOT).encode() not in f.read_bytes() and str(temp).encode() not in f.read_bytes()
                   for f in folder.iterdir() if f.is_file())
        saved={p.name:digest(p) for p in folder.iterdir()}
        rerun=subprocess.run(argv,capture_output=True,text=True,check=True,timeout=180)
        assert "112 previous trials verified" in rerun.stdout and "50 previous trials verified" in rerun.stdout
        assert saved=={p.name:digest(p) for p in folder.iterdir()}
        # Corrupt just this test's private data. Both the reader and the
        # resumed process must stop without modifying the prior sweep.
        for key in ("trials","selection","stock"):
            path=files[key]
            original=path.read_bytes()
            path.write_bytes(original+b" ")
            reject(lambda:read(folder,False))
            failed=subprocess.run(argv,capture_output=True,timeout=180)
            assert failed.returncode and b"calibration file changed" in failed.stderr
            assert saved["sweep.jsonl"]==digest(folder/"sweep.jsonl")
            path.write_bytes(original)
        assert len(read(folder,False)[1])==112
    assert not Path(temp).exists() and digest(model)==F32.sha
    assert (source.st_ino,source.st_mtime_ns,source.st_nlink)==(
        model.stat().st_ino,model.stat().st_mtime_ns,model.stat().st_nlink)
    print("7 paths at all 16 counts, 225 tuning and 952 evaluation responses, 3 drift refusals")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--live",action="store_true")
    p.add_argument("--stored",type=Path,help="check a complete Cues calibration directory")
    p.add_argument("--reserve-gib",type=int,default=40)
    p.add_argument("--min-free-percent",type=int,choices=range(101),metavar="PERCENT",
                   default=16 if sys.platform=="darwin" else 0)
    args=p.parse_args()
    if args.reserve_gib<1:p.error("positive storage reserve required")
    if args.min_free_percent and sys.platform!="darwin":p.error("memory guard requires Darwin")
    if not __debug__:p.error("keep assertions enabled")
    unit()
    early()
    if args.stored:stored(args.stored)
    if args.live:integration(args)
