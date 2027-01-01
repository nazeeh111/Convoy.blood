"""Verify released cache ceilings against the earlier wave and prompt records."""
from collections import Counter,defaultdict
import csv
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
import pair_report

TRACE=ROOT/"results/trace"
DIGEST="3a96aba7a54cc4a055fed2d790e49c08c62b1fe8fff94fb427423fbeb1d3872d"


def check(folder):
    assert hashlib.sha256((folder/"runs.json").read_bytes()).hexdigest()==DIGEST
    rows=pair_report.read(folder)
    regenerated=pair_report.outputs(rows)
    for name,data in regenerated.items():
        assert (folder/name).read_bytes()==data.encode()
    assert len(rows)==112 and sum(r["cells"] for r in rows)==195016004
    assert sum(len(r["pair"]) for r in rows)==1108
    assert sum(r["bound"]>r["baseline"] for r in rows)==93
    prompt=defaultdict(list)
    tails=defaultdict(list)
    for r in json.loads((TRACE/"prompts/whole.json").read_text())["trials"]:
        for p,t in zip(r["prompt"][:r["tasks"]],r["positions"][:r["tasks"]],strict=True):
            prompt[r["model"]].append(p)
            tails[r["model"]].append(t-p)
    with (TRACE/"mandatory.csv").open() as raw:
        old={(r["model"],int(r["agents"]),int(r["first"])):r for r in csv.DictReader(raw)
             if r["slots"]=="8" and r["skew"]=="0"}
    buckets=defaultdict(Counter)
    for r in rows:
        key,name,start,n = r["scope"],r["model"],r["start"],r["agents"]
        depth=16 if name=="olmoe" else 24
        if key=="suffix":
            ref=old[name,n,start]
            assert r["ranks"]==int(ref["demand"])==r["keys"]
            assert r["aligned"]==int(ref["mandatory"])
            assert r["aligned_lru"]==int(ref["fanout"])
        else:
            count=tails[name][start:start+n] if key=="whole" else [4]*n
            assert r["rows"]==[(t+1)*depth for t in count]
            assert r["ranks"]==depth*8*(sum(prompt[name][start:start+n])+sum(count))
        item=buckets[key,name,n]
        assert start==n*item["cohorts"]
        item.update(cohorts=1,tighter=int(r["baseline"]<r["bound"]))
        for k in ("ranks","keys","distinct","baseline","projection","aligned","aligned_lru"):
            item[k]+=r[k]
        item["bound"]+=max(r["baseline"],r["projection"])
        item["open_loads"]+=r["aligned"]-max(r["baseline"],r["projection"])
    assert len(buckets)==18 and buckets["starts","olmoe",2]["open_loads"]==235
    assert buckets["suffix","olmoe",16]["open_loads"]==26623
    with (folder/"summary.csv").open() as f:
        for r in csv.DictReader(f):
            key=r.pop("scope"),r.pop("model"),int(r.pop("agents"))
            expected=buckets.pop(key)
            assert expected["cohorts"]==len(prompt[key[1]])//key[2]
            assert {k:int(v) for k,v in r.items()}==dict(expected)
    assert not buckets
    print("112 cohorts, 1,108 pair calculations and 195,016,004 cells. Earlier wave optima and coverage agree.")


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    check(TRACE/"finite")
