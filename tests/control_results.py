"""Independent Q4_0 HTTP control checks, including predecessor balance."""
from collections import Counter,defaultdict
import csv
import json
import math
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from control_report import render

BASE=ROOT/"results/q4-control"
ARMS=("worker","sync","share","drain")


def check(folder):
    meta=json.loads((folder/"manifest.json").read_text())
    previous=json.loads((ROOT/"results/q4/main.manifest.json").read_text())
    assert meta["agents"]==list(range(1,17))
    assert meta["model"]==previous["model"] and meta["workload"]==previous["workload"]
    for k in ("system","os_version","cpu","mem_bytes","device"):
        assert meta[k]==previous[k]
    assert len(meta["binaries"])==3 and all(previous["binaries"][f]==v for f,v in meta["binaries"].items())
    data=[json.loads(r) for r in (folder/"trials.jsonl").read_text().splitlines()]
    assert len(data)==256
    targets=json.loads((ROOT/"examples/cues.json").read_text())
    blocks=defaultdict(list)
    cells=defaultdict(list)
    for r in data:
        cmd,s=r["cmd"],r["stats"]
        a,n=r["arm"],r["agents"]
        assert r["scope"]=="server" and cmd[:2]==["build/convoy","serve"]
        assert cmd[cmd.index("--model")+1]=="generated/cues-Q4_0.gguf"
        assert cmd[cmd.index("--mode")+1]==("interleaved" if a in ARMS[:2] else "convoy")
        assert cmd[cmd.index("--window-us")+1]=="0" and cmd[cmd.index("--slots")+1]=="4"
        assert ("--sync" in cmd)==(a!="worker") and ("--drain-victims" in cmd)==(a=="drain")
        assert not {"--uncached","--read-span","--sweep-turns","--cache-layout"} & set(cmd)
        assert s["max_turn_gap"]<=n and s["cache_bytes"]==4*6912 and s["expert_bytes"]==s["fetches"]*6912
        assert s["pread_calls"]>=3*s["fetches"] and s["completed"]==24 and s["accepted_tokens"]==100
        assert s["rank_outputs"]>0 and s["read_batches"]==s["fetches"]
        if n==1 or a in ARMS[:2]:assert s["additional_lanes"]==s["decode_shared_reads"]==0
        if a!="drain":assert s["eviction_assists"]==0
        assert sorted(s["task"] for s in r["samples"])==list(range(24))
        assert all(q["text"]==targets[q["task"]][1] for q in r["samples"])
        blocks[n,r["repeat"]].append(r)
        cells[n,a].append(r)
    assert len(cells)==len(blocks)==64
    for n in range(1,17):
        transitions=Counter()
        for rep in range(4):
            group=blocks[n,rep]
            assert len(group)==4 and len({tuple(r["order"]) for r in group})==1
            assert len({r["stats"]["rank_outputs"] for r in group})==1
            order=[r["arm"] for r in group]
            assert sorted(order)==sorted(ARMS)
            transitions.update(zip(order,order[1:]))
        assert transitions==Counter((x,y) for x in ARMS for y in ARMS if x!=y)
        for arm in ARMS:
            assert sorted(x["position"] for x in cells[n,arm])==list(range(4))
    def same(x,y):
        assert math.isclose(float(x),y,rel_tol=1e-9,abs_tol=1e-11),(x,y)
    values={}
    for key,group in cells.items():
        times=[r["stats"]["elapsed_ns"] for r in group]
        q=[s for r in group for s in r["samples"]]
        def total(k):
            return sum(r["stats"][k] for r in group)
        values[key]=dict(tasks_per_hour=96*3.6e12/sum(times),fetches=total("fetches"),
                         peak_mib=max(r["stats"]["peak_rss_bytes"] for r in group)/2**20,
                         p95_ms=sorted(r["elapsed_ns"] for r in q)[91]/1e6,
                         process_bytes_per_token=total("process_disk_read_bytes")/400,
                         device_ops_per_token=total("device_read_ops")/400,
                         shared_decode_reads=total("decode_shared_reads"))
    with (folder/"server.csv").open() as f:
        table=list(csv.DictReader(f))
    assert len(table)==64
    for item in table:
        for k,v in values[int(item["agents"]),item["arm"]].items():same(item[k],v)
    with (folder/"changes.csv").open() as f:
        delta=list(csv.DictReader(f))
    assert len(delta)==64
    for item in delta:
        n,a,b=int(item["agents"]),item["base"],item["candidate"]
        x,y=values[n,a],values[n,b]
        for k,out in (("fetches","load_change"),("tasks_per_hour","rate_change"),("p95_ms","p95_change")):
            same(item[out],y[k]/x[k]-1)
        wins=sum(rx["stats"]["elapsed_ns"]>ry["stats"]["elapsed_ns"]
                 for rx,ry in zip(cells[n,a],cells[n,b],strict=True))
        assert wins==int(item["wins"])
    for name,content in render(folder).items():
        assert (folder/name).read_text()==content
    print("Q4_0 controls verified, 256 runs and 6,144 HTTP answers")


if __name__=="__main__":
    check(BASE)
