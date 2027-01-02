"""Audit prompt and decoder replay together, including many uses of one key in one lane."""
from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import random
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"bench"),str(ROOT/"tests")]
import audit_log
from blood_trace import FIELDS, test_engine
from measure import guard
from policy_model import PromptTrace, Row, group_ready, simulate
from ragged import COSTS
import route_lab as lab

EVENT = struct.Struct("<HHIII")


def packet(group, layers, experts, profile):
    first = next(seq for seq in group if seq)
    magic = {"one-stripe": b"BPM2", "rotating": b"BPM3"}.get(profile, b"BPM1")
    steps = (max(map(len,group))+layers-1)//layers
    assert 1 <= steps <= 192
    data = bytearray(struct.pack("<4s10H", magic,len(group),layers,experts,first.top,steps,
                                 *COSTS[profile],300,1,0))
    for seq in group:
        data.extend(struct.pack("<HH",len(seq),seq.prefill if seq else 0))
        if seq:
            for layer,keys in zip(seq.levels,seq.routes,strict=True):
                data.extend(struct.pack("<HH",layer,len(keys)))
                data.extend(keys)
    return data


def audit(log, group, layers, profile):
    """Reconstruct destinations, contributing lanes, first and last completions independently."""
    total = sum(len(keys) for seq in group for keys in seq)
    top = next(seq.top for seq in group if seq)
    starts = [(i*5%layers)*(300000+5800*top) for i in range(len(group))]
    pos = [0]*len(group)
    ranks = [set() for _ in group]
    first, finish = [0]*len(group), [0]*len(group)
    now = done = 0
    counts = Counter()
    jobs, fresh = [], set()
    for kind, count, row, a, b in EVENT.iter_unpack(log):
        if kind == 0:
            assert not jobs and not fresh
            counts["waits"] += int(row>0)
            now += a+(b<<8)+(count<<16)
        elif kind == 1:
            assert not jobs and not fresh and b == min(4, 5*done//total)
            fresh = {(row,e) for e in range(a,a+count)}
            if profile == "warm" or b%2 == 0:
                now += 400*(count+1)
            elif profile == "payload":
                now += (8+300*count)*1000
            else:
                now += (300+8*count)*1000
        elif kind == 2:
            trace = group[count]
            assert row == pos[count] and a not in ranks[count] and trace.routes[row][a] == b
            ranks[count].add(a)
            jobs.append((count,row<trace.prefill,trace.levels[row],b,a))
        elif kind == 3:
            assert count and len(jobs)==count and jobs==sorted(jobs)
            assert all((level,key)==(row,a) for _,_,level,key,_ in jobs)
            assert bool(b)==((row,a) in fresh)
            if b:
                prompt = {i for i,p,*_ in jobs if p}
                decoders = {i for i,p,*_ in jobs if not p}
                assert not prompt & decoders
                counts["prompt_shared"] += len(prompt)>1
                counts["decoder_shared"] += len(decoders)>1
                counts["mixed"] += bool(prompt and decoders)
                counts["all_shared"] += len(prompt | decoders)>1
                counts["single_repeat"] += count>1 and len(prompt | decoders)==1
                fresh.remove((row,a))
            counts["largest"] = max(counts["largest"], count)
            done += count
            now += count*5000
            jobs.clear()
        else:
            assert kind == 4 and not jobs and not fresh and row == pos[count]+1
            assert ranks[count] == set(range(len(group[count].routes[row-1])))
            ranks[count].clear()
            pos[count] = row
            if row == group[count].prefill:
                first[count] = now-starts[count]
            if row == len(group[count]):
                finish[count] = now-starts[count]
    assert pos == list(map(len,group)) and done == total and not jobs and not fresh
    assert all((0<t<=u if seq else (t==u==0)) for t,u,seq in zip(first,finish,group,strict=True))
    return counts, first, finish, now


def check(group, layers, experts, slots, profile, arm, sweep=0, runtime=None, probe=None, summary=None):
    log, m, times = simulate(group,layers,profile,arm,slots,record=True,sweep=sweep,intervention=probe)
    counts, first, last, now = audit(log,group,layers,profile)
    waits = counts.pop("waits",0)
    if arm["adaptive"] and probe is None:
        assert m["adaptive_wait_calls"] == waits
    assert now == m["elapsed_ns"] and first == times["first_output"] and last == times["completion"]
    assert counts["decoder_shared"] == m["decode_shared_reads"]
    assert all(times[k] == counts[k] for k in ("mixed","prompt_shared","all_shared"))
    if probe is not None:
        for ledger,expected in ((probe.prefilled,first),(probe.finished,last)):
            assert [ledger[i]["clock_ns"]-ledger[i]["arrival_ns"] if trace else 0
                    for i,trace in enumerate(group)] == expected
    if runtime:
        exe,env = runtime
        cmd = [exe,"engine","--model","trace","--lanes",len(group),"--slots",slots,"--ctx",256,
               "--read-span",arm["width"],"--window-us",arm["window"],"--sweep-turns",sweep,
               "--batch",64,"--timeout-ms",3600000,"--cache-layout","planes","--sync"]
        for key,flag in (("adaptive","--adaptive-reads"),("ready","--ready-groups"),("deadline","--deadline-order"),
                         ("progress","--progress-order")):
            if arm.get(key):
                cmd.append(flag)
        if probe is not None:
            from decision_native import switch_flags
            cmd.extend(switch_flags(probe))
        p = subprocess.run(list(map(str,cmd)),cwd=exe.parent,env=env,input=packet(group,layers,experts,profile),
                           capture_output=True,timeout=240)
        err = p.stderr.decode().splitlines()
        assert p.returncode == 0 and err[-1].startswith("BRT1 "), (profile,arm,err[-3:])
        if log != p.stdout:
            for j in range(0,max(len(log),len(p.stdout)),EVENT.size):
                pair = [x[j:j+EVENT.size] for x in (log,p.stdout)]
                if pair[0]!=pair[1]:
                    raise AssertionError((len(group),profile,arm,j//EVENT.size,
                                          [EVENT.unpack(x) if x else None for x in pair]))
        actual = json.loads(err[-2])
        host = dict(zip(FIELDS,map(int,err[-1].split()[1:]),strict=True))
        assert host["elapsed_units"] == now and host["slowest_units"] == max(last)
        assert host["sum_completion_units"] == sum(last)
        for key,v in m.items():
            if probe is not None and (key.startswith("adaptive_") or key == "layer_turns"):
                continue
            assert actual[key] == v, (key,v,actual[key])
        assert actual["completed"] == len(group)
        assert actual["accepted_tokens"] == sum((len(t)-t.prefill)//layers for t in group if t)
    if summary is not None:
        import hashlib
        assert runtime is not None and not summary
        summary.update(events=hashlib.sha256(log).hexdigest(), records=len(log)//EVENT.size,
                       ranks=m["rank_outputs"], elapsed=now, first=first, finish=last,
                       loads=m["fetches"], batches=m["read_batches"], hits=m["hits"],
                       waits=waits, immediate=m.get("adaptive_ready_groups",0), peak=m["adaptive_peak_span"],
                       increases=m["adaptive_increases"], decreases=m["adaptive_decreases"],
                       read_ns=m["read_ns"], wait_ns=times["wait_ns"],
                       idle_ns=times["idle_ns"], gap=m["max_turn_gap"], shared=dict(counts))
    return len(log)//EVENT.size,m["rank_outputs"],counts


def repeated_anchor():
    # Reduced from the three-lane OLMoE start. The two occurrences are
    # distinct destinations, but neither is a second conversation.
    lane = Row(0, 15, 0, {20: (0, 4)})
    peer = Row(0, 14, 0, {20: (1, 2)})
    def proceed(cache=()):
        return group_ready([lane, peer], [0, 1], 0, 20, cache)
    assert proceed()
    lane.mask = {20: (0,)}
    assert not proceed()
    assert proceed({(14,20)})
    peer.layer = 15
    for key in (19, 20, 21):
        peer.mask = {key: 0}
        assert proceed()
    peer.mask = {22: (0, 4)}
    assert not proceed()


def pinned_case():
    # Twelve homogeneous batches warm up and widen the stall vote.
    # Loading [0,1] for an anchor of 1 leaves 0 pinned. The row still
    # needs key 2, so the next scalar load must evict 1, even with --sync.
    chunks = [[3+i%3]*3 for i in range(12)]+[[1,0,2],[0,2,2],[1]]
    trace = PromptTrace(chunks,[0]*14+[1],1,15)
    rule = dict(adaptive=True,width=2,window=50)
    log, metrics, _ = simulate([trace],2,"payload",rule,2,record=True)
    events = list(EVENT.iter_unpack(log))
    destinations = [(i,a,b) for kind,_,i,a,b in events if kind==2 and i==13]
    assert destinations == [(13,0,0),(13,1,2),(13,2,2)]
    assert metrics["fetches"] == 16 and metrics["hits"] == 2 and metrics["rank_outputs"] == 43
    return [trace],2,6,2,"payload",rule


def special():
    # Full 64-token batches and all 16 ranks. The same set is rotated
    # separately for each position, so a key may change original rank.
    keys = [[(token+rank)%16 for token in range(64) for rank in range(16)],list(range(16))]
    large = PromptTrace(keys,[0,1],16,2)
    yield [large], 2,16,4
    yield [large]*16, 2,16,4
    rows,shape,batch = audit_log.capacity(ROOT)
    yield lab.decode_waves(rows,dict(shape,lanes=2),batch,include_prefill=True)[0],28,224,8
    sets = json.loads((ROOT/"results/graphs/deadline-feedback.json").read_text())["references"]
    for source in ("language","cues"):
        yield lab.decode_waves(sets[source],dict(layers=3,top_k=2,experts=8,lanes=16),32,
                               include_prefill=True)[0],3,8,4


def archived():
    import hashlib
    folder = ROOT/"results/graphs"
    raw = (folder/"cases.routes.jsonl").read_bytes()
    doc = json.loads((folder/"cases.json").read_text())
    assert hashlib.sha256(raw).hexdigest() == doc["routes"]
    total = 0
    for case, reference in zip(doc["cases"],map(json.loads,raw.splitlines()),strict=True):
        s = case["shape"]
        top = s["top"]
        assert reference["model"] == case["sha256"]
        rows = [dict(row,prompt_eval_count=len(row["routes"][0])//top) for row in reference["rows"]]
        plan = dict(layers=s["layers"],top_k=top,experts=s["experts"],lanes=16)
        wave, = lab.decode_waves(rows,plan,64,include_prefill=True)
        work = sum(len(keys) for trace in wave for keys in trace)
        assert work == case["ranks"]
        total += work
        yield wave,s["layers"],s["experts"],4
    assert total == 40325


def examples():
    # Unlike decoder-only replay, immediate stops still have prompt work.
    expected = (("language",8,3200,672,"deadline-3-0"), ("cues",8,2726,198,"fixed-3-0"),
                ("capacity",2,714,224,"deadline-2-0"))
    for name,lanes,ranks,decode,policy in expected:
        result = lab.example(name,lanes,4,4,100,ready=True,explain=True,include_prefill=True)
        assert result["scope"] == "prefill+decode" and result["active"] == result["tasks"]
        assert result["ranks"] == ranks and result["decode_ranks"] == decode and result["fixed"] == policy
        assert result["prefill_ranks"] == ranks-decode
        for price,values in result["costs"].items():
            controls = [k for k in values if k not in ("adaptive","stall-only")]
            chosen = result["winners"][price]["slowest_prefill_ns"]
            assert chosen == min(controls,key=lambda k:values[k]["slowest_prefill_ns"])
            assert all(0 < r["slowest_prefill_ns"] <= r["slowest_ns"] for r in values.values())
        assert set(result["explanation"]) == {"elapsed_ns","slowest_ns","slowest_prefill_ns","paired_ns"}
        for k,point in result["explanation"].items():
            if point["status"] == "no_loss":
                continue
            assert "prefill" in point["impact"]
            if k == "slowest_prefill_ns":
                assert point["adaptive"]["target_ns"] == result["costs"][point["profile"]]["adaptive"][k]
                assert point["control"] == result["winners"][point["profile"]][k]
        if name == "language":
            x = result["explanation"]["slowest_prefill_ns"]
            assert x["task"] == 6 and x["decision"] == 3 and x["isolated_saving_ns"] == -292400
            assert x["impact"]["prefill"]["delayed"] == 8
            trial = result["costs"]["payload"]["adaptive"]
            assert [trial[k] for k in ("all_shared_loads","prefill_shared_loads","shared_loads","mixed_loads")] == [88,74,19,16]
        print(name, "including prefill",ranks,"ranks, verified fixed choice and explanations",flush=True)
    empty = dict(prompt_eval_count=2,token_ids=[],layers=[0,1],routes=[[1,1],[0]])
    p = dict(top_k=1,layers=2,experts=2,slots=2,effective_span=2,lanes=2)
    assert lab.analyze([empty],p,2,0)["status"] == "empty"
    full = lab.analyze([empty],p,2,0,include_prefill=True,explain=True)
    assert full["active"] == 1 and full["ranks"] == 3 and full["decoder_steps"] == 0
    assert all(v["all_shared_loads"] == 0 and v["slowest_prefill_ns"] == v["slowest_ns"]
               for arm in full["costs"].values() for v in arm.values())


def run(o,runtime=None):
    trials = events = ranks = 0
    total = Counter()
    def record(*args):
        nonlocal trials,events,ranks
        e,r,c = check(*args,runtime=runtime)
        events += e
        ranks += r
        trials += 1
        peak = max(total["largest"],c.pop("largest"))
        total.update(c)
        total["largest"] = peak
        return c
    repeated_anchor()
    record(*pinned_case())
    print("A pinned key survived a scalar miss between prompt callbacks.",flush=True)
    for j,(wave,depth,experts,slots) in enumerate(special()):
        for profile in ("startup","warm","rotating"):
            arm = dict(width=min(slots,4),window=100,adaptive=True,ready=True)
            c = record(wave,depth,experts,slots,profile,arm)
            if not j:
                assert not c["all_shared"] and c["single_repeat"] == 16
            if j==1:
                assert c["prompt_shared"] == c["all_shared"] and total["largest"]==1024
        print("case",j+1,trials,events,ranks,flush=True)
    for j,(wave,depth,experts,slots) in enumerate(archived()):
        rule = dict(width=4, window=100, adaptive=True, ready=True)
        record(wave,depth,experts,slots,list(lab.PROFILES)[j%5],rule)
    print("15 archived GGUFs checked in full",trials,events,ranks,flush=True)
    rng = random.Random(72112)
    for n in range(1,17):
        if runtime:
            guard(runtime[0].parent,o.reserve_gib,o.min_free_percent)
        depth = rng.randint(2,6)
        experts = rng.randint(3,16)
        top = rng.randint(1,min(5,experts))
        slots = rng.randint(1,8)
        wave = []
        for i in range(n):
            if n>2 and i==1:
                wave.append([])
                continue
            plan = []
            chunks = [5]*rng.randrange(0,3) + [rng.randint(1,5)]
            for count in chunks:
                plan.extend((j,count) for j in range(depth-1))
            plan.append((depth-1,1))
            prefix = len(plan)
            for _ in range(rng.randrange(0,4)):
                plan.extend((j,1) for j in range(depth))
            choices = [[k for _ in range(count) for k in rng.sample(range(experts),top)] for _,count in plan]
            wave.append(PromptTrace(choices,[j for j,_ in plan],top,prefix))
        for i,price in enumerate(lab.PROFILES):
            width = min(slots,experts,1+(n+2*i)%6)
            arm = dict(width=width, window=[0,100,50,17][(i+n)%4], adaptive=True)
            sweep = 6 if (n+2*i)%7==0 else 0
            for rule in (arm,dict(arm,ready=True),dict(arm,adaptive=False,deadline=not sweep and bool(i%2))):
                record(wave,depth,experts,slots,price,rule,sweep)
        if n%4 == 0:
            print(n,"lanes",trials,"runs",flush=True)
    assert all(total[k]>0 for k in ("single_repeat","all_shared","mixed","prompt_shared","decoder_shared"))
    print(f"{trials} runs, {ranks:,} rank destinations, {events:,} events. Largest job count {total['largest']}.")
    print(dict(total))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--binary",type=Path)
    p.add_argument("--cxx",default=os.environ.get("CXX","c++"))
    p.add_argument("--reserve-gib",type=int,default=2)
    p.add_argument("--min-free-percent",type=int,default=16 if sys.platform=="darwin" else 0)
    p.add_argument("--compiled",action="store_true",help="also compare every event with the Blood executable")
    o = p.parse_args()
    if not __debug__ or o.reserve_gib<1 or not 0<=o.min_free_percent<=100 or (sys.platform!="darwin" and o.min_free_percent):
        p.error("enable assertions and select valid reserves")
    examples()
    if o.compiled:
        with test_engine(o) as native:
            run(o,native)
    else:
        run(o)
