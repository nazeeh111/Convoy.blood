"""Real HTTP/1.1 responses, close/reuse, deadlines and overload."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from wire import server, convoy_cmd

MODEL=ROOT/"examples/cues.gguf"
TASKS=json.loads((ROOT/"examples/cues.json").read_text())


def endpoint(c, body, path="/api/generate"):
    r=c.start(path,body)
    assert r.status==200,(r.status,r.read())
    assert r.getheader("content-type").split(";")[0]=="application/x-ndjson"
    chunks=[]
    for line in r:
        assert line.endswith(b"\n")
        msg=json.loads(line)
        assert not chunks or not chunks[-1]["done"]
        assert "error" not in msg,msg
        chunks.append(msg)
    assert chunks and chunks[-1]["done"]
    return chunks


def request(cue,stream=True):
    return {"model":"convoy","prompt":cue+":","raw":True,"stream":stream,
            "options":{"num_predict":12,"temperature":0}}


def contract():
    with server(convoy_cmd(),9) as (clients,ctrl,p):
        c=clients[0]
        assert c.start("/").read()==b"Ollama is running"
        assert ctrl.json("/api/tags")["models"][0]["size"]==MODEL.stat().st_size
        assert ctrl.json("/api/show",{"model":"convoy"})["details"]["family"]=="qwen3moe"
        loaded, = ctrl.json("/api/ps")["models"]
        assert loaded["model"] == loaded["name"] == "convoy"
        assert loaded["size"] == MODEL.stat().st_size and loaded["size_vram"] == 0
        assert loaded["details"]["family"] == "qwen3moe" and loaded["context_length"] == 128
        assert not {"digest", "expires_at"} & loaded.keys()
        chunks=endpoint(c,{"model":"convoy","prompt":"France:","raw":True})
        assert [q["response"] for q in chunks]==[*"Paris",""]
        assert chunks[-1]["done_reason"]=="stop"
        assert all(not {"shared_reads","token_ids","routes","layers"} & part.keys() for part in chunks)
        assert chunks[-1]["prompt_eval_count"]==7 and chunks[-1]["eval_count"]==5
        chat=endpoint(c,{"model":"convoy","messages":[{"role":"user","content":"ocean:"}],"tools":[]},"/api/chat")
        assert "".join(m["message"]["content"] for m in chat)=="blue"
        assert all(m["message"]["role"]=="assistant" for m in chat)
        assert c.json("/api/generate",{"model":"convoy","stream":False})["done_reason"]=="load"
        for i,(item,expected) in enumerate([(b"{oops",400),(b'{"model":"convoy","model":"convoy"}',400),
                        (dict(model="different"),404),(dict(model="convoy",options={"num_ctx":512}),400),
                        (dict(model="convoy",options={"temperature":1}),400),
                        (dict(model="convoy",raw=True,prompt="z"*2048),400),
                        (dict(model="convoy",format="json"),400)]):
            reply=clients[i+1].json("/api/generate",item,expected)
            assert "error" in reply and "done" not in reply
        assert c.json("/api/generate",request("NaCl",False))["response"]=="salt"
        assert "error" in clients[-1].json("/api/show",b"not JSON",400)
        assert "error" in ctrl.json("/api/show",{"model":"unknown"},404)
    return "HTTP contract, errors, request recovery"


def go_defaults():
    with server(convoy_cmd(lanes=1),5) as (channels,control,_):
        show=dict(model="convoy",name="",system="",template="",verbose=False,options=None)
        assert control.json("/api/show",show)["details"]["family"]=="qwen3moe"
        show.update(model="",name="convoy:latest")
        assert control.json("/api/show",show)["capabilities"]==["completion"]
        raw=dict(model="convoy",prompt="France:",system="",suffix="",template="",raw=True,options=None)
        parts=endpoint(channels[0],raw)
        assert "".join(part["response"] for part in parts)=="Paris"
        assert channels[0].json("/api/chat",dict(model="convoy",messages=None,options=None,stream=False))["done_reason"]=="load"
        invalid=[("/api/generate",dict(raw,suffix="infill")),("/api/generate",dict(raw,template="override")),
                 ("/api/show",dict(show,model="another")),("/api/show",dict(show,options={"bad":0}))]
        for client,(path,body) in zip(channels[1:],invalid,strict=True):
            assert "error" in client.json(path,body,400)
    return "Go serialization defaults, legacy show alias, nil load and rejected overrides"


def isolation():
    with server(convoy_cmd("convoy",16),16) as (clients,ctrl,p):
        def worker(i):
            results=[]
            for k in (i,i+16,15-i,31-i):
                code,expected=TASKS[k]
                if k%2:
                    chunks=endpoint(clients[i],request(code))
                    text="".join(m["response"] for m in chunks)
                else:
                    text=clients[i].json("/api/generate",request(code,False))["response"]
                assert text==expected,(i,k,text)
                results.append(text)
            return results
        with ThreadPoolExecutor(max_workers=16) as ex:
            assert len(list(ex.map(worker,range(16))))==16
        stats=ctrl.json("/metrics")
        assert stats["completed"]==64 and stats["failures"]==0
        assert stats["max_turn_gap"]<=16
        assert stats["decode_shared_reads"]>0
    return "64 exact answers across 16 reused HTTP connections"


def cancellation():
    args=convoy_cmd("convoy",1)
    args[args.index("--ctx")+1]="4096"
    args.extend(["--batch","1","--timeout-ms","300000"])
    with server(args,3) as (channels,control,p):
        # Long prefill provides a deterministic window before the first token.
        body=dict(model="convoy",raw=True,prompt="X"*3072,options={"num_predict":24})
        c=channels[0]
        c.request("POST","/api/generate",json.dumps(body),{"Content-Type":"application/json"})
        deadline=time.monotonic()+90
        while time.monotonic()<deadline:
            metrics=control.json("/metrics")
            if metrics["dispatches"]>0: break
            time.sleep(.01)
        else: raise TimeoutError("prefill never started")
        assert metrics["completed"]==0
        assert "busy" in channels[1].json("/api/generate",request("tea",False),503)["error"]
        c.sock.shutdown(socket.SHUT_RDWR)
        c.close()
        deadline=time.monotonic()+90
        while time.monotonic()<deadline:
            metrics=control.json("/metrics")
            if metrics["cancelled"]==1: break
            time.sleep(.01)
        else: raise TimeoutError("disconnected lane never retired")
        assert metrics["completed"]==metrics["failures"]==0 and metrics["rejected"]==1
        out=channels[2].json("/api/generate",request("CPU",False))
        assert out["response"]=="chip"
    return "503 while busy, early disconnect, cancellation, slot reuse"


def deadline():
    args=convoy_cmd("convoy",1)
    args.extend(["--timeout-ms","1","--batch","1"])
    with server(args,2) as (cs,control,p):
        r=cs[0].start("/api/generate",dict(model="convoy",prompt="X"*120,raw=True,stream=False))
        assert r.status==504,(r.status,r.read())
        assert "deadline" in json.loads(r.read())["error"]
        assert control.json("/metrics")["failures"]==1
    return "deadline expiration"


def boundary():
    with server(convoy_cmd(),6) as (cs,control,p):
        for i,(stream,cap) in enumerate((st,cap) for st in (False,True) for cap in (6,7,8)):
            data=request("France",stream)
            data["options"]["num_ctx"]=cap
            if cap==6:
                assert "error" in cs[i].json("/api/generate",data,400)
                continue
            rows=endpoint(cs[i],data) if stream else [cs[i].json("/api/generate",data)]
            assert "".join(x["response"] for x in rows)==("" if cap==7 else "P")
            final=rows[-1]
            assert final["done_reason"]=="length"
            assert final["prompt_eval_count"]+final["eval_count"]==cap
    return "prompt crossing, filling and one below context in both response modes"


def cache_budget():
    cmd=["build/convoy","engine","--model",MODEL,"--lanes","1","--ctx","128",
         "--slots","64","--cache-mib","1"]
    p=subprocess.run(cmd,input=json.dumps(request("France",False))+"\n",text=True,
                     capture_output=True,check=True,timeout=120)
    stats=json.loads(p.stderr.strip().splitlines()[-1])
    assert json.loads(p.stdout)["body"]["response"]=="Paris"
    assert stats["cache_bytes"]==21*49152
    return "one MiB cache admits only 21 complete 48 KiB groups"


def engine_lines():
    cmd=["build/convoy","engine","--model",MODEL,"--lanes","1","--ctx","128"]
    line=json.dumps(request("France",False)).ljust(1048576)
    valid=subprocess.run(cmd,input=line+"\n\n"+line,text=True,capture_output=True,timeout=120)
    assert valid.returncode==0,valid.stderr[-512:]
    assert [r["body"]["response"] for r in map(json.loads,valid.stdout.splitlines())]==["Paris","Paris"]
    # No partial output, even if an earlier record would have been valid.
    for ending in ("", "\n"):
        bad=json.dumps(request("CPU",False))+"\n"+line+" "+ending
        proc=subprocess.run(cmd,input=bad,text=True,capture_output=True,timeout=120)
        assert proc.returncode==2 and not proc.stdout and "invalid engine input" in proc.stderr
    with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as p:
        for _ in range(32):
            p.stdin.write(line.encode()+b"\n")
        out,err=p.communicate(input=b"x\n",timeout=120)
        assert p.returncode==2 and not out and b"invalid engine input" in err
    return "bounded engine input accepts one MiB including at EOF, rejects one extra byte and total over 32 MiB"


def broken_pipe():
    r,w=os.pipe()
    os.close(r)
    try:
        p=subprocess.run(["build/convoy","engine","--model",MODEL,"--lanes","1","--ctx","128"],
                         input=json.dumps(request("CPU",False))+"\n",text=True,stdout=w,stderr=subprocess.PIPE,timeout=120)
        info=json.loads(p.stderr.strip().splitlines()[-1])
        assert p.returncode==1 and info["completed"]==0 and info["failures"]==1,info
    finally:
        os.close(w)
    return "closed stdout fails engine and records no completion"


def pinned_checkpoint():
    # Replace only our scratch copy. A fresh open by name cannot read a GGUF
    # after the swap. Existing dense mappings and every later miss must agree.
    import shutil
    with tempfile.TemporaryDirectory() as root:
        active=Path(root)/"active.gguf"
        replacement=Path(root)/"replacement"
        shutil.copyfile(MODEL,active)
        with server(convoy_cmd(lanes=1, model=active),1) as (clients,ctrl,_):
            replacement.write_bytes(b"replacement owned by another writer")
            os.replace(replacement,active)
            for cue,expected in TASKS[:3]:
                assert clients[0].json("/api/generate",request(cue,False))["response"]==expected
            assert ctrl.json("/metrics")["fetches"]>2
        assert active.read_bytes()==b"replacement owned by another writer"
    return "model replacement after readiness preserves the open checkpoint and replacement file"


def invalid_model():
    data=MODEL.read_bytes()
    with tempfile.NamedTemporaryFile(suffix=".gguf") as f:
        f.write(data[:len(data)//2])
        f.flush()
        p=subprocess.run(["build/convoy","engine","--model",f.name],input=b"",capture_output=True,timeout=90)
        assert p.returncode==2 and "truncated" in p.stderr.decode(),p.stderr[-1024:]
    return "truncated expert tensor rejected at startup"


if __name__=="__main__":
    for check in [contract,go_defaults,boundary,isolation,cancellation,deadline,cache_budget,pinned_checkpoint,invalid_model,engine_lines,broken_pipe]:
        print(check(),flush=True)
