"""Disconnect live decoders after streaming, reuse the free lanes and connections."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import socket
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from fixtures import digest
from language_audit import identity,request,runtime
from measure import guard
from shakespeare import corpus,decode,sha
from wire import convoy_cmd,server

FIELDS=("admitted","completed","cancelled","rejected","failures","active_requests","peak_active_requests",
        "parked_requests","pending_ranks","owner_turns","max_turn_gap","turn_gap_limit","max_decoders_on_miss",
        "max_lanes_on_miss","decode_shared_reads","decode_rank_outputs","accepted_tokens","fetches","widest_read",
        "sweep_turns","neon_vectors","cache_bytes")
CUT=8
CANCEL=tuple(range(0,16,2))
SURVIVE=tuple(range(1,16,2))
REPLACE=tuple(range(16,24))
ROUNDS=(SURVIVE+REPLACE,tuple(range(24,40)),tuple(range(40,56)))


ADAPTIVE=("adaptive_reads","deadline_order","tight_turns","layer_turns","adaptive_peak_span","adaptive_wait_calls")


READY=("ready_groups","adaptive_ready_groups","adaptive_ready_keys")


def invariant(m,grouped,adaptive=False):
    assert all(type(m[k]) is int and m[k]>=0 for k in FIELDS)
    assert set(m)==set(FIELDS+(ADAPTIVE if adaptive else ())+(READY if adaptive and m.get("ready_groups") else ()))
    assert m["admitted"]==m["completed"]+m["active_requests"]+m["cancelled"]+m["failures"]
    assert m["parked_requests"]<=m["active_requests"]<=m["peak_active_requests"]<=16
    assert m["parked_requests"]<=m["pending_ranks"]<=128*m["parked_requests"]
    assert m["max_decoders_on_miss"]<=m["max_lanes_on_miss"]<=m["peak_active_requests"]
    assert m["max_turn_gap"]<=m["turn_gap_limit"]==16+m["sweep_turns"]
    assert m["sweep_turns"]==(32 if grouped else 0)
    assert m["widest_read"]<=(4 if grouped or adaptive else 1)
    assert m["cache_bytes"]==196608
    assert m["failures"]==m["rejected"]==0


def status(ctrl,grouped,condition,adaptive=False):
    until=time.monotonic()+300
    while True:
        response=ctrl.json("/metrics")
        m={k:response[k] for k in FIELDS+(ADAPTIVE if adaptive else ())}
        if response.get("ready_groups"):
            m.update({k:response[k] for k in READY})
        invariant(m,grouped,adaptive)
        if condition(m):return m
        if time.monotonic()>until:raise TimeoutError(m)
        time.sleep(.005)


def submit(channel,window,cancel=False):
    data=request(window,True)
    if cancel:data["options"]["num_predict"]=128
    channel.request("POST","/api/generate",json.dumps(data),{"Content-Type":"application/json"})


def receive(channel,index,cancel=False):
    stream=channel.getresponse()
    assert stream.status==200 and stream.getheader("Content-Type").split(";")[0]=="application/x-ndjson"
    text=""
    count=0
    final=None
    for line in stream:
        row=json.loads(line)
        assert final is None and not {"error","token_ids","layers","routes","shared_reads"}&row.keys()
        assert row["model"]=="convoy" and type(row["response"]) is str
        text+=row["response"]
        count+=1
        if row["done"]:final=row
        if cancel and len(text)>=CUT:
            assert not final and len(text)<32
            channel.sock.shutdown(socket.SHUT_RDWR)
            stream.close()
            channel.close()
            return dict(task=index,bytes=len(text.encode()),chunks=count,digest=sha(text.encode()))
    assert not cancel and final and final["done_reason"]=="length" and final["eval_count"]==32
    assert final["prompt_eval_count"]==96 and count>=2
    return dict(task=index,bytes=len(text.encode()),chunks=count,digest=sha(text.encode()),tokens=final["eval_count"])


def exercise(model,windows,grouped,neon,*,adaptive=False,uncached=False,ready=False):
    cmd=convoy_cmd(lanes=16,model=model)
    cmd[cmd.index("--ctx")+1]="256"
    cmd[cmd.index("--slots")+1]="4"
    cmd+=["--batch","64","--timeout-ms","600000"]
    if grouped:cmd+=["--read-span","4","--cache-layout","planes","--sweep-turns","32"]
    if adaptive:cmd+=["--adaptive-reads","--cache-layout","planes"]
    if ready:cmd.append("--ready-groups")
    if uncached:cmd.append("--uncached")
    if neon:cmd.append("--f32-neon")
    marks={}
    with server(cmd,24,startup=600) as (channels,ctrl,_):
        def observe(name,condition=lambda m:True):
            marks[name]=status(ctrl,grouped,condition,adaptive)
        observe("idle")
        for i,c in enumerate(channels[:16]):submit(c,windows[i],i in CANCEL)
        observe("admitted",lambda m:m["admitted"]==16)
        partial=[receive(channels[i],i,True) for i in CANCEL]
        observe("reclaimed",lambda m:m["cancelled"]==8 or m["active_requests"]==0)
        assert marks["reclaimed"]["cancelled"]==8
        for i in REPLACE:submit(channels[i],windows[i])
        observe("replaced",lambda m:m["admitted"]==24)
        keep=[channels[i] for i in ROUNDS[0]]
        answers=[]
        for block,order in enumerate(ROUNDS):
            if block:
                for c,j in zip(keep,order,strict=True):submit(c,windows[j])
            answers.extend(receive(c,j) for c,j in zip(keep,order,strict=True))
            observe("round"+str(block+1),lambda m:m["completed"]==16*(block+1))
    return dict(grouped=grouped,neon=neon,partial=partial,answers=answers,metrics=marks)


def check(doc,ref,*,adaptive_build=None):
    adaptive=adaptive_build is not None
    builds=adaptive_build if adaptive else ref["binaries"]
    settings=(False,) if adaptive else (False,True)
    assert doc["model"]==ref["model"] and doc["binaries"]==builds
    assert doc["transport"]=="inherited" and len(doc["runs"])==len(settings)
    truth=[decode(q["token_ids"]).encode() for q in ref["test"]["routes"]]
    for grouped,row in zip(settings,doc["runs"],strict=True):
        assert row["grouped"]==grouped and row["neon"]==(grouped and doc["neon"])
        assert len(row["partial"])==8 and [x["task"] for x in row["partial"]]==list(CANCEL)
        for x in row["partial"]:
            assert CUT<=x["bytes"]<32 and x["chunks"]>=1
            assert x["digest"]==sha(truth[x["task"]][:x["bytes"]])
        assert [x["task"] for x in row["answers"]]==[j for group in ROUNDS for j in group]
        for x in row["answers"]:
            assert x["tokens"]==32 and x["chunks"]>=2 and x["bytes"]==len(truth[x["task"]])
            assert x["digest"]==sha(truth[x["task"]])
        marks=row["metrics"]
        order=["idle","admitted","reclaimed","replaced","round1","round2","round3"]
        assert set(marks)==set(order)
        for k in order:invariant(marks[k],grouped,adaptive)
        for k in set(FIELDS)-{"active_requests","parked_requests","pending_ranks"}:
            series=[marks[key][k] for key in order]
            assert series==sorted(series)
        assert marks["idle"]["admitted"]==0 and marks["admitted"]["admitted"]==16
        assert marks["reclaimed"]["admitted"]==16 and marks["reclaimed"]["cancelled"]==8
        assert marks["replaced"]["admitted"]==24
        assert marks["reclaimed"]["active_requests"]==8 and marks["replaced"]["active_requests"]==16
        for j in range(1,4):
            m=marks["round"+str(j)]
            assert m["completed"]==16*j and m["cancelled"]==8 and m["active_requests"]==0
            assert m["accepted_tokens"]==512*j
            assert m["max_turn_gap"]>=1 and m["peak_active_requests"]==16
            assert bool(m["neon_vectors"])==row["neon"]
        assert m["decode_rank_outputs"]>=48*31*6+8*(CUT//2-1)*6
        assert m["max_decoders_on_miss"]>1 and m["decode_shared_reads"]>0
        print("adaptive" if adaptive else ("grouped" if grouped else "single"),"8 partial streams, 48 exact continuations,",
              m["decode_shared_reads"],"shared decoder loads, gap",m["max_turn_gap"],"of",m["turn_gap_limit"])


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("--model",type=Path)
    p.add_argument("--neon",action="store_true")
    p.add_argument("--corpus",type=Path)
    p.add_argument("--reserve-gib",type=int,default=40)
    p.add_argument("--min-free-percent",type=int,default=16 if sys.platform=="darwin" else 0)
    a=p.parse_args()
    ref=json.loads((a.folder/"reference.json").read_text())
    path=a.folder/"disconnects.json"
    if a.model:
        if a.reserve_gib<1 or not 0<=a.min_free_percent<=100 or (sys.platform!="darwin" and a.min_free_percent):
            p.error("invalid resource limits")
        if path.exists() or path.is_symlink():p.error("choose a fresh output or omit --model to verify")
        guard(a.folder,a.reserve_gib,a.min_free_percent)
        model,parts=identity(a.model,corpus(a.corpus))
        assert model["model"]==ref["model"] and runtime()==ref["binaries"]
        runs=[]
        for grouped in (False,True):
            guard(a.folder,a.reserve_gib,a.min_free_percent)
            runs.append(exercise(a.model,parts["test"],grouped,grouped and a.neon))
        assert digest(a.model)==ref["model"] and runtime()==ref["binaries"]
        data=dict(model=ref["model"],binaries=runtime(),transport="inherited",neon=a.neon,runs=runs)
        check(data,ref)
        with path.open("x") as f:
            json.dump(data,f,indent=2)
            f.write("\n")
    check(json.loads(path.read_text()),ref)
