"""Independently check grouped and scalar optima, replay and corrupt an order audit."""
from __future__ import annotations

import copy
from functools import lru_cache
import itertools
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from dispatch_order import fixed_order, reconstruct


def exact(waves, slots):
    @lru_cache(None)
    def solve(i, resident):
        if i == len(waves):
            return 0
        demand = frozenset(waves[i])
        spare = resident-demand
        keep = min(len(spare),slots-len(demand))
        return len(demand-resident)+min(solve(i+1, demand.union(items))
                                       for items in itertools.combinations(spare,keep))
    result = solve(0, frozenset())
    solve.cache_clear()
    return result


def replacement():
    cases = 0
    # Every one-to-three-key order in a three-key universe, followed
    # by disjoint and overlapping demands. Check every compulsory admission.
    choices = [(0,), (1,), (2,), (0,1), (2,0), (1,2), (0,2,1)]
    for waves in itertools.product(choices, repeat=4):
        for slots in range(max(map(len,waves)),4):
            keys = [k for wave in waves for k in wave]
            widths = list(map(len,waves))
            best = exact(waves, slots)
            assert best == fixed_order(keys, slots, widths)
            scalar = fixed_order(keys, slots)
            assert scalar == exact([(k,) for k in keys], slots) <= best
            cases += 1
    assert fixed_order([0,1,2,0],2,[1,2,1]) == 4
    assert fixed_order([0,1,2,0],2) == 3
    print(cases, "scalar and grouped cache optima independently verified")


def encode(step, slot, tag):
    return 257*(2*step+slot)+tag


def check_order():
    # Two simultaneous consumers of a real rank, repeated across one
    # prompt. A two-key group starts on its higher ID. End on a hit.
    row = dict(order_lanes=2,order_lane=0,layers=[0,0], routes=[[1,0,1,0],[0]], order_slots=2,
               dispatch_order=[[encode(1,0,18),encode(2,1,17)]*2,[encode(3,1,0)]])
    peer = dict(order_lanes=2,order_lane=1,layers=[0],routes=[[1]],order_slots=2,dispatch_order=[[encode(1,0,18)]])
    result, positions = reconstruct([row,peer],2)
    assert positions==[0,0] and result["loads"]==2 and result["dispatches"]==3 and result["batches"]==1
    for i, j, value in [(0,0,False),(0,1,0),(0,1,encode(2,0,17)),(0,3,encode(3,1,0)),
                        (1,0,encode(4,1,0)),(1,0,encode(3,0,0)),(1,0,encode(3,0,1)),
                        (1,0,encode(2,1,17)),(1,0,encode(3,1,17))]:
        corrupt=copy.deepcopy(row)
        for pos in range(j,len(corrupt["dispatch_order"][i]),2):
            corrupt["dispatch_order"][i][pos] = value
        try:
            reconstruct([corrupt,peer],2)
        except ValueError:
            continue
        raise AssertionError((i,j,value))
    # A request cannot advance to its next row within one transfer.
    split = dict(order_lanes=1,order_lane=0,layers=[0,0], routes=[[0],[1]], order_slots=2,
                 dispatch_order=[[531],[1303]])
    try:
        reconstruct([split],2)
    except ValueError as exc:
        assert "ready" in str(exc)
    else:
        raise AssertionError("a row advanced inside a group")
    print("Rejected broken spans, dependencies, hit claims, slot conflicts and missing dispatches")


def check_cli():
    raw = b'{"experts":2,"prompt":[[[1,0]]],"decode":[[[0,1]]]}\n'
    def run(*args, data=None):
        p = subprocess.run([ROOT/"convoy", "frontier", *args, "--json"],
                           input=data, capture_output=True, timeout=300)
        assert p.returncode == 0, p.stderr
        return json.loads(p.stdout)
    a = run("--selections","-","--slots","1","--target","2",data=raw)
    assert a["aligned"] == 3 and a["necessary_lead"] is None and a["sufficient_slots"] == 2
    assert run("--selections","-","--save-percent","0",data=raw)["necessary_lead"] == 0
    c = run("--example","capacity")
    assert c == run("--audit-log", ROOT/"results/capacity/first.jsonl","--experts","224")
    assert c["necessary_lead"] is None and c["sufficient_slots"] == 19
    assert c["bounds"][-1]["minimum_loads"]==425
    for args in [("--order","-","--experts","224"),("--selections","-","--lead","-2"),
                 ("--selections","-","--chunk","0"),("--lanes","0"),("--target","-1")]:
        p = subprocess.run([ROOT/"convoy","frontier",*args],capture_output=True,
                           input=raw,timeout=300)
        assert p.returncode == 2 and b"Traceback" not in p.stderr
    print("Checked stdin, capacity audit, impossible target, boundaries and rejected options")


def live(binary):
    from doctor import Task, QUESTIONS
    from measure import guard
    guard(ROOT, 2, 16 if sys.platform=="darwin" else 0)
    data = b"".join(json.dumps(dict(Task(q,bool(i%2)).body(8,False),stream=bool(i%3))).encode()+b"\n"
                    for i,q in enumerate(QUESTIONS[:8]))
    for n,flags in [(1, []), (4, ["--ready-groups"]), (8, ["--mode","interleaved"])]:
        run = subprocess.run([binary, "engine", "--model", ROOT/"examples/cues.gguf","--slots","4",
                              "--lanes",str(n),"--batch","32","--ctx","256","--audit-order", *flags],
                             input=data, capture_output=True, check=True, timeout=400)
        m = json.loads(run.stderr.splitlines()[-1])
        cmd = [ROOT/"convoy","frontier","--order","-","--experts","8"]
        doc = json.loads(subprocess.run([*cmd,"--json"],input=run.stdout,capture_output=True,
                                        check=True,timeout=400).stdout)
        a = doc["observed"]
        for key, metric in (("loads","fetches"), ("ranks","rank_outputs"),
                            ("decode_shared_reads","decode_shared_reads"), ("batches","read_batches")):
            assert a[key] == m[metric]
        assert a["lanes"]==n and (n>1 or a["max_lead"]==0)
        report = subprocess.run(cmd,input=run.stdout,capture_output=True,check=True,timeout=400).stdout
        assert b"Observed" in report and b"token_ids" not in report
        records = [json.loads(v) for v in run.stdout.splitlines()]
        q = next(r["body"] for r in records if r["body"].get("done"))
        q["order_lane"] = n
        bad = subprocess.run(cmd,input=b"".join(json.dumps(v).encode()+b"\n" for v in records),
                             capture_output=True,timeout=400)
        assert bad.returncode==2 and b"invalid engine lane identity" in bad.stderr
    print("Live audit pipeline and corrupt assignment rejection passed")


if __name__=="__main__":
    import argparse
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--live", type=Path, metavar="CONVOY")
    args = p.parse_args()
    if not __debug__:
        p.error("keep assertions enabled")
    replacement()
    check_order()
    check_cli()
    if args.live:
        live(args.live)
