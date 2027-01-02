"""Check the progress policy, individual timers, receipt identities and negative controls."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
import progress_report as report
import policy_model
import readstudy
import route_lab


def refuses(fn,*args):
    try:
        fn(*args)
    except ValueError:
        return
    raise AssertionError("accepted a corrupted record")


def deadlines():
    """Enumerate feasible deadline vectors and independently try every first choice."""
    from itertools import product
    from policy_model import Row
    from sweep_replay import deadline_owner
    checked=0
    for n in range(1,6):
        for due in product(range(1,n+1), repeat=n):
            if any(i>d for i,d in enumerate(sorted(due),1)):
                continue
            possible=[]
            for pick in range(n):
                remaining=sorted(d for j,d in enumerate(due) if j!=pick)
                if all(j<=d for j,d in enumerate(remaining,2)):
                    possible.append(pick)
            rows=[Row(d,0,0,{i:0}) for i,d in enumerate(due)]
            for cursor in range(n):
                steps=[(3*i+cursor)%5 for i in range(n)]
                actual,_=deadline_owner(rows,cursor,0,1,n,progress=steps)
                assert actual==min(possible,key=lambda i:(steps[i],(i-cursor)%n))
                checked+=1
    # In every round all 15 competitors are renewed at position zero.
    # The last, far-advanced request must still be served every sixteenth turn.
    previous=0
    served=[]
    cursor=0
    for t in range(64):
        rows=[Row(t,0,0,{i:0}) for i in range(15)]+[Row(previous,0,0,{15:0})]
        owner,tight=deadline_owner(rows,cursor,0,1,t,progress=[0]*15+[10000+len(served)])
        if owner==15:
            assert tight
            previous=t+1
            served.append(previous)
        cursor=(owner+1)%16
    assert served==[16,32,48,64]
    print(checked,"feasible owner choices and adversarial renewals verified")


def checks():
    folder=report.FOLDER
    cases=list(report.study.grid())
    assert len(cases)==156
    histograms, orders, rows=report.summary(folder)
    assert len(histograms)==10 and len(orders)==8
    assert len(rows)==156 and len(report.FIXED)==24
    for key, value in (("records",-1), ("waits",-1), ("shared",{}), ("gap",17),
                       ("ranks",1), ("policy","fixed-4-0"), ("read_ns",0)):
        refuses(report.validate,dict(rows[0], **{key:value}),cases[0])
    # Recompute all summary denominators without the report aggregator.
    for r,case in zip(rows,cases,strict=True):
        suite,source,name=case
        assert source["trace"]==r["trace"] and r["ranks"]==source["ranks"]
        assert r["elapsed"]==5000*r["ranks"]+r["read_ns"]+r["wait_ns"]+r["idle_ns"]
        assert 0 < r["gap"] <= r["lanes"]
        if r["profile"]=="warm" and name=="adaptive":
            assert r["waits"]==r["increases"]==r["decreases"]==0
        assert r["tasks"]==sum(v>0 for v in r["finish"])
    for (suite,model,price),cells in histograms.items():
        for name,cell in cells.items():
            matches=[r for r in rows if (r["suite"],r["model"],r["profile"],r["policy"])==
                     (suite,model,price,name)]
            if not matches:
                continue
            values=sorted(t for r in matches for t in r["finish"] if t)
            assert len(values)==(36 if model=="olmoe" else 12)
            assert cell["p95"]==values[(len(values)*19+19)//20-1]
            assert cell["slowest"]==values[-1] and cell["elapsed"]==sum(r["elapsed"] for r in matches)
    first=rows[0]
    assert first["loads"]==125752 and first["gap"]==16
    assert [r["peak_lead"] for r in orders]==[45,68,66,51,2,2,3,2]
    assert (folder/"PROGRESS.md").read_text()==report.report(folder)
    print(len(rows),"progress and fixed cases checked against workload and clock constraints")


def pilot():
    d=json.loads((report.FOLDER/"pilot.json").read_text())
    readstudy.check(d)
    c=d["comparison"]
    config=c["settings"]
    assert config["progress_order"] and config["ready_groups"] and config["lanes"]==2
    assert config["controller"]==json.loads((report.FOLDER/"progress.json").read_text())["controller"]
    assert len(c["trials"])==28 and d["work"]["comparison_tasks"]==224
    for key in ("audit","http","plan"):
        fake=deepcopy(d)
        data=fake[key] if key=="plan" else fake[key]["metrics"]
        data["progress_order"]=False
        refuses(readstudy.check,fake)
    for name in ("adaptive","progress-2-0","deadline-1-0","fixed-1-0"):
        fake=deepcopy(d)
        trial=next(row for row in fake["comparison"]["trials"] if row["policy"]==name)
        m=trial["phases"][0]["metrics"]
        m["progress_order"]=not m.get("progress_order",False)
        refuses(readstudy.check,fake)
    print("Verified the Cues smoke test and rejected substituted pilot and trial policies")


def exercise():
    for width in (1,2,4,16):
        for grace in (0,32):
            arms=policy_model.policies(width,grace,True,True,True)
            assert len(arms)==3*width*(1+bool(grace))+2
            for name,arm in arms.items():
                assert arm["progress"]==(name=="adaptive" or name.startswith("progress-"))
    refuses(policy_model.policies,2,1,False,True,True)
    plan=route_lab.example("language",4,2,2,100,progress=True,ready=True,plan_only=True)
    assert plan["work"]["policies"]==14 and plan["progress_order"]
    print("Fixed progress, cyclic and nearby controls include the same widths and grace ceilings")


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    exercise()
    deadlines()
    checks()
    pilot()
