"""Predict the short public comparisons in memory without a compiler or scratch files.

Uses only the local, pinned, public routing archives. A prediction has no
native verification until the separately compiled study agrees with it.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
from pathlib import Path
import sys
import json

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from policy_model import simulate
import progress_report as report
from progress_study import grid, work, ARMS
from read_audit import require


def predict(case, data):
    suite,ref,policy=case
    name,n,start,price=(ref[k] for k in report.study.WAVE)
    group,depth,experts=work.cohort(data[name],n,start)
    require(work.fingerprint(data[name],n,start)["trace"]==ref["trace"],"different input trace")
    require(suite=="starts","only project the short workloads")
    log,m,t=simulate(group,depth,price,ARMS[policy],8,record=True)
    counts,first,last,elapsed=work.host.audit(log,group,depth,price)
    waits=counts.pop("waits",0)
    require(first==t["first_output"] and last==t["completion"] and elapsed==m["elapsed_ns"],
            "independent event clock disagrees")
    row=dict(suite=suite,model=name,lanes=n,offset=start,profile=price,policy=policy,
             tasks=ref["tasks"],trace=ref["trace"],events=sha256(log).hexdigest(),
             records=len(log)//work.host.EVENT.size,ranks=m["rank_outputs"],elapsed=elapsed,
             first=first,finish=last,loads=m["fetches"],batches=m["read_batches"],hits=m["hits"],
             waits=waits,immediate=m.get("adaptive_ready_groups",0),peak=m["adaptive_peak_span"],
             increases=m["adaptive_increases"],decreases=m["adaptive_decreases"],
             read_ns=m["read_ns"],wait_ns=t["wait_ns"],idle_ns=t["idle_ns"],
             gap=m["max_turn_gap"],shared=dict(counts))
    report.validate(row,case)
    return row


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--routes",type=Path,default=ROOT/".local/traces")
    p.add_argument("--emit",action="store_true",help="write only anonymous predictions to standard output")
    o=p.parse_args()
    data={m:work.traces(o.routes,m,4) for m in work.MODELS}
    expected=None if o.emit else json.loads((report.FOLDER/"progress.json").read_text())["trials"]
    for i,case in enumerate(grid()):
        if case[0]=="whole":
            continue
        row=predict(case,data)
        if o.emit:
            print(json.dumps(row,separators=(",",":")),flush=True)
        else:
            require(row==expected[i],f"different prediction at trial {i+1}")
    if not o.emit:
        print("144 complete short workloads agree with the published event digests and counters")


if __name__=="__main__":
    main()
