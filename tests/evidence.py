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
Q4="9c699c37195d28cf7f241a29c7ff75065a66a46f4b77f9e38e0efa2a2e5c007d"
ARMS={"engine":{"convoy","interleaved","llama-batch"},
      "server":{"convoy","interleaved","llama-server","ollama"}}


def same(raw,number):
    if not math.isclose(float(raw),number,rel_tol=1e-10,abs_tol=1e-10):
        raise ValueError(f"{raw} != {number}")


def read(folder,stem):
    manifest=json.loads((folder/(stem+".manifest.json")).read_text())
    chat=folder.name=="chat"
    assert bool(manifest.get("chat"))==chat
    quantized=folder.name=="q4"
    stride=6912 if quantized else 49152
    assert manifest["model"]==(Q4 if quantized else MODEL)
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
            assert sample["prefill"]==len((cue+":").encode())+(19 if chat else 0)
            if chat:
                server=r["scope"]=="server"
                upstream=r["mode"] in ("ollama","llama-server")
                assert sample["reported_eval"]==sample["tokens"]+int(server and upstream)
                can_cache=server and (r["mode"]=="ollama" or
                                      (r["mode"]=="llama-server" and "--cache-prompt" in r["cmd"]))
                assert 0<=sample["cached"]<sample["prefill"]
                assert can_cache or sample["cached"]==0
            assert 0<=sample["first_ns"]<=sample["elapsed_ns"]
        assert r["stats"]["accepted_tokens"]==sum(s["tokens"] for s in r["samples"])
        same(r["tasks_per_hour"],len(expected)*3.6e12/r["stats"]["elapsed_ns"])
        if r["mode"] in {"convoy","interleaved"}:
            st=r["stats"]
            assert st["cache_bytes"]==slots*stride
            if expanded:
                argv=r["cmd"]
                assert argv[argv.index("--slots")+1]=="4"
                assert ("--sync" in argv)==("sync" in r["tuning"])
                key=r["tuning"].removesuffix("-b64")
                assert ("--drain-victims" in argv)==key.endswith("drain")
                assert ("--read-span" in argv)==key.endswith(("span","planes"))
                assert ("--cache-layout" in argv)==key.endswith("planes")
                if chat:
                    assert int(argv[argv.index("--batch")+1])==(16 if key==r["tuning"] else 64)
                    assert ("--chat-template" in argv)==(r["scope"]=="server")
                    assert st["admitted"]==st["completed"] and st["active_requests"]==0
                    assert 0<st["peak_active_requests"]<=r["agents"]
                    assert st["max_decoders_on_miss"]<=st["max_lanes_on_miss"]<=st["peak_active_requests"]
                    assert st["parked_requests"]==st["pending_ranks"]==0
                    # Three layers and two experts per token. The last
                    # prompt layer only needs one output per request.
                    ranks=4*sum(q["prefill"] for q in r["samples"])+2*len(expected)+6*st["accepted_tokens"]
                    assert st["rank_outputs"]==ranks
                assert st["cache_bands"]==(3 if "planes" in argv else 1)
                width=4 if "--read-span" in argv else 1
                assert 0<st["widest_read"]<=width
                assert 0<st["max_dispatches_per_turn"]<=2*width
                assert st["read_batches"]+st["merged_fetches"]==st["fetches"]
                assert 3*st["read_batches"]<=st["pread_calls"]<=st["io_segments"]
            assert st["fetches"]*stride==st["expert_bytes"]
            assert st["max_turn_gap"]<=r["agents"]
            assert 0<=st["decode_shared_reads"]<=st["decode_misses"]<=st["fetches"]
            if r["mode"]=="interleaved" or r["agents"]==1:
                assert st["additional_lanes"]==st["decode_shared_reads"]==0
        if chat:
            if r["mode"]=="llama-server":
                assert ("--cache-prompt" in r["cmd"])==r["tuning"].endswith("-reuse")
                assert r["cmd"][-2:]==["--chat-template","chatml"]
            if r["mode"]=="llama-batch":assert r["cmd"][-1]=="--hex-prompts"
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
            if folder.name=="chat":
                for k,col in (("prefill","prompt_tokens"),("cached","cached_prompt_tokens"),
                              ("reported_eval","reported_eval_count")):
                    assert sum(t[k] for t in tasks)==int(record[col])
                if key[0] in ("convoy","interleaved"):
                    for k in ("peak_active_requests","max_decoders_on_miss"):
                        assert int(record[k])==max(c[k] for c in counts)
            if key[0] in ("convoy","interleaved"):
                for k in ("fetches","decode_misses","shared_decode_reads"):
                    field="decode_shared_reads" if k=="shared_decode_reads" else k
                    same(record[k],sum(c[field] for c in counts))
    assert not expected


