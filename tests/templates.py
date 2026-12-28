"""Check GGUF template selection, rendered prompts and every rank on Cues.

The only changed bytes in each small derivative are template metadata. Two
artificial marker strings select other built-in renderers without implying
that the byte-level fixture has been trained for those formats.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from fixtures import F32,digest
from parity import invoke
from prompt_reference import independent,required,shape
from wire import server,convoy_cmd

TAG=b"tokenizer.chat_template"
TEMPLATES={
    "chatml":None,
    "mistral-v1":b"{{ ' [INST] ' + system_message }}",
    "llama3":b"<|start_header_id|>{{ role }}<|end_header_id|>",
}
LIMIT=6
SETTINGS=["--chat-template","model","--ctx","512","--batch","16","--slots","4",
          "--read-span","4","--cache-layout","planes","--sweep-turns","32","--timeout-ms","300000"]
HISTORY=[
    [("user","France:")],
    [("system","brief"),("user","tea:")],
    [("user","a\nb"),("assistant","ok"),("user","  π  ")],
    [("system","日本語"),("user","city?"),("assistant","東京"),("user","river:")],
    [("user","")],
]
GENERATE=[
    {"prompt":"ocean:"},
    {"system":"brief","prompt":"NaCl:"},
    {"prompt":"a\nb\n\nπ"},
    {"prompt":"France:","raw":True},
    {"prompt":"  東京  ","raw":True},
]


def change(raw,marker):
    assert raw.count(TAG)==1
    if marker is None:return raw
    if marker==b"missing":return raw.replace(TAG,b"x"+TAG[1:])
    at=raw.index(TAG)+len(TAG)
    kind,n=struct.unpack_from("<IQ",raw,at)
    assert kind==8 and len(marker)<=n<=512
    start=at+12
    return raw[:start]+marker.ljust(n,b" ")+raw[start+n:]


def render(name,messages):
    if name=="chatml":
        return "".join(f"<|im_start|>{role}\n{text}<|im_end|>\n" for role,text in messages)+"<|im_start|>assistant\n"
    if name=="llama3":
        body="".join(f"<|start_header_id|>{role}<|end_header_id|>\n\n{text.strip()}<|eot_id|>"
                     for role,text in messages)
        return body+"<|start_header_id|>assistant<|end_header_id|>\n\n"
    assert name=="mistral-v1"
    out=""
    for role,text in messages:
        if role=="system":out+=" [INST] "+text+"\n\n"
        elif role=="assistant":out+=" "+text+"</s>"
        else:
            if not out or out.endswith("</s>"):out+=" [INST] "
            out+=text+" [/INST]"
    return out


def questions(name):
    common=dict(model="convoy",stream=False,options=dict(temperature=0,num_predict=LIMIT))
    for turns in HISTORY:
        body=dict(common,messages=[dict(role=r,content=s) for r,s in turns])
        yield "chat",body,render(name,turns)
    for req in GENERATE:
        turns=[("system",req["system"])] if "system" in req else []
        turns.append(("user",req["prompt"]))
        text=req["prompt"] if req.get("raw") else render(name,turns)
        yield "generate",dict(common,**req),text


def inspect(path,model,ok):
    cmd=["build/convoy","inspect","--model",path]
    if model:cmd+=["--chat-template","model"]
    proc=subprocess.run(cmd,capture_output=True,text=True,timeout=90)
    assert proc.returncode==(0 if ok else 3),proc.stderr[-400:]
    plan=json.loads(proc.stdout)
    assert plan["within_limits"]==ok and plan["chat_template"]==("model" if model else "chatml")
    return plan


def content(kind,part):
    if kind=="chat":
        assert part["message"]["role"]=="assistant"
        return part["message"]["content"]
    return part["response"]


def exercise(name,model):
    plan=inspect(model,True,True)
    assert plan["model_template_supported"] and plan["model_template_present"]
    cases=list(questions(name))
    ref=independent(model,[s for _,_,s in cases],16,LIMIT,512)
    for expected,(_,_,text) in zip(ref,cases,strict=True):
        shape(text,expected,16,LIMIT)
    observed=[]
    for kind in ("chat","generate"):
        bodies=[json.dumps(body) for path,body,_ in cases if path==kind]
        args=["build/convoy","engine","--model",model,"--lanes","4","--audit",*SETTINGS]
        if kind=="chat":args.append("--chat")
        replies,metrics=invoke(args,bodies)
        assert metrics["completed"]==len(bodies) and metrics["max_turn_gap"]<=36
        for reply in replies:
            assert reply["status"]==200
            expected=ref[len(observed)]
            item=reply["body"]
            assert required(expected)=={k:item[k] for k in expected},(name,kind,len(observed))
            assert item["eval_count"]==len(item["token_ids"])
            assert item["done"] and "error" not in item
            observed.append((content(kind,item),item["done_reason"]))

    args=convoy_cmd(lanes=4,model=model)+SETTINGS
    with server(args,4,startup=360) as (clients,ctrl,_):
        def request(i):
            kind,body,_=cases[i]
            c=clients[i%4]
            parts=[]
            for streamed in (True,False):
                req=dict(body,stream=streamed)
                r=c.start("/api/"+kind,req)
                assert r.status==200,(r.status,r.read())
                if streamed:
                    parts=[json.loads(line) for line in r]
                else:
                    parts=[json.loads(r.read())]
                assert all("error" not in q and not {"routes","token_ids","shared_reads"}&q.keys() for q in parts)
                assert parts[-1]["done"] and sum(q["done"] for q in parts)==1
                assert ("".join(content(kind,q) for q in parts),parts[-1]["done_reason"])==observed[i]
                assert parts[-1]["prompt_eval_count"]==ref[i]["prompt_eval_count"]
                assert parts[-1]["eval_count"]==len(ref[i]["token_ids"])
        with ThreadPoolExecutor(max_workers=4) as pool:
            for start in range(0,len(cases),4):
                list(pool.map(request,range(start,min(start+4,len(cases)))))
        assert ctrl.json("/api/chat",{"model":"convoy","messages":[],"stream":False})["done_reason"]=="load"
        bad=dict(model="convoy",messages=[dict(role="user",content="A\0B")])
        # httplib can close an HTTP/1.1 channel on a 400. Keep the
        # independent metrics channel available for the final observation.
        assert "error" in clients[0].json("/api/chat",bad,400)
        metrics=ctrl.json("/metrics")
        assert metrics["completed"]==len(cases)*2 and metrics["rejected"]==1
        assert metrics["active_requests"]==metrics["cancelled"]==metrics["failures"]==0

    rows=[]
    for expected,(kind,_,text) in zip(ref,cases,strict=True):
        row={k:expected[k] for k in ("prompt_eval_count","layers","routes","token_ids")}
        row.update(endpoint=kind,prompt_sha256=sha256(text.encode()).hexdigest())
        rows.append(row)
    print(name,len(rows),"independent prompts and",len(rows)*2,"HTTP answers",flush=True)
    return dict(name=name,model=digest(model),cases=rows)


def generate():
    fixture=ROOT/F32.label
    assert fixture.stat().st_size==F32.size and digest(fixture)==F32.sha
    raw=fixture.read_bytes()
    records=[]
    with tempfile.TemporaryDirectory(prefix="convoy-format-") as tmp:
        for name,marker in TEMPLATES.items():
            model=Path(tmp)/(name+".gguf")
            model.write_bytes(change(raw,marker))
            records.append(exercise(name,model))
        for marker in (b"missing",b"unknown"):
            model=Path(tmp)/(marker.decode()+".gguf")
            model.write_bytes(change(raw,marker))
            fallback=inspect(model,False,True)
            assert fallback["model_template_present"]==(marker!=b"missing")
            assert not fallback["model_template_supported"]
            plan=inspect(model,True,False)
            for mode in ("engine","serve"):
                p=subprocess.run(["build/convoy",mode,"--model",model,"--chat-template","model"],
                                 text=True,capture_output=True,input="",timeout=90)
                assert p.returncode==2 and not p.stdout and plan["problem"] in p.stderr
    assert not Path(tmp).exists() and digest(fixture)==F32.sha
    return dict(engine=digest("build/convoy"),oracle=digest("build/llama-batch"),
                transport="inherited",http_replies=60,templates=records)


def check(doc):
    assert doc["transport"]=="inherited" and doc["http_replies"]==60
    assert len({row["model"] for row in doc["templates"]})==3
    assert doc["templates"][0]["model"]==F32.sha
    total=ranks=tokens=0
    previous={}
    for name,record in zip(TEMPLATES,doc["templates"],strict=True):
        assert record["name"]==name
        for rec,(kind,body,text) in zip(record["cases"],questions(name),strict=True):
            assert kind==rec["endpoint"] and rec["prompt_sha256"]==sha256(text.encode()).hexdigest()
            if body.get("raw"):
                assert previous.setdefault(text,rec)==rec
            ids=rec["token_ids"]
            m=rec["prompt_eval_count"]
            assert 0<m<=512-LIMIT and len(ids)<=LIMIT and all(0<=v<260 for v in ids)
            shape(text,rec,16,LIMIT)
            ranks+=sum(len(row) for row in rec["routes"])
            tokens+=len(ids)
            total+=1
    assert total==30 and len(previous)==2
    print(total,"rendered or raw prompts,",ranks,"routed ranks,",tokens,"generated IDs checked",flush=True)


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    g=ap.add_mutually_exclusive_group()
    g.add_argument("--check",type=Path)
    g.add_argument("--out",type=Path)
    a=ap.parse_args()
    if a.out and a.out.exists():ap.error("use a fresh output")
    doc=json.loads(a.check.read_text()) if a.check else generate()
    check(doc)
    if a.out:
        with a.out.open("x") as f:
            json.dump(doc,f,separators=(",",":"))
            f.write("\n")
