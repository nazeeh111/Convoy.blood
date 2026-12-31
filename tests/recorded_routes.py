"""Check pinned public coverage, paired controls and order statistics without weights."""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
import csv
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"bench"))
import routed_report as report

STORE = ROOT/"results/trace/prompts"
EXPECTED = {
    "whole": (4, 716544, 1472642, "75abf28d3b27c2bf43a60cb8f79be3cb710c7590930c5ad7b07f54891ca084a8"),
    "levels": (84, 2051712, 2862373, "75e5de41739c6258cd4bacf82fcc19fb7421a3089838406aaaf9c46bea663eee"),
    "starts": (288, 10902528, 14438416, "315a887420464e9f7703380264c4d34956efbb71c4acd40b45c18f4179770212"),
}


def reject(f,*args):
    try:
        f(*args)
    except ValueError:
        return
    raise AssertionError("invalid table or event accepted")


def check_tables(docs,tables):
    summary = list(csv.DictReader(io.StringIO(tables["summary.csv"])))
    effects = list(csv.DictReader(io.StringIO(tables["effects.csv"])))
    assert len(summary) == 2+84+2*4*18 and len(effects)==8
    groups = defaultdict(list)
    for suite,d in docs.items():
        for row in d["trials"]:
            groups[(suite,row["model"],row["lanes"],row["profile"],row["policy"])].append(row)
    tests = {}
    for r in summary:
        key = (r["suite"],r["model"],int(r["lanes"]),r["profile"],r["policy"])
        rows = groups.pop(key)
        elapsed = 0
        first,finish=[],[]
        for q in rows:
            tasks = q["tasks"]
            assert sum(v>0 for v in q["first"]) == sum(v>0 for v in q["finish"]) == tasks
            elapsed += q["read_ns"]+q["wait_ns"]+q["idle_ns"]+5000*q["ranks"]
            first.extend(t for t in q["first"] if t)
            finish.extend(t for t in q["finish"] if t)
        rank = (len(finish)*19+19)//20
        objective = dict(elapsed=elapsed,p95=sorted(finish)[rank-1],slowest=max(finish),last_prompt=max(first))
        assert all(int(r[k])==v for k,v in objective.items())
        assert int(r["tasks"])==len(finish) and int(r["waves"])==len(rows)
        for k in ("loads","batches","hits","ranks","records","wait_ns","waits","immediate","read_ns","idle_ns"):
            assert int(r[k]) == sum(q[k] for q in rows)
        for k in ("all_shared","single_repeat","decoder_shared","prompt_shared","mixed"):
            assert int(r[k]) == sum(q["shared"][k] for q in rows)
        assert int(r["gap"]) == max(q["gap"] for q in rows)
        if key[0]=="starts":
            tests.setdefault(key[1:4],{})[key[-1]]=objective
    assert not groups and len(tests)==8
    outcomes = {"fixed":0,"stall":0}
    for item in effects:
        rows = tests.pop((item["model"],int(item["lanes"]),item["profile"]))
        fixed = [p for p in rows if p.startswith(("fixed-","deadline-"))]
        assert len(fixed)==16
        for field,v in rows["adaptive"].items():
            best = min(rows[p][field] for p in fixed)
            winner = item[field+"_winner"]
            assert winner in fixed and rows[winner][field] == best == int(item[field+"_fixed"])
            assert v == int(item[field+"_adaptive"])
            assert rows["stall-only"][field] == int(item[field+"_stall"])
        for other in outcomes:
            def delta(field):
                return rows["adaptive"][field]-int(item[field+"_"+other])
            outcomes[other] += delta("elapsed")<0 and max(delta("p95"),delta("slowest"))<=0
    assert not tests and outcomes=={"fixed":0,"stall":5}
    print("Matched",len(summary),"cohorts and every fixed winner. Joint wins out of eight",outcomes)


def check_coverage(docs):
    ref=json.loads((ROOT/"results/trace/sources.json").read_text())
    exe=json.loads((ROOT/"results/graphs/ready-feedback.json").read_text())["binary"]
    pref = {"olmoe":[], "granite":[]}
    for suite in ("whole","levels","starts"):
        doc=docs[suite]
        assert doc["controller"]==exe
        rows = doc["trials"]
        assert (len(rows),sum(r["ranks"] for r in rows),sum(r["records"] for r in rows))==EXPECTED[suite][:3]
        for r in rows:
            m,n,start = r["model"], r["lanes"], r["offset"]
            history = ref["traces"][m]
            end = start+r["tasks"]
            origins = r["prompt"][:r["tasks"]]
            if suite == "whole":
                assert len(pref[m])==start
                pref[m].extend(origins)
                decoder = history["decode_steps"][start:end]
            else:
                assert pref[m][start:end] == origins
                decoder = [4]*r["tasks"]
            assert r["positions"] == [x+y for x,y in zip(origins,decoder,strict=True)]+[0]*(n-len(origins))
            assert r["ranks"]==8*history["layers"]*(sum(origins)+sum(decoder))
            assert max(r["first"])<=max(r["finish"])
            if r["policy"]=="adaptive" and r["profile"]=="warm":
                assert r["wait_ns"]==r["waits"]==0
    assert [(len(v),min(v),max(v),sum(v)) for v in pref.values()]==[(36,13,34,724),(12,9,20,162)]
    print("Verified 886 prompt positions and 4,535 decoder positions across 48 requests.")


def corruptions(docs,tables):
    orig=docs["levels"]["trials"][2]
    case=("olmoe",1,0,"startup","adaptive")
    report.validate_record(orig,case)
    for field,value in (("tasks",2),("gap",2),("first",[0]),("finish",[1]),("peak",8),("elapsed",0),
                        ("read_ns",-1), ("hits",True),("events","bad"), ("extra",0)):
        reject(report.validate_record,dict(orig,**{field:value}),case)
    a=deepcopy(orig)
    a["shared"]["all_shared"]=1
    reject(report.validate_record,a,case)
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)
        reject(report.write,folder,tables,True)
        assert not list(folder.iterdir())
        (folder/"COMPARISON.md").write_text("original")
        reject(report.write,folder,tables,False)
        assert [p.name for p in folder.iterdir()]==["COMPARISON.md"]
        assert (folder/"COMPARISON.md").read_text()=="original"
        for suite,doc in docs.items():
            (folder/(suite+".json")).write_bytes(report.run.checkpoint.line(doc))
        report.load(folder)
        for suite,change in (
                ("starts",lambda d:d["trials"].pop()),
                ("whole",lambda d:d["inputs"].clear()),
                ("levels",lambda d:d["trials"][-1].update(events="1"*64)),
                ("starts",lambda d:d["trials"][0].update(trace="2"*64))):
            path=folder/(suite+".json")
            d=deepcopy(docs[suite])
            change(d)
            path.write_bytes(report.run.checkpoint.line(d))
            reject(report.load,folder)
            path.write_bytes(report.run.checkpoint.line(docs[suite]))
    print("Changed work, counters, duplicate runs and partial tables rejected.")


def check(folder):
    for name,metrics in EXPECTED.items():
        assert hashlib.sha256((folder/(name+".json")).read_bytes()).hexdigest()==metrics[-1]
    docs=report.load(folder)
    tables=report.outputs(docs)
    report.write(folder,tables,True)
    check_coverage(docs)
    check_tables(docs,tables)
    corruptions(docs,tables)


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    check(STORE)
