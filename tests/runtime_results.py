"""Audit the register-tile comparison directly from compact per-request rows."""
from collections import defaultdict
import csv
import hashlib
import json
from fractions import Fraction
import math
from pathlib import Path
from statistics import median
import sys

ROOT=Path(__file__).resolve().parents[1]
ORIGINAL=ROOT/"results/swatch/performance"
LOCAL=("interleaved","single","grouped")
UP={"server":("ollama","llama-server"),"engine":("llama-batch",)}


def same(actual,value):
    if value is None:assert actual==""
    else:assert math.isclose(float(actual),float(value),abs_tol=1e-10,rel_tol=1e-10),(actual,value)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def csv_file(path):
    with path.open() as f:return list(csv.DictReader(f))


def read(folder):
    old=json.loads((ORIGINAL/"manifest.json").read_text())
    meta=json.loads((folder/"manifest.json").read_text())
    ref=json.loads((ORIGINAL.parent/"recall.json").read_text())
    assert meta["reference"]==sha(ORIGINAL.parent/"recall.json")
    assert meta["tuning"]==sha(ORIGINAL/"tuning.jsonl")
    assert meta["model"]==old["model"]==ref["training"]["sha256"]
    assert meta["inputs"]==old["inputs"]==ref["inputs"]
    assert meta["fields"]==["task","text","tokens","prefill","cached","reported_eval","first_ns","elapsed_ns"]
    for key in ("mem_bytes","system","cpu","os_version","device","min_free_percent","reserve_gib"):
        assert old[key]==meta[key]
    for name in ("llama-batch","ollama-fd","llama-server-fd"):
        assert old["binaries"]["build/"+name]==meta["binaries"]["build/"+name]
    proof=json.loads((folder/"parity.json").read_text())
    assert all(proof[k]==meta[k] for k in ("model","reference","binaries"))
    assert set(proof["policies"])=={a+suffix for a in LOCAL for suffix in ("","-neon")}
    for a,trial in proof["policies"].items():
        stats=trial["metrics"]
        assert trial["matching_outputs"]==stats["completed"]==len(ref["reference"])
        assert trial["matching_routes"]==stats["rank_outputs"]==sum(len(ids) for q in ref["reference"] for ids in q["routes"])
        assert stats["dispatches"]+stats["additional_lanes"]==6909
        assert stats["accepted_tokens"]==768 and bool(stats["neon_vectors"])==a.endswith("-neon")
        assert trial["shared"]==stats["decode_shared_reads"] and 0<=trial["diverged"]<=trial["shared"]
        if a.startswith("interleaved"):assert trial["shared"]==stats["additional_lanes"]==0
        else:assert trial["diverged"]>0
    original={}
    orders={}
    with (ORIGINAL/"trials.jsonl").open() as f:
        for line in f:
            r=json.loads(line)
            name={"convoy":"single","span4":"grouped"}.get(r["arm"],r["arm"])
            key=r["scope"],name,r["agents"]
            assert original.setdefault(key,r["cmd"])==r["cmd"]
            assert orders.setdefault((r["repeat"],r["agents"]),r["order"])==r["order"]
    rows={}
    for j in range(4):
        path=folder/f"block{j+1}.jsonl"
        expected={(s,a,n) for s,up in UP.items() for n in range(1,17)
                  for a in (*LOCAL,*(m+"-neon" for m in LOCAL),*up)}
        with path.open() as f:
            for line in f:
                r=json.loads(line)
                scope,a,n=r["scope"],r["arm"],r["agents"]
                k=scope,a,n
                expected.remove(k)
                neon=a.endswith("-neon")
                name=a.removesuffix("-neon")
                assert r["cmd"]==original[scope,name,n]+(["--f32-neon"] if neon else [])
                assert r["repeat"]==j and r["order"]==orders[j,n]
                obs=r["samples"]
                assert sorted(v[0] for v in obs)==list(range(32*j,32*j+32))
                private=ranks=accepted=0
                for i,text,tokens,prompt,cached,reported,first,elapsed in obs:
                    q=ref["reference"][i]
                    assert prompt==q["prompt_eval_count"]==61
                    assert list(text.encode())==q["token_ids"]
                    assert tokens==len(q["token_ids"])==6 and 0<first<=elapsed
                    assert reported==tokens+int(a in UP["server"])
                    assert 0<=cached<prompt and (a in UP["server"] or not cached)
                    private+=sum(len(set(ids)) for ids in q["routes"])
                    ranks+=sum(map(len,q["routes"]))
                    accepted+=tokens
                s=r["stats"]
                assert s["completed"]==32 and s["accepted_tokens"]==accepted==192 and s["elapsed_ns"]>0
                assert all(s[q]>=0 for q in ("device_read_ops","device_read_bytes","process_disk_read_bytes"))
                if a not in UP[scope]:
                    assert s["rank_outputs"]==ranks==9024
                    assert s["hits"]+s["fetches"]+s["additional_lanes"]==private
                    assert s["cache_bytes"]==196608 and s["expert_bytes"]==49152*s["fetches"]
                    assert s["dispatches"]==private-s["additional_lanes"]
                    assert s["f32_neon"]==neon and bool(s["neon_vectors"])==neon
                    assert 0<=s["neon_vectors"]<=3*ranks and s["neon_vectors"]%3==0
                    assert s["read_batches"]+s["merged_fetches"]==s["fetches"]
                    assert s["max_turn_gap"]<=s["turn_gap_limit"]==n
                    if name=="interleaved" or n==1:assert s["additional_lanes"]==0
                    if name!="grouped":assert s["eviction_assists"]==s["merged_fetches"]==0
                    assert not any(s[v] for v in ("rejected","cancelled","failures","active_requests","pending_ranks"))
                rows[k+(j,)]=r
        assert not expected
    return rows


