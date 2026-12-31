"""Verify task witnesses against raw matched timings, independent of the selection algorithm."""
from collections import defaultdict
from copy import deepcopy
import csv
from fractions import Fraction
from itertools import combinations
import io
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
import task_tradeoffs as study


def cover_test():
    # Largest-first needs three tasks. Two suffice.
    assert study.smallest_cover({1:15,2:19,3:44},63)==(2,3)
    assert study.smallest_cover({},0)==()
    rng = random.Random(729112)
    for _ in range(256):
        columns = rng.randint(1,20)
        tasks = rng.randint(1,10)
        target = (1<<columns)-1
        sets = {i+1:rng.randrange(target+1) for i in range(tasks)}
        for j in range(columns):
            sets[rng.randint(1,tasks)] |= 1<<j
        minimum = tasks
        for bits in range(1,1<<tasks):
            if bits.bit_count() >= minimum:
                continue
            if all(any(bits&(1<<i) and sets[i+1]&(1<<k) for i in range(tasks)) for k in range(columns)):
                minimum = bits.bit_count()
        assert len(study.smallest_cover(sets,target)) == minimum
    print("256 independent subset searches and a failing largest-first example.")


def original(doc, scope):
    """Pair by exact request location, then average the paired deltas in each block."""
    trials = [r for r in doc["comparison"]["trials"] if r["scope"]==scope]
    blocks = sorted({r["repeat"]+1 for r in trials})
    names = sorted({r["policy"] for r in trials if r["policy"].startswith(("fixed-","deadline-"))})
    assert names and "stall-only" not in names
    paired = {}
    for block in blocks:
        columns = {r["policy"]:r["phases"] for r in trials if r["repeat"]+1==block}
        for j,phases in enumerate(zip(*(columns[k] for k in ["adaptive", *names]),strict=True)):
            part = ("inbox" if scope=="engine" else
                    "first" if j*2<len(columns["adaptive"]) else "second")
            for bundle in zip(*(p["samples"] for p in phases),strict=True):
                assert len({(task["task"],task["tokens"]) for task in bundle})==1
                task = bundle[0]["task"]+1
                key = task,part,block
                if key not in paired:
                    paired[key] = {k:[] for k in ["adaptive",*names]}
                for name,item in zip(["adaptive",*names],bundle,strict=True):
                    paired[key][name].append(item["elapsed_ns"])
    # All released designs use 1, 2 or 4 visits. Scale sums by four so
    # every subsequent comparison, including an even median, is exact.
    differences = defaultdict(dict)
    for (task,phase,block), arms in paired.items():
        for name, target in arms.items():
            for other in names:
                delta = [u-v for u,v in zip(target, arms[other],strict=True)]
                assert len(delta) in (1,2,4)
                differences[name,other,task,phase][block] = (4//len(delta))*sum(delta)
    return names,blocks,differences


def recompute(data, omitted):
    out = {}
    for pair,values in data.items():
        ordered = sorted(x for b,x in values.items() if b!=omitted)
        if ordered:
            size = len(ordered)
            out[pair] = Fraction(ordered[(size-1)//2]+ordered[size//2],8),size
    return out


def verify(doc,scope,report):
    """Try every smaller task subset against all required thresholds at once."""
    n = doc["comparison"]["settings"]["lanes"]
    fixed,blocks,data = original(doc,scope)
    def read(path):
        return [row for row in csv.DictReader(io.StringIO(report[path]))
                if row["scope"]==scope and int(row["lanes"])==n]
    limits = read("limits.csv")
    proof = read("proof.csv")
    assert [int(row["omitted_block"]) for row in limits]==[0]+(blocks if len(blocks)>1 else [])
    constraints = {"pooled":[],"all":[]}
    supporting = {"pooled":set(),"all":set()}
    covered = set()
    for row in limits:
        omit = int(row["omitted_block"])
        raw = recompute(data,omit)
        worst = {name:max(v[0] for k,v in raw.items() if k[0]==name) for name in [*fixed,"adaptive"]}
        best = min(worst[k] for k in fixed)
        assert best == Fraction(row["bound_ns"]) == worst[row["fixed"]]
        assert worst["adaptive"] == Fraction(row["adaptive_ns"])
        assert best-worst["adaptive"] == Fraction(row["advantage_ns"])
        event = ("adaptive",row["against"],int(row["task"]),row["phase"])
        assert raw[event][0]==worst["adaptive"]
        assert int(row["tasks"])==len({x[2] for x in raw})
        assert int(row["conditions"])==len({x[2:] for x in raw})
        assert int(row["min_blocks"])==min(v[1] for v in raw.values())
        if not best:
            continue
        for name in fixed:
            qualifying = {pair[2] for pair,v in raw.items() if pair[0]==name and v[0]>=best}
            for kind in (("all",) if omit else ("all","pooled")):
                matching = [r for r in proof if r["subset"]==kind and r["fixed"]==name
                            and int(r["omitted_block"])==omit]
                assert len(matching)==1
                witness = matching[0]
                key = name,witness["against"],int(witness["task"]),witness["phase"]
                assert raw[key]==(Fraction(witness["delay_ns"]),int(witness["blocks"]))
                assert raw[key][0]>=best==Fraction(witness["bound_ns"])
                covered.add((kind,omit,name))
                constraints[kind].append(qualifying)
                supporting[kind].add(key[2])
    assert len(covered)==len(proof)
    tasks = sorted({k[2] for k in data})
    for k,required in constraints.items():
        chosen = supporting[k]
        if not chosen:
            assert not required
            continue
        assert all(not chosen.isdisjoint(s) for s in required)
        for smaller in combinations(tasks,len(chosen)-1):
            assert any(s.isdisjoint(smaller) for s in required)
    print(scope,n,"lanes ·",len(covered),"witness rows · minimum task counts",
          len(supporting["pooled"]),len(supporting["all"]))


def missing():
    # Two fixed rivals trade wins. One task is absent from the first
    # block, and another appears only once. Neither is a zero-cost sample.
    fix = ("fixed-1-0","deadline-1-0")
    clocks = {k:{(1,"first"):{1:x,2:x+25,3:x}, (2,"second"):{1:100-x},
                 (3,"first"):{2:95-x,3:100-x}} for k,x in zip((*fix,"adaptive"),(10,90,50))}
    trial = study.comparison(clocks,fix)
    assert trial["bound"]==80 and trial["adaptive"].ns==40
    assert trial["min_blocks"]==1
    missing = study.comparison(clocks,fix,1)
    assert missing["min_blocks"]==2 and missing["cells"]==2
    assert study.certificate([trial,missing],fix)[0]==(1,3)
    equal = {k:{(1,"inbox"):{1:42}} for k in (*fix,"adaptive")}
    zero = study.comparison(equal,fix)
    assert study.certificate([zero],fix)==((),[])
    assert not zero["bound"] and not zero["adaptive"].ns


def main():
    cover_test()
    missing()
    root = ROOT/"results/adaptive/ready"
    docs = [json.loads((root/f"mixed-{n}.json").read_text()) for n in (8,16)]
    result = study.outputs(docs)
    for path, text in result.items():
        assert (root/"cases"/path).read_text()==text
    for doc in docs:
        for scope in ("engine","http"):
            verify(doc,scope,result)
    altered = deepcopy(docs[0])
    altered["comparison"]["trials"][0]["phases"][0]["samples"][0]["task"] = 300
    try:
        study.outputs([altered])
    except ValueError:
        pass
    else:
        raise AssertionError("changed task was scored")
    with tempfile.TemporaryDirectory() as tmp:
        cmd = [ROOT/"convoy","report","--explain"]
        text = subprocess.check_output(cmd,text=True,cwd=tmp,timeout=600)
        assert text.strip()==study.outputs(docs,terminal=True)
        assert not list(Path(tmp).iterdir())
        folder = Path(tmp)/"existing"
        folder.mkdir()
        keep = folder/"CASES.md"
        keep.write_text("Original")
        for options in (["--out",folder], ["--out",folder,"--check"], ["--check"]):
            p = subprocess.run([*cmd,*options],cwd=tmp,capture_output=True,timeout=600)
            assert p.returncode and b"Traceback" not in p.stderr
            assert list(folder.iterdir())==[keep] and keep.read_text()=="Original"
    print("Rechecked the terminal result and preserved an existing report.")


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    main()
