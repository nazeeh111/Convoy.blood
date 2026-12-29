"""Check matched scheduling, measurement boundaries and safe resumption."""
from collections import Counter,defaultdict
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
import runtime_matrix as matrix


def reject(function):
    try:function()
    except (ValueError,OSError):return
    raise AssertionError("invalid observation or destination was accepted")


def check_plan():
    doc,examples,demand=matrix.reference()
    assert len(doc["reference"])==len(examples)==128
    assert sum(demand)==6909
    policies=["interleaved","single","grouped"]
    arms=[m+x for m in policies for x in ("","-neon")]
    assert matrix.arms("server")==arms+["llama-server","ollama"]
    assert matrix.arms("engine")==arms+["llama-batch"]
    originals={(r["repeat"],r["agents"]):r["order"]
               for r in map(json.loads,(matrix.TUNING/"trials.jsonl").read_text().splitlines())}
    counts=Counter()
    inputs=defaultdict(Counter)
    invocations={}
    for block in range(4):
        for case in matrix.case_plan(block):
            scope,arm,n,j,order=case
            assert block==j and n in range(1,17)
            assert order==originals[block,n]
            assert sorted(order)==list(range(block*32,block*32+32))
            counts[scope,arm,n,block]+=1
            inputs[scope,arm,n].update(order)
            mode,cmd=matrix.command(case)
            assert not any(s.startswith("/") for s in cmd)
            assert cmd.count(matrix.base.LABEL)==1
            key=scope,arm,n
            assert invocations.setdefault(key,cmd)==cmd
            if arm not in arms:continue
            assert mode==("interleaved" if arm.startswith("interleaved") else "convoy")
            assert cmd[cmd.index("--mode")+1]==mode and "--sync" in cmd
            assert cmd[cmd.index("--ctx")+1]=="256"
            assert cmd[cmd.index("--slots")+1]=="4"
            assert cmd[cmd.index("--batch")+1]=="64"
            assert cmd[cmd.index("--window-us")+1]=="0"
            assert cmd[cmd.index("--threads")+1]=="1"
            assert ("--read-span" in cmd)==arm.startswith("grouped")
            assert ("--f32-neon" in cmd)==arm.endswith("-neon")
    expected={(s,a,n,b) for s in ("server","engine") for a in matrix.arms(s)
              for n in range(1,17) for b in range(4)}
    assert set(counts)==expected and set(counts.values())=={1}
    for k,c in inputs.items():
        assert c==Counter(range(128))
        s,a,n=k
        if a in policies:assert invocations[s,a+"-neon",n]==invocations[k]+["--f32-neon"]
    print(len(counts),"planned runs,",len(inputs),"cells, four blocks, equal tasks and matched flags")
    return examples,demand


def check_reads(examples,demand):
    # Exercise the new compact reader using real, already published observations.
    # No timing records are created by this test.
    seen=set()
    with (matrix.TUNING/"trials.jsonl").open() as f:
        for line in f:
            obs=json.loads(line)
            key=obs["scope"],obs["arm"]
            if key in seen:continue
            seen.add(key)
            row={k:obs[k] for k in ("scope","agents","repeat","order","stats","idle","cmd")}
            row["arm"]={"convoy":"single","span4":"grouped"}.get(obs["arm"],obs["arm"])
            row["samples"]=[[s[k] for k in matrix.FIELDS] for s in obs["samples"]]
            if row["arm"] not in matrix.UPSTREAM:
                row["stats"].update(f32_neon=False,neon_vectors=0)
            case=tuple(row[k] for k in ("scope","arm","agents","repeat","order"))
            unpacked=matrix.validate(row,case,examples,demand)
            assert unpacked["samples"]==obs["samples"]
            for field,bad in (("first_ns",-1),("tokens",0),("prefill",0),("text","ABCXXY")):
                copy=deepcopy(row)
                copy["samples"][0][matrix.FIELDS.index(field)]=bad
                reject(lambda:matrix.validate(copy,case,examples,demand))
            corrupt=deepcopy(row)
            corrupt["cmd"].append("--f32-neon")
            reject(lambda:matrix.validate(corrupt,case,examples,demand))
    assert len(seen)==9
    print("rechecked all nine original arms and rejected 45 corrupted records")


def check_files(examples,demand):
    with tempfile.TemporaryDirectory(prefix="convoy-log-test-") as tmp:
        folder=Path(tmp)
        receipt=folder/"manifest.json"
        first=folder/"block1.jsonl"
        second=folder/"block2.jsonl"
        test_meta={"test":"storage"}
        with matrix.lock_manifest(receipt,test_meta):
            child=subprocess.run([sys.executable,"-B","-E","-S","-c",
                "import fcntl,sys\nf=open(sys.argv[1])\ntry:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)\n"
                "except BlockingIOError:sys.exit(0)\nsys.exit(1)",str(receipt)],timeout=120)
            assert child.returncode==0
            parts=matrix.records(folder,examples,demand,complete=False)
            assert len(parts)==4 and all(not rows for p,plan,rows in parts)
            reject(lambda:matrix.records(folder,examples,demand,complete=True))
        with matrix.lock_manifest(receipt,test_meta):pass
        def mismatch():
            with matrix.lock_manifest(receipt,{"test":"changed"}):pass
        reject(mismatch)
        with matrix.append_part(second) as f:f.write("{}\n")
        reject(lambda:matrix.records(folder,examples,demand,complete=False))
        with matrix.append_part(first) as f:f.write("{")
        reject(lambda:matrix.records(folder,examples,demand,complete=False))
        assert first.read_text()=="{" and second.read_text()=="{}\n"
        other=folder/"third"
        before=receipt.read_bytes()
        def append():
            with matrix.append_part(other) as out:out.write("forbidden")
        os.link(receipt,other)
        reject(append)
        other.unlink()
        other.symlink_to(receipt.name)
        reject(append)
        assert receipt.read_bytes()==before
    assert not folder.exists()
    print("verified exclusive writer, prefix validation, changed inputs and linked destinations")


if __name__=="__main__":
    cases,counts=check_plan()
    check_reads(cases,counts)
    check_files(cases,counts)
