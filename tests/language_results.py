"""Cross-check timed natural-text results without importing the report or harness."""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import hashlib
import json
import math
from pathlib import Path
from statistics import median

LOCAL=("interleaved","single","grouped")
ARMS={"engine":(*LOCAL,"llama-batch"),"server":(*LOCAL,"llama-server","ollama")}
GRID={"llama-batch":("1-unified","2-unified","4-split","4-unified"),
      "llama-server":("1-unified-reuse","2-unified-reuse","4-split-reuse","4-unified-reuse"),
      "ollama":("1","2","4")}


def sha(payload):
    return hashlib.sha256(payload).hexdigest()


def compare(actual,expected):
    if expected is None:assert actual=="",actual
    elif isinstance(expected,int):assert int(actual)==expected,(actual,expected)
    else:assert math.isclose(float(actual),expected,rel_tol=1e-10,abs_tol=1e-12),(actual,expected)


def indexed(path,columns):
    data={}
    with path.open() as f:
        for r in csv.DictReader(f):
            key=tuple(int(r[k]) if k=="agents" else r[k] for k in columns)
            assert key not in data
            data[key]=r
    return data


def expected_rows(routes):
    ids=[r["token_ids"] for r in routes]
    assert all(len(ans)==32 and all(i<128 or i==259 for i in ans) for ans in ids)
    return [sha(b"".join(b"zz" if i==259 else bytes([i]) for i in ans)) for ans in ids]


def read_trials(path,answers,calibration):
    size=8 if calibration else 16
    rows={}
    orders={}
    for line in path.read_text().splitlines():
        r=json.loads(line)
        s,a,n,k,b=(r[x] for x in ("scope","arm","agents","tuning","repeat"))
        assert a in ARMS[s] and 1<=n<=size and (s,a,k,n,b) not in rows
        if calibration:assert k in GRID[a] and n in (1,8) and b in (0,1)
        else:assert b in range(4)
        rows[s,a,k,n,b]=r
        assert orders.setdefault((n,b),r["order"])==r["order"]
        start=0 if calibration else 16*b
        assert sorted(r["order"])==sorted(v[0] for v in r["samples"])==list(range(start,start+size))
        matches=0
        for i,hashed,tokens,prompt,cached,first,end in r["samples"]:
            assert len(bytes.fromhex(hashed))==32 and tokens==32 and prompt==96
            assert 0<=cached<prompt and (not cached or a in ("ollama","llama-server"))
            assert 0<first<=end
            matches+=int(hashed==answers[i])
        w=r["stats"]
        assert r["matches"]==matches and w["completed"]==size and w["accepted_tokens"]==size*32
        assert w["peak_rss_bytes"]>0 and w["elapsed_ns"]>0 and r["idle"]["duration_ns"]>0
        if a in LOCAL:
            assert w["rank_outputs"]==572*size and w["decode_rank_outputs"]==186*size
            assert w["cache_bytes"]==196608 and w["expert_bytes"]==w["fetches"]*49152
            assert w["read_batches"]+w["merged_fetches"]==w["fetches"]
            assert 0<w["max_turn_gap"]<=n==w["turn_gap_limit"]
            assert not w["f32_neon"] and w["neon_vectors"]==0
            if a=="interleaved" or n==1:assert w["additional_lanes"]==w["decode_shared_reads"]==0
        if a=="ollama":assert w["rss_processes"]==2
        assert r["cmd"].count("generated/shakespeare.gguf")==1 and all(not x.startswith("/") for x in r["cmd"])
    return rows


def selection(rows):
    chosen={"interleaved":"4-0-sync-b64","single":"4-0-sync-b64","grouped":"4-0-sync-span-b64"}
    assert len(rows)==44
    for a,keys in GRID.items():
        s="engine" if a=="llama-batch" else "server"
        best=None
        for k in keys:
            trials=[rows[s,a,k,n,b] for n in (1,8) for b in range(2)]
            num=math.prod(r["matches"] for r in trials)
            den=math.prod(r["stats"]["elapsed_ns"] for r in trials)
            if best is None or num*best[1]>den*best[0]:
                best=num,den
                chosen[a]=k
    return chosen


