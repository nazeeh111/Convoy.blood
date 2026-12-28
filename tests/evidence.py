"""Independent arithmetic and completeness checks for the published CSVs.

Read the stored JSON and CSV directly. Do not import the report generator.
No model, compiled binaries, database or network are required.
"""
from collections import defaultdict
from pathlib import Path
import csv
import hashlib
import json
import math
import statistics

ROOT=Path(__file__).resolve().parents[1]
RESULTS=ROOT/"results"
CUES=ROOT/"examples/cues.json"
TARGETS=json.loads(CUES.read_bytes())
MODEL="4ca9db950fa8fbfeb421a987d7f1bb1fee15558f7e375c7c6f60116a24c86c22"
ARMS={"engine":{"convoy","interleaved","llama-batch"},
      "server":{"convoy","interleaved","llama-server","ollama"}}


def same(raw,number):
    if not math.isclose(float(raw),number,rel_tol=1e-10,abs_tol=1e-10):
        raise ValueError(f"{raw} != {number}")


def read(folder,stem):
    manifest=json.loads((folder/(stem+".manifest.json")).read_text())
    assert manifest["model"]==MODEL
    assert manifest["workload"]==hashlib.sha256(CUES.read_bytes()).hexdigest()
    assert manifest["mem_bytes"]==32*2**30 and manifest["cpu"]=="arm64"
    rows=[json.loads(row) for row in (folder/(stem+".jsonl")).read_text().splitlines()]
    plan=manifest.pop("plan")
    expanded=manifest.get("range_tuning",False)
    slots=4 if expanded else 2
    repeats=4 if expanded and stem=="main" else 2
    for r,case in zip(rows,plan,strict=True):
        assert [r[k] for k in ("scope","mode","agents","tuning","repeat","order")]==case
        assert r["repeat"] in range(repeats)
        assert r["cmd"][0] in manifest["binaries"]
        assert all(not item.startswith("/") for item in r["cmd"])
        assert ("--uncached" in r["cmd"])==manifest["uncached"]
        expected=list(range(24,32)) if stem=="tuning" else list(range(24))
        assert sorted(r["order"])==expected
        assert sorted(s["task"] for s in r["samples"])==expected
        assert r["stats"]["completed"]==len(expected)
        for sample in r["samples"]:
            cue,answer=TARGETS[sample["task"]]
            assert sample["text"]==answer and sample["tokens"]==len(answer.encode())
            assert sample["prefill"]==len((cue+":").encode())
            assert 0<=sample["first_ns"]<=sample["elapsed_ns"]
        assert r["stats"]["accepted_tokens"]==sum(s["tokens"] for s in r["samples"])
        same(r["tasks_per_hour"],len(expected)*3.6e12/r["stats"]["elapsed_ns"])
        if r["mode"] in {"convoy","interleaved"}:
            st=r["stats"]
            assert st["cache_bytes"]==slots*49152
            if expanded:
                argv=r["cmd"]
                assert argv[argv.index("--slots")+1]=="4"
                assert ("--sync" in argv)==("sync" in r["tuning"])
                assert ("--drain-victims" in argv)==r["tuning"].endswith("drain")
                assert ("--read-span" in argv)==r["tuning"].endswith(("span","planes"))
                assert ("--cache-layout" in argv)==r["tuning"].endswith("planes")
                assert st["cache_bands"]==(3 if "planes" in argv else 1)
                width=4 if "--read-span" in argv else 1
                assert 0<st["widest_read"]<=width
                assert 0<st["max_dispatches_per_turn"]<=2*width
                assert st["read_batches"]+st["merged_fetches"]==st["fetches"]
                assert 3*st["read_batches"]<=st["pread_calls"]<=st["io_segments"]
            assert st["fetches"]*49152==st["expert_bytes"]
            assert st["max_turn_gap"]<=r["agents"]
            assert 0<=st["decode_shared_reads"]<=st["decode_misses"]<=st["fetches"]
            if r["mode"]=="interleaved" or r["agents"]==1:
                assert st["additional_lanes"]==st["decode_shared_reads"]==0
        if r["mode"]=="ollama":
            st=r["stats"]
            assert st["rss_processes"]==2 and st["runner"]=="llamacpp"
            assert st["version"]=="0.40.22" and st["context"]==256
    return manifest,rows


