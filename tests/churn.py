"""Exercise overload, paired disconnects and lane reuse over actual HTTP/1.1."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import socket
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from wire import convoy_cmd,server
from fixtures import F32,digest

CASES=json.loads((ROOT/"examples/cues.json").read_text())[:16]
POLICIES={"cyclic":[],"grouped":["--read-span","4","--cache-layout","planes","--sweep-turns","32"]}
FIELDS=("admitted","completed","cancelled","rejected","failures","active_requests",
        "peak_active_requests","parked_requests","pending_ranks","owner_turns",
        "max_turn_gap","turn_gap_limit","max_lanes_on_miss","max_decoders_on_miss",
        "additional_lanes_on_miss","decode_shared_reads","accepted_tokens","fetches",
        "widest_read","max_dispatches_per_turn","sweep_turns")


def status(ctrl,limit,condition):
    until=time.monotonic()+limit
    while True:
        data=ctrl.json("/metrics")
        values={k:data[k] for k in FIELDS}
        if data.get("adaptive_reads"):
            values.update({k:data[k] for k in ("adaptive_reads","deadline_order","tight_turns","layer_turns",
                                              "adaptive_peak_span","adaptive_wait_calls")})
        if data.get("ready_groups"):
            values.update({k:data[k] for k in ("ready_groups","adaptive_ready_groups","adaptive_ready_keys")})
        invariant(values)
        if condition(values):return values
        if time.monotonic()>until:raise TimeoutError(values)
        time.sleep(.01)


def invariant(m):
    assert all(type(m[k]) is int and m[k]>=0 for k in FIELDS)
    assert m["admitted"]==sum(m[k] for k in ("active_requests","completed","cancelled","failures"))
    assert m["parked_requests"]<=m["active_requests"]<=m["peak_active_requests"]<=16
    assert m["parked_requests"]<=m["pending_ranks"]<=2*m["parked_requests"]
    assert m["max_decoders_on_miss"]<=m["max_lanes_on_miss"]<=m["peak_active_requests"]
    assert m["max_turn_gap"]<=m["turn_gap_limit"]==16+m["sweep_turns"]
    assert (m["max_decoders_on_miss"]>1)==bool(m["decode_shared_reads"])
    assert (m["max_lanes_on_miss"]>1)==bool(m["additional_lanes_on_miss"])


def submit(c,body,chat=False):
    c.request("POST","/api/chat" if chat else "/api/generate",
              json.dumps(body),{"Content-Type":"application/json"})


def question(c,i):
    cue,_=CASES[i]
    body=dict(model="convoy",stream=True,options={"temperature":0,"num_predict":12})
    if i%2:
        body["messages"]=[dict(role="user",content=cue+":")]
    else:
        body.update(prompt=cue+":",raw=True)
    submit(c,body,bool(i%2))


def receive(c,i):
    response=c.getresponse()
    assert response.status==200
    assert response.getheader("Content-Type").split(";")[0]=="application/x-ndjson"
    chunks=[json.loads(line) for line in response]
    assert len(chunks)>1 and chunks[-1]["done"] and chunks[-1]["done_reason"]=="stop"
    assert not any(part["done"] for part in chunks[:-1])
    assert not any({"error","token_ids","layers","routes","shared_reads"}&part.keys() for part in chunks)
    if i%2:
        assert all(part["message"]["role"]=="assistant" for part in chunks)
        answer="".join(part["message"]["content"] for part in chunks)
    else:answer="".join(part["response"] for part in chunks)
    assert answer==CASES[i][1] and chunks[-1]["eval_count"]==len(answer.encode())
    return answer


def close(conns):
    for c in conns:
        c.sock.shutdown(socket.SHUT_RDWR)
        c.close()


def run(policy, flags=None, model="examples/cues.gguf"):
    args=convoy_cmd(lanes=16,model=model)
    args[args.index("--ctx")+1]="4096"
    args[args.index("--slots")+1]="4"
    args+=["--batch","1","--timeout-ms","300000",*(POLICIES[policy] if flags is None else flags)]
    marks={}
    with server(args,33,startup=360) as (clients,ctrl,_):
        initial=clients[:16]
        fresh=clients[16:32]
        assert ctrl.json("/api/chat",{"model":"convoy","messages":[],"stream":False})["done_reason"]=="load"
        marks["idle"]=status(ctrl,10,lambda m:True)
        for i,c in enumerate(initial):
            # Long, distinct, single-token-chunk prefills keep all lanes
            # occupied without any retry, model copy or timer injection.
            submit(c,dict(model="convoy",raw=True,stream=True,prompt=chr(65+i)*3072))
        wide = "--uncached" in args
        marks["full"]=status(ctrl,120,lambda m:m["active_requests"]==16 and m["max_lanes_on_miss"]>=2
                             and (not wide or m["widest_read"]>1 or m["owner_turns"]>=64))
        assert "busy" in clients[-1].json("/api/generate",dict(model="convoy",prompt="busy"),503)["error"]
        close(initial[::2])
        marks["half"]=status(ctrl,120,lambda m:m["cancelled"]==8)
        for i,c in enumerate(fresh[:8]):question(c,i)
        marks["mixed"]=status(ctrl,120,lambda m:m["admitted"]==24)
        close(initial[1::2])
        marks["reclaimed"]=status(ctrl,120,lambda m:m["cancelled"]==16)
        for i,c in enumerate(fresh[8:],8):question(c,i)
        answers=[[receive(c,i) for i,c in enumerate(fresh)]]
        # A rotated second round changes both the history and endpoint
        # on every one of the surviving HTTP connections.
        for i,c in enumerate(fresh):question(c,(i+7)%16)
        answers.append([receive(c,(i+7)%16) for i,c in enumerate(fresh)])
        marks["drained"]=status(ctrl,120,lambda m:m["completed"]==32)
    return dict(policy=policy,marks=marks,answers=answers)


def check(doc, *, adaptive=False):
    rules = ("adaptive",) if adaptive else POLICIES
    assert doc["transport"]=="inherited" and len(doc["runs"])==len(rules)
    assert doc["model"]==F32.sha and len(bytes.fromhex(doc["engine"]))==32
    expected=[a for q,a in CASES]
    for name,record in zip(rules,doc["runs"],strict=True):
        assert record["policy"]==name
        assert record["answers"]==[expected,expected[7:]+expected[:7]]
        marks=record["marks"]
        order=["idle","full","half","mixed","reclaimed","drained"]
        assert set(marks)==set(order)
        for phase in order:
            m=marks[phase]
            invariant(m)
            assert m["failures"]==0 and m["sweep_turns"]==(32 if name=="grouped" else 0)
            assert m["max_dispatches_per_turn"]<=(8 if name!="cyclic" else 1)
        for k in set(FIELDS)-{"active_requests","parked_requests","pending_ranks"}:
            observed=[marks[phase][k] for phase in order]
            assert observed==sorted(observed)
        assert marks["idle"]["admitted"]==0
        assert marks["full"]["active_requests"]==marks["full"]["admitted"]==16
        assert marks["full"]["max_lanes_on_miss"]>=2 and marks["full"]["rejected"]==0
        assert marks["half"]["active_requests"]==marks["half"]["cancelled"]==8
        assert marks["half"]["admitted"]==16 and marks["half"]["rejected"]==1
        assert marks["mixed"]["admitted"]==24 and marks["mixed"]["cancelled"]==8
        assert marks["mixed"]["active_requests"]>8
        assert marks["reclaimed"]["admitted"]==24 and marks["reclaimed"]["cancelled"]==16
        m=marks["drained"]
        assert m["admitted"]==48 and m["completed"]==32 and m["cancelled"]==16
        assert m["peak_active_requests"]==16 and m["active_requests"]==0 and m["rejected"]==1
        assert m["accepted_tokens"]==2*sum(len(a.encode()) for a in expected)
        assert m["max_decoders_on_miss"]>=2 and m["widest_read"]<=(4 if name!="cyclic" else 1)
        print(name,"16 active, 16 cancellations, 32 exact replies, peak decoder consumers",
              m["max_decoders_on_miss"],"maximum gap",m["max_turn_gap"],"of",m["turn_gap_limit"],flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    mode=p.add_mutually_exclusive_group()
    mode.add_argument("--check",type=Path)
    mode.add_argument("--out",type=Path)
    a=p.parse_args()
    if a.check:
        artifact=json.loads(a.check.read_text())
    else:
        if a.out and a.out.exists():p.error("use a fresh output")
        model=ROOT/F32.label
        if model.stat().st_size!=F32.size or digest(model)!=F32.sha:
            p.error("churn audit requires the recorded Cues model")
        artifact=dict(transport="inherited",model=F32.sha,
                      engine=digest(ROOT/"build/convoy"),runs=[run(policy) for policy in POLICIES])
    check(artifact)
    if a.out:
        with a.out.open("x") as f:
            json.dump(artifact,f,indent=2)
            f.write("\n")