def tables(folder,rows):
    cells={}
    for scope,others in UP.items():
        expected={(a,n) for n in range(1,17) for a in (*LOCAL,*(m+"-neon" for m in LOCAL),*others)}
        for line in csv_file(folder/(scope+".csv")):
            a,n=line["mode"],int(line["agents"])
            expected.remove((a,n))
            group=[rows[scope,a,n,j] for j in range(4)]
            data=[r["stats"] for r in group]
            samples=[v for r in group for v in r["samples"]]
            assert len(samples)==int(line["completed"])==128
            assert int(line["accepted_tokens"])==768 and int(line["prompt_tokens"])==7808
            assert int(line["cached_prompt_tokens"])==sum(v[4] for v in samples)
            times=[s["elapsed_ns"] for s in data]
            task_rate=Fraction(128*3600*10**9,sum(times))
            p95=sorted(v[-1] for v in samples)[121]
            peak=max(s["peak_rss_bytes"] for s in data)
            same(line["tasks_per_hour"],task_rate)
            same(line["p95_ms"],p95/1e6)
            same(line["p95_first_ms"],sorted(v[-2] for v in samples)[121]/1e6)
            same(line["peak_mib"],peak/2**20)
            for col,key in (("process_disk_bytes_per_token","process_disk_read_bytes"),
                            ("device_read_ops_per_token","device_read_ops"),
                            ("device_read_bytes_per_token","device_read_bytes")):
                same(line[col],sum(s[key] for s in data)/768)
            local=a not in others
            for key in ("fetches","rank_outputs","neon_vectors","owner_turns","read_batches","dispatches",
                        "additional_lanes","hits","pread_calls"):
                same(line[key],sum(s[key] for s in data) if local else None)
            same(line["tile_fraction"],sum(s["neon_vectors"] for s in data)/(3*36096) if local else None)
            cells[scope,a,n]=(times,task_rate,p95,peak,
                              sum(s["fetches"] for s in data) if local else None,
                              sum(s["read_batches"] for s in data) if local else None)
        assert not expected
    return cells


def comparisons(folder,cells):
    all_pairs=defaultdict(dict)
    def change(x,y):return Fraction(x,y)-1 if y else None
    for row in csv_file(folder/"comparisons.csv"):
        s,a,b,n=row["scope"],row["candidate"],row["control"],int(row["agents"])
        x,y=cells[s,a,n],cells[s,b,n]
        assert n not in all_pairs[s,a,b]
        wins=sum(p<q for p,q in zip(x[0],y[0],strict=True))
        assert wins==int(row["faster_blocks"])
        ratios=[change(u,v) for u,v in zip(x[1:],y[1:],strict=True)]
        for col,value in zip(("rate_change","p95_change","peak_change","load_change","batch_change"),ratios,strict=True):
            same(row[col],value)
        def drop(data,j):return sum(data[:j]+data[j+1:])
        omitted=[change(drop(y[0],i),drop(x[0],i)) for i in range(4)]
        same(row["omit_min_rate"],min(omitted))
        same(row["omit_max_rate"],max(omitted))
        all_pairs[s,a,b][n]=(ratios,wins,min(omitted),max(omitted))
    expected=set()
    for s,up in UP.items():
        expected.update((s,a+"-neon",a) for a in LOCAL)
        for suffix in ("","-neon"):
            expected.add((s,"single"+suffix,"interleaved"+suffix))
            expected.update((s,"grouped"+suffix,b) for b in ("single"+suffix,"interleaved"+suffix,*up))
    assert set(all_pairs)==expected
    for row in csv_file(folder/"summary.csv"):
        key=row["scope"],row["candidate"],row["control"]
        expected.remove(key)
        block=all_pairs[key]
        assert set(block)==set(range(1,17))
        high=[block[n] for n in range(8,17)]
        def mid(k):
            column=[v[0][k] for v in high]
            return median(column) if None not in column else None
        for name,i in (("median_rate",0),("median_p95",1),("median_loads",3),("median_batches",4)):
            same(row[name],mid(i))
        assert int(row["wins_1_16"])==sum(r[0][0]>0 for r in block.values())
        wins=sum(v[1] for v in high)
        assert int(row["wins_8_16"])==wins
        assert int(row["stable_gains"])==sum(v[2]>0 for v in high)
        assert int(row["stable_losses"])==sum(v[3]<0 for v in high)
        if key[1:]==("grouped-neon","grouped"):
            assert row["qualifies"]==str(mid(0)>Fraction(1,20) and mid(1)<=0 and wins>=19)
        else:assert not row["qualifies"]
    assert not expected
    return 16*len(all_pairs)


def check(folder):
    rows=read(folder)
    cells=tables(folder,rows)
    pair_count=comparisons(folder,cells)
    print(len(rows),"matched trials,",len(rows)*32,"exact answers,",len(cells),"cells,",pair_count,"comparisons")


if __name__=="__main__":
    check(Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/"results/runtime")
