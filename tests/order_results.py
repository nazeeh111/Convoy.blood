"""Recalculate owner-policy metrics from the checked HTTP and engine outputs."""
import csv
from collections import defaultdict
import json
import math
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from layouts import outputs
from sharing import check

BASE=ROOT/"results/orders"


def audit(folder,counts):
    meta=json.loads((folder/"manifest.json").read_text())
    assert meta["sweep_turns"]==32 and meta["agents"]==counts
    assert meta["reserve_gib"]==40 and meta["min_free_percent"]==16
    assert meta["uncached"]==(folder.name=="disk")
    for name,content in outputs(folder).items():
        assert (folder/name).read_text()==content
    rows=[json.loads(line) for line in (folder/"trials.jsonl").read_text().splitlines()]
    assert len(rows)==len(counts)*16
    groups=defaultdict(list)
    first=defaultdict(int)
    for a,b in zip(rows[::2],rows[1::2],strict=True):
        assert all(a[k]==b[k] for k in ("agents","scope","repeat","order"))
        assert {a["owner"],b["owner"]}=={"cyclic","sweep"}
        first[a["scope"],a["agents"],a["owner"]]+=1
        cyclic,sweep=sorted((a,b),key=lambda r:r["owner"])
        assert sweep["cmd"]==cyclic["cmd"]+["--sweep-turns","32"]
        assert a["stats"]["rank_outputs"]==b["stats"]["rank_outputs"]
        for r in (a,b):
            n=r["agents"]
            st=r["stats"]
            d=32 if r["owner"]=="sweep" else 0
            assert st["sweep_turns"]==d and st["max_turn_gap"]<=st["turn_gap_limit"]==n+d
            assert 0<=st["urgent_turns"]<=st["owner_turns"]<=st["dispatches"]
            assert d or not st["urgent_turns"]
            assert st["completed"]==24 and st["accepted_tokens"]==100
            assert st["cache_bytes"]==196608 and st["cache_bands"]==3
            assert st["expert_bytes"]==st["fetches"]*49152
            assert st["pread_calls"]>=3*st["read_batches"]>0
            groups[r["scope"],n,r["owner"]].append(r)
    assert len(first)==len(groups)==4*len(counts) and all(x==2 for x in first.values())
    for scope in ("server","engine"):
        with (folder/(scope+".csv")).open() as f:
            for row in csv.DictReader(f):
                group=groups.pop((scope,int(row["agents"]),row["owner"]))
                assert len(group)==4
                stats=[r["stats"] for r in group]
                requests=[q for r in group for q in r["samples"]]
                assert len(requests)==96
                def total(field):
                    return sum(s[field] for s in stats)
                def same(field,val):
                    assert math.isclose(float(row[field]),val,rel_tol=1e-10),field
                for k in ("owner_turns","urgent_turns","fetches","decode_misses"):
                    same(k,total(k))
                same("shared_decode_reads",total("decode_shared_reads"))
                same("max_turn_gap",max(s["max_turn_gap"] for s in stats))
                same("worst_first_dispatch_ms",max(s["max_first_dispatch_ns"] for s in stats)/1e6)
                same("peak_mib",max(s["peak_rss_bytes"] for s in stats)/1048576)
                same("tasks_per_hour",96*3.6e12/total("elapsed_ns"))
                same("p95_ms",sorted(q["elapsed_ns"] for q in requests)[91]/1e6)
                same("p95_first_ms",sorted(q["first_ns"] for q in requests)[91]/1e6)
                for field,metric in (("device_ops_per_token","device_read_ops"),
                                     ("device_bytes_per_token","device_read_bytes"),
                                     ("process_bytes_per_token","process_disk_read_bytes"),
                                     ("calls_per_token","pread_calls"),("logical_bytes_per_token","expert_bytes")):
                    same(field,total(metric)/400)
    assert not groups
    print(folder.name,len(rows),"timed trials,",24*len(rows),"exact responses")
    return meta


def correctness():
    plain=json.loads((ROOT/"results/layout/parity.json").read_text())
    run=json.loads((BASE/"parity.json").read_text())
    assert run["reference"]==plain["reference"] and run["sweep_turns"]==32
    assert len(run["trials"])==21
    assert {t["agents"] for t in run["trials"]}==set(range(1,17))
    for t in run["trials"]:
        assert t["match"]==plain["reference"]
        assert t["max_turn_gap"]<=t["turn_gap_limit"]==32+t["agents"]
    previous=json.loads((ROOT/"results/layout/quantized.json").read_text())
    current=json.loads((BASE/"quantized.json").read_text())
    assert len(current["variants"])==5 and current["sweep_turns"]==32
    for a,b in zip(previous["variants"],current["variants"],strict=True):
        assert a["reference"]==b["reference"] and a["sha256"]==b["sha256"]
        assert len(b["trials"])==3
        for trial in b["trials"]:
            assert trial["match"]==a["reference"] and trial["max_turn_gap"]<=trial["agents"]+32
    for lang,streams in (("python",16),("javascript",4)):
        sdk=json.loads((BASE/(lang+".json")).read_text())
        assert sdk["streams"]==streams and sdk["metrics"]["sweep_turns"]==32
        assert sdk["metrics"]["max_turn_gap"]<=32+streams
    chat=json.loads((BASE/"conversations.json").read_text())
    base=json.loads((ROOT/"results/layout/conversations.json").read_text())
    assert chat["sweep_turns"]==32 and chat["chat"]["completed"]==32
    for k in ("raw","chat"):
        assert chat[k]["match"]==base[k]["match"]
    proof=json.loads((BASE/"reads.json").read_text())
    assert proof["sweep_turns"]==32 and proof["engine"]==run["engine"]
    print("shared loads after divergence",check(proof)["grouped"]["diverged"])
    return run


if __name__=="__main__":
    reg=correctness()
    a=audit(BASE/"disk",list(range(1,17)))
    b=audit(BASE/"cache",[1,4,8,12,16])
    for key in ("binaries","sources","model","workload","device","cpu"):
        assert a[key]==b[key]
    assert a["binaries"]["build/convoy"]==reg["engine"]
    assert reg["library"] in a["binaries"].values()