def check(scope,folder,rows,arms,repeats):
    groups=defaultdict(list)
    for row in rows:
        if row["scope"]==scope:
            groups[row["mode"],row["agents"]].append(row)
    expected={(arm,n) for n in range(1,17) for arm in arms}
    assert set(groups)==expected
    with (folder/(scope+".csv")).open() as f:
        for record in csv.DictReader(f):
            key=record["mode"],int(record["agents"])
            expected.remove(key)
            pair=groups[key]
            assert sorted(r["repeat"] for r in pair)==list(range(repeats))
            assert {r["tuning"] for r in pair}=={record["tuning"]}
            tasks=[s for r in pair for s in r["samples"]]
            counts=[r["stats"] for r in pair]
            duration=sum(r["elapsed_ns"] for r in counts)
            assert len(tasks)==int(record["completed"])==24*repeats
            assert sum(t["tokens"] for t in tasks)==int(record["accepted_tokens"])==100*repeats
            same(record["tasks_per_hour"],len(tasks)*3.6e12/duration)
            # Nearest-rank p95 is observation 46 of 48 or 92 of 96.
            rank=45 if repeats==2 else 91
            same(record["p95_ms"],sorted(t["elapsed_ns"] for t in tasks)[rank]/1e6)
            same(record["p95_first_ms"],sorted(t["first_ns"] for t in tasks)[rank]/1e6)
            same(record["peak_mib"],max(c["peak_rss_bytes"] for c in counts)/1048576)
            for k,out in (("device_read_ops","device_read_ops_per_token"),
                          ("device_read_bytes","device_read_bytes_per_token"),
                          ("process_disk_read_bytes","process_disk_bytes_per_token")):
                assert all(c[k]>=0 for c in counts)
                same(record[out],sum(c[k] for c in counts)/(100*repeats))
            if key[0] in ("convoy","interleaved"):
                for k in ("fetches","decode_misses","shared_decode_reads"):
                    field="decode_shared_reads" if k=="shared_decode_reads" else k
                    same(record[k],sum(c[field] for c in counts))
    assert not expected


def suite(name):
    folder=RESULTS/name
    meta,rows=read(folder,"main")
    controls=name=="uncached"
    expanded=name=="guarded"
    assert meta.get("range_tuning",False)==expanded
    repeats=4 if expanded else 2
    assert meta["uncached"]==controls
    if controls:
        extra_meta,more=read(folder,"supplement")
        assert meta==extra_meta
        assert {r["agents"] for r in rows}=={1,4,8,16}
        assert not {r["agents"] for r in more}&{1,4,8,16}
        rows=rows+more
        assert len(rows)==128 and all(r["tuning"]=="2-0-sync" for r in rows)
    else:
        tune_meta,cal=read(folder,"tuning")
        assert meta==tune_meta and len(cal)==(140 if expanded else 84) and len(rows)==112*repeats
        if expanded:
            assert meta["min_free_percent"]==16 and meta["reserve_gib"]==40
        scores=defaultdict(lambda:defaultdict(list))
        for r in cal:scores[r["scope"],r["mode"]][r["tuning"]].append(r)
        if expanded:
            counts={"convoy":10,"interleaved":2,"llama-server":4,"llama-batch":4,"ollama":3}
            assert {k:len(v) for k,v in scores.items()}=={
                (s,m):counts[m] for s,modes in ARMS.items() for m in modes}
        for arms in scores.values():
            for trials in arms.values():
                assert sorted((r["agents"],r["repeat"]) for r in trials)==[(1,0),(1,1),(8,0),(8,1)]
        for r in rows:
            choices=scores[r["scope"],r["mode"]]
            def rate(config):
                return statistics.geometric_mean(t["tasks_per_hour"] for t in choices[config])
            assert r["tuning"]==max(choices,key=rate)
    order={}
    for r in rows:
        key=r["agents"],r["repeat"]
        assert order.setdefault(key,r["order"])==r["order"]
    for scope,modes in ARMS.items():
        check(scope,folder,rows,modes if not controls else {"convoy","interleaved"},repeats)
    print(name,len(rows),"verified runs,",sum(len(r["samples"]) for r in rows),"completed tasks")


if __name__=="__main__":
    suite("paired")
    suite("uncached")
