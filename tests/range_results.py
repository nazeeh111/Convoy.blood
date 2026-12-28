"""Recompute the main claims from both range sweeps with no native dependencies."""
import csv
import json
import math
from collections import defaultdict
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from range_report import render

BASE=ROOT/"results/ranges"


def matches(path):
    data=json.loads(path.read_text())
    for trial in data["trials"]:
        assert trial["match"]==data["reference"]
    return len(data["trials"])


def verify(directory,agents):
    path=BASE/directory
    outputs=render(path)
    for name,text in outputs.items():
        assert (path/name).read_text()==text,name
    manifest=json.loads((path/"manifest.json").read_text())
    assert manifest["uncached"]==(directory=="disk")
    assert manifest["agents"]==list(agents)
    assert manifest["model"]==json.loads((BASE/"parity.json").read_text())["model"]
    cells=defaultdict(list)
    cases=json.loads((ROOT/"examples/cues.json").read_text())[:24]
    for line in (path/"trials.jsonl").read_text().splitlines():
        r=json.loads(line)
        assert len(r["samples"])==len(cases)
        assert sorted(x["task"] for x in r["samples"])==list(range(len(cases)))
        for x in r["samples"]:
            cue,answer=cases[x["task"]]
            assert x["text"]==answer and x["tokens"]==len(answer.encode())
        assert r["stats"]["expert_bytes"]==r["stats"]["fetches"]*49152
        assert r["stats"]["max_turn_gap"]<=r["agents"]
        cells[r["scope"],r["agents"],r["arm"]].append(r)
    assert len(cells)==len(agents)*2*4
    for scope in ("engine","server"):
        with (path/(scope+".csv")).open() as f:summary=list(csv.DictReader(f))
        assert len(summary)==len(agents)*4
        for item in summary:
            rows=cells[scope,int(item["agents"]),item["arm"]]
            assert len(rows)==4
            def sum_of(k):return sum(r["stats"][k] for r in rows)
            times=sorted(x["elapsed_ns"] for r in rows for x in r["samples"])
            assert len(times)==96 and sum_of("accepted_tokens")==400
            assert math.isclose(float(item["p95_ms"]),times[91]/1e6)
            assert math.isclose(float(item["tasks_per_hour"]),96*3.6e12/sum_of("elapsed_ns"))
            assert math.isclose(float(item["peak_mib"]),max(r["stats"]["peak_rss_bytes"] for r in rows)/1048576)
            for key,reported in (("pread_calls","calls_per_token"),
                                 ("process_disk_read_bytes","process_bytes_per_token"),
                                 ("device_read_bytes","device_bytes_per_token"),
                                 ("device_read_ops","device_ops_per_token")):
                assert math.isclose(float(item[reported]),sum_of(key)/400)
    print(directory,len(cells)*4,"verified trials,",len(cells)*96,"answers")
    return manifest


def main():
    a=verify("disk",range(1,17))
    b=verify("cache",(1,4,8,16))
    for k in ("model","binaries","sources","device","mem_bytes","workload"):
        assert a[k]==b[k]
    assert matches(BASE/"parity.json")==21
    quant=json.loads((BASE/"quantized.json").read_text())["variants"]
    assert len(quant)==5
    for variant in quant:
        assert len(variant["trials"])==3
        assert all(row["match"]==variant["reference"] for row in variant["trials"])
    assert len({x["sha256"] for x in quant})==5
    print("verified 21 full precision and 15 reduced-precision trials")


if __name__=="__main__":
    main()
