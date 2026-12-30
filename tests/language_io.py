"""Independent comparisons using integer crossover tests and raw workload totals."""
from __future__ import annotations

from collections import Counter,defaultdict
import csv
from fractions import Fraction
from itertools import product
import json
import math
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from language_io import sensitivity


def thresholds():
    count=0
    for a,b,s,t in product(range(10),range(10),range(1,6),range(1,6)):
        x,y=Fraction(a,s),Fraction(b,t)
        side,gap,pct=sensitivity(a,s,b,t)
        if x==y:assert (side,gap,pct)==("tie",0,None)
        else:
            assert side==("candidate" if x>y else "control")
            big,high,small,low=(a,s,b,t) if x>y else (b,t,a,s)
            target=next(i for i in range(big+1) if Fraction(big-i,high)<=Fraction(small,low))
            assert gap==target and math.isclose(pct,target/big)
        count+=1
    assert sensitivity(None,2,0,1)==sensitivity(0,2,None,2)==("unknown",None,None)
    print(count,"drive crossovers checked, including unequal token denominators and zero counts")


def check(folder):
    ref=json.loads((folder.parent/"reference.json").read_text())["test"]["routes"]
    sizes=[]
    for item in ref:
        uses=0
        for row in item["routes"]:
            seen=0
            for k in row:seen|=1<<k
            uses+=seen.bit_count()
        sizes.append(uses)
    with (folder/"trials.jsonl").open() as f:observed=[json.loads(line) for line in f]
    local=("interleaved","single","grouped")
    counts=defaultdict(Counter)
    missing=set()
    for row in observed:
        key=row["scope"],row["arm"],row["agents"]
        s=row["stats"]
        values=counts[key]
        values["accepted"]+=sum(t[2] for t in row["samples"])
        for name in ("process_disk_read_bytes","device_read_ops"):
            if s.get(name) is None or s[name]<0:missing.add((key,name))
            else:values[name]+=s[name]
        if row["arm"] in local:
            for k in ("hits","fetches","additional_lanes","pread_calls","read_batches"):
                values[k]+=s[k]
            expected=sum(sizes[i] for i in row["order"])
            values["mismatch"]+=int(s["hits"]+s["fetches"]+s["additional_lanes"]!=expected)
    assert len(counts)==144 and all(q["accepted"]==2048 for q in counts.values())
    seen=set()
    with (folder/"balance.csv").open() as f:
        for row in csv.DictReader(f):
            scope,arm,n=row["scope"],row["candidate"],int(row["agents"])
            key=scope,arm,n
            assert key not in seen and arm in local[1:]
            seen.add(key)
            a,b=counts[key],counts[scope,"interleaved",n]
            assert int(row["independent_uses"])==sum(sizes)
            assert int(row["unmatched_control_blocks"])==b["mismatch"]
            assert int(row["unmatched_candidate_blocks"])==a["mismatch"]
            assert int(row["saved_dispatches"])==b["hits"]+b["fetches"]-a["hits"]-a["fetches"]
            assert int(row["fewer_hits"])==b["hits"]-a["hits"]
            assert int(row["saved_loads"])==b["fetches"]-a["fetches"]
            assert int(row["saved_payload_bytes"])==49152*(b["fetches"]-a["fetches"])
            assert int(row["saved_read_batches"])==b["read_batches"]-a["read_batches"]
            assert int(row["fewer_positional_calls"])==b["pread_calls"]-a["pread_calls"]
    assert len(seen)==64
    seen=set()
    with (folder/"drive.csv").open() as f:
        for row in csv.DictReader(f):
            scope,arm,ctrl,n=row["scope"],row["candidate"],row["control"],int(row["agents"])
            assert (scope,arm,ctrl,n) not in seen and arm!=ctrl
            seen.add((scope,arm,ctrl,n))
            def value(a,side):
                k=scope,a,n
                assert k in counts
                s=counts[k]
                for source,column in (("device_read_ops","ops_per_token"),("process_disk_read_bytes","process_B_per_token")):
                    actual=row[side+"_"+column]
                    if (k,source) in missing:assert not actual
                    else:assert float(actual)==s[source]/2048
                return None if (k,"device_read_ops") in missing else s["device_read_ops"]
            a,b=value(arm,"candidate"),value(ctrl,"control")
            if a is None or b is None:
                assert row["higher_device_rate"]=="unknown" and not row["ops_needed_to_erase_gap"]
            else:
                assert int(row["ops_needed_to_erase_gap"])==abs(a-b)
                if a==b:assert row["higher_device_rate"]=="tie" and not row["fraction_of_higher"]
                else:
                    assert row["higher_device_rate"]==("candidate" if a>b else "control")
                    assert math.isclose(float(row["fraction_of_higher"]),abs(a-b)/max(a,b))
    assert len(seen)==192
    print("64 cache balances and 192 device comparisons checked from raw observations")


if __name__=="__main__":
    thresholds()
    if len(sys.argv)>1:check(Path(sys.argv[1]))