def sensitivity(folder,rows):
    data={(r["scope"],r["mode"],r["agents"],r["repeat"]):r for r in rows}
    expected={(s,m,n) for s,arms in ARMS.items() for m in arms-{"convoy"} for n in range(1,17)}
    repeats=sorted({r["repeat"] for r in rows})
    with (folder/"sensitivity.csv").open() as f:
        for cell in csv.DictReader(f):
            s,m,n=cell["scope"],cell["control"],int(cell["agents"])
            expected.remove((s,m,n))
            wins=sum(data[s,"convoy",n,i]["stats"]["elapsed_ns"]<data[s,m,n,i]["stats"]["elapsed_ns"]
                     for i in repeats)
            assert int(cell["trials"])==len(repeats) and int(cell["faster_pairs"])==wins
            def measure(mode,skip):
                keep=[data[s,mode,n,i] for i in repeats if i!=skip]
                latency=sorted(t["elapsed_ns"] for row in keep for t in row["samples"])
                # Each repeat has 24 requests. Rounding up to rank 95% is
                # equivalent to discarding the slowest floor(N/20) requests.
                return sum(r["stats"]["elapsed_ns"] for r in keep),latency[-1-len(latency)//20]
            rates,tails=[],[]
            for skip in [None,*repeats]:
                x,t=measure("convoy",skip)
                y,u=measure(m,skip)
                rates.append(y/x-1)
                tails.append(t/u-1)
            same(cell["task_rate_change"],rates[0])
            same(cell["p95_change"],tails[0])
            for name,values in (("rate",rates[1:]),("p95",tails[1:])):
                same(cell["min_"+name+"_change_without_one"],min(values))
                same(cell["max_"+name+"_change_without_one"],max(values))
    assert not expected


def selection_sensitivity(folder,scores):
    # Recompute the reduced rankings directly from elapsed times. Each
    # candidate ran eight tasks per trial. The geometric mean ranks them
    # by the product of durations, in the opposite order.
    expected=set(scores)
    with (folder/"calibration.csv").open() as f:
        for r in csv.DictReader(f):
            key=(r["scope"],r["mode"])
            expected.remove(key)
            candidates=scores[key]
            assert len(candidates)==int(r["candidates"])
            def cost(k,skip=None):
                return math.prod(row["stats"]["elapsed_ns"] for row in candidates[k]
                                 if (row["agents"],row["repeat"])!=skip)
            order=sorted(candidates,key=cost)
            assert order[0]==r["selected"]
            same(r["lead"],(cost(order[1])/cost(order[0]))**.25-1)
            count=0
            for n in (1,8):
                for i in (0,1):
                    winner=min(candidates,key=lambda k:cost(k,(n,i)))
                    assert winner==r[f"drop_{n}_{i+1}"]
                    count+=int(winner==order[0])
            assert int(r["unchanged"])==count
    assert not expected


def suite(name):
    folder=RESULTS/name
    meta,rows=read(folder,"main")
    controls=name=="uncached"
    expanded=name in ("guarded","q4","chat")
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
        expected_tuning=252 if name=="chat" else 140 if expanded else 84
        assert meta==tune_meta and len(cal)==expected_tuning and len(rows)==112*repeats
        if expanded:
            assert meta["min_free_percent"]==16 and meta["reserve_gib"]==40
        scores=defaultdict(lambda:defaultdict(list))
        for r in cal:scores[r["scope"],r["mode"]][r["tuning"]].append(r)
        if expanded:
            counts={"convoy":10,"interleaved":2,"llama-server":4,"llama-batch":4,"ollama":3}
            if name=="chat":counts.update({"convoy":20,"interleaved":4,"llama-server":8})
            assert {k:len(v) for k,v in scores.items()}=={
                (s,m):counts[m] for s,modes in ARMS.items() for m in modes}
        for arms in scores.values():
            for trials in arms.values():
                assert sorted((r["agents"],r["repeat"]) for r in trials)==[(1,0),(1,1),(8,0),(8,1)]
        if expanded:selection_sensitivity(folder,scores)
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
    if expanded or name=="paired":sensitivity(folder,rows)
    print(name,len(rows),"verified runs,",sum(len(r["samples"]) for r in rows),"completed tasks")


if __name__=="__main__":
    suite("paired")
    suite("uncached")
    suite("guarded")
    suite("q4")
    suite("chat")
