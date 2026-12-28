"""Audit both layout arms directly from recorded counters and per-task times."""
from collections import defaultdict
import csv
import json
import math
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from layouts import outputs

BASE=ROOT/"results/layout"


def verify(profile,agents):
    folder=BASE/profile
    for name,value in outputs(folder).items():
        assert (folder/name).read_text()==value,name
    manifest=json.loads((folder/"manifest.json").read_text())
    assert manifest["agents"]==list(agents)
    assert manifest["uncached"]==(profile!="cache")
    rows=[json.loads(line) for line in (folder/"trials.jsonl").read_text().splitlines()]
    cells=defaultdict(list)
    first=defaultdict(int)
    assert len(rows)==len(agents)*16
    for a,b in zip(rows[::2],rows[1::2],strict=True):
        for field in ("scope","agents","repeat","order"):
            assert a[field]==b[field]
        assert a["cmd"][:-1]==b["cmd"][:-1]
        assert {a["layout"],b["layout"]}=={"slots","planes"}
        first[a["scope"],a["agents"],a["layout"]]+=1
        for r in (a,b):
            s=r["stats"]
            assert s["cache_bytes"]==196608 and s["max_turn_gap"]<=r["agents"]
            assert s["accepted_tokens"]==100 and s["completed"]==24
            assert s["expert_bytes"]==49152*s["fetches"]
            assert s["dispatches"]==s["fetches"]+s["hits"]
            if s["pread_calls"]==3*s["read_batches"]:
                assert s["pread_calls"]<=s["io_segments"]<=3*s["fetches"]
                if r["layout"]=="slots":assert s["io_segments"]==3*s["fetches"]
            assert s["contiguous_reads"]<=s["pread_calls"]
            cells[r["scope"],r["agents"],r["layout"]].append(r)
    assert len(first)==len(cells)==4*len(agents)
    assert all(n==2 for n in first.values())
    for scope in ("engine","server"):
        with (folder/(scope+".csv")).open() as f:table=list(csv.DictReader(f))
        assert len(table)==len(agents)*2
        for r in table:
            group=cells[scope,int(r["agents"]),r["layout"]]
            assert len(group)==4
            def total(key):
                return sum(item["stats"][key] for item in group)
            def check(key,value):
                assert math.isclose(float(r[key]),value,rel_tol=1e-10),(r,key,value)
            latency=sorted(task["elapsed_ns"] for item in group for task in item["samples"])
            assert len(latency)==96
            check("p95_ms",latency[91]/1e6)
            check("tasks_per_hour",96*3.6e12/total("elapsed_ns"))
            check("process_bytes_per_payload_byte",total("process_disk_read_bytes")/total("expert_bytes"))
            check("peak_mib",max(item["stats"]["peak_rss_bytes"] for item in group)/(2**20))
            for metric,column in (("process_disk_read_bytes","process_bytes_per_token"),
                                  ("device_read_ops","device_ops_per_token"),
                                  ("device_read_bytes","device_bytes_per_token"),
                                  ("io_segments","segments_per_token")):
                check(column,total(metric)/400)
    print(profile,len(rows),"layout runs,",len(rows)*24,"checked responses")
    return manifest


if __name__=="__main__":
    a=verify("disk",range(1,17))
    assert verify("confirm",range(1,17))==a
    b=verify("cache",[1,4,8,16])
    for key in ("model","sources","binaries","workload","device"):
        assert a[key]==b[key]
    ref=ROOT/"results/ranges"
    for name in ("parity.json","quantized.json"):
        before=json.loads((ref/name).read_text())
        after=json.loads((BASE/name).read_text())
        for old,new in zip(before.get("variants",[before]),after.get("variants",[after]),strict=True):
            assert old["reference"]==new["reference"]
            assert all(t["match"]==old["reference"] for t in new["trials"])
            if "variant" in new:
                assert new["sha256"]==old["sha256"]
                assert all(t["bands"]==(1 if new["variant"]=="mixed" else 3) for t in new["trials"])
    print("all grouped and quantized implementations agree on route and token fingerprints")