def metrics(rows,folder,chosen):
    result={}
    assert len(rows)==576
    for scope,arms in ARMS.items():
        table=indexed(folder/(scope+".csv"),["mode","agents"])
        assert len(table)==16*len(arms)
        for a in arms:
            for n in range(1,17):
                trials=[rows[scope,a,chosen[a],n,b] for b in range(4)]
                stats=[q["stats"] for q in trials]
                samples=[v for q in trials for v in q["samples"]]
                assert sorted(v[0] for v in samples)==list(range(64))
                data=table[a,n]
                assert data["tuning"]==chosen[a]
                matches=sum(r["matches"] for r in trials)
                seconds=sum(z["elapsed_ns"] for z in stats)*1e-9
                def total(key):
                    if any(z.get(key) is None or z[key]<0 for z in stats):return None
                    return sum(z[key] for z in stats)
                def per_token(key):
                    value=total(key)
                    return None if value is None else value/2048
                values=dict(trials=4,completed=64,accepted_tokens=2048,matches=matches,
                    seconds=seconds,tasks_per_hour=230400/seconds,successful_per_hour=matches*3600/seconds,
                    p95_ms=sorted(v[6] for v in samples)[60]*1e-6,
                    p95_first_ms=sorted(v[5] for v in samples)[60]*1e-6,
                    peak_mib=max(z["peak_rss_bytes"] for z in stats)/1048576,
                    cached_prompt_tokens=sum(v[4] for v in samples),prompt_tokens=6144,reported_eval_count=2048,
                    device_read_ops_per_token=per_token("device_read_ops"),
                    device_read_bytes_per_token=per_token("device_read_bytes"),
                    process_disk_bytes_per_token=per_token("process_disk_read_bytes"),
                    logical_expert_bytes_per_token=per_token("expert_bytes"),
                    fetches=total("fetches"),shared_decode_reads=total("decode_shared_reads"),
                    read_batches=total("read_batches") if a in LOCAL else None,
                    rank_outputs=36608 if a in LOCAL else None)
                for key,num in values.items():compare(data[key],num)
                values["trials_raw"]=trials
                result[scope,a,n]=values
    return result


def pairs(cells,folder):
    label=["scope","candidate","control"]
    blocks=indexed(folder/"comparisons.csv",label+["agents"])
    overall=indexed(folder/"summary.csv",label)
    assert len(blocks)==192 and len(overall)==12
    fields={"rate":("success_change","successful_per_hour"),"latency":("p95_change","p95_ms"),
            "loads":("load_change","fetches"),"batches":("batch_change","read_batches")}
    for scope,arms in ARMS.items():
        for a in ("single","grouped"):
            for c in ["interleaved",*(["single"] if a=="grouped" else []),*arms[3:]]:
                key=scope,a,c
                stats=defaultdict(list)
                faster=won=0
                for n in range(1,17):
                    x,y=cells[scope,a,n],cells[scope,c,n]
                    block=blocks[key+(n,)]
                    wins=sum(u["matches"]*v["stats"]["elapsed_ns"]>v["matches"]*u["stats"]["elapsed_ns"]
                             for u,v in zip(x["trials_raw"],y["trials_raw"],strict=True))
                    compare(block["faster_blocks"],wins)
                    if n>=8:faster+=wins
                    changes=[]
                    for omit in range(4):
                        pair=[]
                        for policy in (x,y):
                            subset=[r for r in policy["trials_raw"] if r["repeat"]!=omit]
                            pair.append(sum(r["matches"] for r in subset)*3.6e12/
                                        sum(r["stats"]["elapsed_ns"] for r in subset))
                        if pair[1]:changes.append(pair[0]/pair[1]-1)
                    compare(block["omit_min"],min(changes) if len(changes)==4 else None)
                    compare(block["omit_max"],max(changes) if len(changes)==4 else None)
                    for name,(col,m) in fields.items():
                        change=(x[m]-y[m])/y[m] if y[m] and x[m] is not None else None
                        if name=="rate" and change is not None and change>0:won+=1
                        compare(block[col],change)
                        if n>=8 and change is not None:stats[name].append(change)
                compare(overall[key]["wins"],won)
                compare(overall[key]["blocks"],faster)
                for name in fields:
                    compare(overall[key][name],median(stats[name]) if len(stats[name])==9 else None)


def check(folder):
    meta=json.loads((folder/"manifest.json").read_text())
    raw=(folder.parent/"reference.json").read_bytes()
    ref=json.loads(raw)
    assert sha(raw)==meta["reference"] and ref["model"]==meta["model"] and ref["inputs"]==meta["inputs"]
    assert all(meta["binaries"][k]==v for k,v in ref["binaries"].items())
    assert all(len(bytes.fromhex(v))==32 for m in ("binaries","sources") for v in meta[m].values())
    assert meta["fields"]==["task","text_sha256","tokens","prefill","cached","first_ns","elapsed_ns"]
    selected=selection(read_trials(folder/"tuning.jsonl",expected_rows(ref["dev"]["routes"]),True))
    rows=read_trials(folder/"trials.jsonl",expected_rows(ref["test"]["routes"]),False)
    cells=metrics(rows,folder,selected)
    pairs(cells,folder)
    print("352 calibration and 9,216 timed replies,",sum(c["matches"] for c in cells.values()),
          "timed matches, 144 complete cells, 192 paired comparisons and 12 summaries")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    check(p.parse_args().folder)
