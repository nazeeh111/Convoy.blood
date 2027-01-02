"""Attribute the full, uneven pretrained route replay to order, grouping and replacement.

Run on the original anonymous selections with the symbolic host. The independently
verified historical event digests bind the complete pre-index trace. A new
executable has to reproduce those streams byte for byte before scoring.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"bench"))
import pair_study
import routed_work as work
from cache_bound import require
from dispatch_order import fixed_order
from lead import Demand, certificate

BASE = ROOT/"results/trace/prompts/whole.json"
OUTPUT = ROOT/"results/trace/frontier/whole.json"


def compare(runtime, case, r, inputs, progress):
    name,n,start,price,policy = case
    work.validate(r,case,work.fingerprint(inputs,n,start))
    wave,depth,experts = work.cohort(inputs,n,start)
    exe,env = runtime
    cmd = [exe,"engine","--model","trace","--lanes",n,"--slots",8,"--ctx",256,
           "--read-span",4,"--window-us",100,"--batch",64,"--timeout-ms",3600000,
           "--cache-layout","planes","--sync","--ready-groups"]
    if progress:
        cmd.append("--progress-order")
    p = subprocess.run(list(map(str,cmd)),cwd=exe.parent,env=env,capture_output=True,
                       input=work.host.packet(wave,depth,experts,price),timeout=900)
    events = hashlib.sha256(p.stdout).hexdigest()
    require(p.returncode == 0 and (progress or events==r["events"]),
            "changed rank, service, read or wait event")
    m = json.loads(p.stderr.decode().splitlines()[-2])
    require(m["rank_outputs"]==r["ranks"] and 1<=m["max_turn_gap"]<=n and
            m.get("progress_order",False) is progress, "inconsistent ranks, policy or turn limit")
    if progress:
        r=dict(r,events=events,loads=m["fetches"],hits=m["hits"],batches=m["read_batches"])
    else:
        require(m["max_turn_gap"]==r["gap"] and m["fetches"]==r["loads"] and m["read_batches"]==r["batches"],
                "inconsistent replay counters")
    lanes = [pair_study.route(t,experts,depth,"whole") for t in wave if t]
    d = Demand.collect(lanes)
    # Read order from the binary event stream, independently of audit tags.
    keys, widths, ranks = [], [], []
    outstanding = set()
    highest = 0
    lead = [0]*len(d.waves)
    for kind, count, row, a, b in work.host.EVENT.iter_unpack(p.stdout):
        if kind==1:
            require(not outstanding and not ranks, "nested batch")
            widths.append(count)
            outstanding.update(range(a,a+count))
        elif kind==2:
            ranks.append(row)
        elif kind==3:
            require(len(ranks)==count and bool(outstanding)==bool(b), "incomplete dispatch")
            if b:
                outstanding.remove(a)
            else:
                widths.append(1)
            keys.append(row*experts+a)
            for i in sorted(set(ranks)):
                highest = max(highest,i)
                lead[i] = highest
            ranks.clear()
    require(not ranks and not outstanding and len(keys)==r["loads"]+r["hits"],
            "incomplete order or hit count")
    for i in range(1,len(lead)):
        lead[i] = max(lead[i],lead[i-1])
    peak = max(h-i for i,h in enumerate(lead))
    grouped = fixed_order(keys,8,widths)
    scalar = fixed_order(keys,8)
    aligned = d.cost(8)
    floor = certificate(d,8,peak)["floor"]
    require(floor<=scalar<=grouped<=r["loads"] and floor<=aligned, "order contradicts proven floor")
    return dict(name=name, first=start+1, tasks=len(lanes), events=r["events"], loads=r["loads"],
                peak_lead=peak, over_three=sum(h-i>3 for i,h in enumerate(lead)),
                positions=len(lead), grouped=grouped, scalar=scalar, aligned=aligned, floor=floor)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--binary",type=Path)
    p.add_argument("--progress-order",action="store_true")
    p.add_argument("--routes",type=Path,default=ROOT/".local/traces")
    p.add_argument("--out",type=Path,help="save to a new path instead of comparing with the public data")
    p.add_argument("--reserve-gib",type=int,default=2)
    p.add_argument("--min-free-percent",type=int,default=16 if sys.platform=="darwin" else 0)
    p.add_argument("--cxx",default=os.environ.get("CXX","c++"))
    o=p.parse_args()
    if not __debug__ or o.reserve_gib<1 or not 0<=o.min_free_percent<=100:
        p.error("enable assertions and choose valid resource limits")
    if o.out and (o.out.exists() or o.out.is_symlink() or not o.out.parent.is_dir()):
        p.error("use a new file in an existing directory")
    doc=json.loads(BASE.read_text())
    rows=[]
    with work.test_engine(o) as runtime:
        for name in work.MODELS:
            data=work.traces(o.routes,name)
            for case,r in zip(work.plan("whole"),doc["trials"],strict=True):
                if case[0]!=name:
                    continue
                work.guard(runtime[0].parent,o.reserve_gib,o.min_free_percent)
                row=compare(runtime,case,r,data,o.progress_order)
                print(row,flush=True)
                rows.append(row)
        result=dict(base=work.digest(BASE),binary=work.digest(runtime[0]),runs=rows)
    if o.out:
        with o.out.open("x") as f:
            json.dump(result,f,indent=2)
            f.write("\n")
    else:
        if o.progress_order:
            archived = json.loads((OUTPUT.parent/"progress.json").read_text())["trials"]
            predicted = [r["events"] for r in archived if r["policy"]=="adaptive" and r["suite"]=="whole"]
            require(predicted==[r["events"] for r in rows],"different progress stream")
        published=json.loads((OUTPUT.with_name("advanced.json") if o.progress_order else OUTPUT).read_text())
        require(result["base"]==published["base"] and rows==published["runs"],"different replay")
    print("All four event streams decomposed. Verify new progress runs against the independent study.")


if __name__=="__main__":
    main()
