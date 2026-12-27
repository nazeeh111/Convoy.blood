"""Run an isolated CPU Ollama comparison over ordinary loopback TCP.

Never connects to, unloads, or installs into the user's daemon. The model
name and model store belong to this test. Supply the pinned Cues GGUF.
"""
from __future__ import annotations
import argparse
import contextlib
import hashlib
import http.client
import json
import os
from pathlib import Path
import random
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

from measure import (Counters, INPUTS, MODEL_SHA, CTXT, LIMIT, digest, exercise,
                     delta, result, request, verify)


class TCP(http.client.HTTPConnection):
    def __init__(self,port,options=None):
        super().__init__("127.0.0.1",port,timeout=300)
        self.options=options or {}

    def start(self,path,body=None):
        if body is not None and path=="/api/generate":
            body["options"].update(self.options)
        payload=None if body is None else json.dumps(body).encode()
        self.request("GET" if body is None else "POST",path,payload,{"Content-Type":"application/json"})
        return self.getresponse()

    def json(self,path,body=None):
        r=self.start(path,body)
        data=r.read()
        if r.status!=200:raise RuntimeError((path,r.status,data[:512]))
        return json.loads(data)


def unused_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1",0))
        return probe.getsockname()[1]


def terminate(p):
    if p.poll() is None:
        p.terminate()
        try:p.wait(timeout=20)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def ready(p, port, endpoint):
    until=time.monotonic()+180
    while time.monotonic()<until:
        if p.poll() is not None:raise RuntimeError(f"server exited at startup ({p.returncode})")
        c=TCP(port)
        try:
            r=c.start(endpoint)
            r.read()
            if r.status==200:return
        except OSError:pass
        finally:c.close()
        time.sleep(.05)
    raise TimeoutError("server startup")


@contextlib.contextmanager
def launch(kind,store,model,agents,threads,slots):
    port=unused_port()
    env={"PATH":os.environ["PATH"],"HOME":str(store/"home"),"TMPDIR":str(store)}
    if kind=="ollama":
        binary=shutil.which("ollama")
        if not binary:raise FileNotFoundError("install Ollama to run this comparison")
        args=[binary,"serve"]
        env.update(HOME=str(store/"home"),OLLAMA_MODELS=str(store/"models"),
                   OLLAMA_HOST=f"127.0.0.1:{port}",OLLAMA_NO_CLOUD="1",OLLAMA_NOPRUNE="1",
                   OLLAMA_NUM_PARALLEL=str(agents),OLLAMA_MAX_LOADED_MODELS="1",
                   OLLAMA_CONTEXT_LENGTH=str(CTXT),OLLAMA_KEEP_ALIVE="30m")
    elif kind=="llama-server":
        binary=shutil.which(os.getenv("LLAMA_SERVER","llama-server"))
        if not binary:raise FileNotFoundError("set LLAMA_SERVER to a stock llama-server")
        args=[binary,"-m",str(model),"--host","127.0.0.1","--port",str(port),"-np",str(agents),
              "-t",str(threads),"-tb",str(threads),"-c",str(CTXT*agents),"--kv-unified",
              "-b","128","-ub","128","--fit","off","--device","none","-ngl","0","--offline",
              "--no-kv-offload","--no-op-offload","--no-ui","--no-warmup","--cache-ram","0","--no-cache-prompt"]
    else:
        args=["build/convoy","serve","--mode",kind,"--model",str(model),"--ctx",str(CTXT),
              "--port",str(port),"--lanes",str(agents),"--slots",str(slots),"--sync","--window-us","0"]
    with tempfile.TemporaryFile(dir=store) as log:
        proc=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=log,stderr=log,env=env)
        try:
            ready(proc,port,"/health" if kind=="llama-server" else "/api/version")
            options={}
            version=""
            if kind=="ollama":
                control=TCP(port)
                version=control.json("/api/version")["version"]
                tags=control.json("/api/tags")["models"]
                if not tags:
                    modelfile=store/"Modelfile"
                    modelfile.write_text("FROM ./cues.gguf\n")
                    subprocess.run([binary,"create","convoy","-f","Modelfile"],cwd=store,env=env,
                                   check=True,timeout=240,stdout=log,stderr=log)
                elif any(t["name"]!="convoy:latest" for t in tags):
                    raise ValueError("unexpected isolated model store")
                blob=store/"models"/"blobs"/("sha256-"+MODEL_SHA)
                if digest(blob)!=MODEL_SHA:raise ValueError("weight digest mismatch")
                if not any(t["name"]=="convoy:latest" for t in control.json("/api/tags")["models"]):
                    raise ValueError("import not visible")
                control.close()
                options={"num_gpu":0,"num_thread":threads,"num_ctx":CTXT,"num_batch":128,
                         "top_k":1,"seed":1}
            channels=[TCP(port,options) for _ in range(agents)]
            try:
                # Same untimed calibration request for every implementation.
                from measure import stream
                out=stream(channels[0],"Mars",kind)
                if out["text"]!="red":raise RuntimeError(f"first reply failed: {out}")
                yield proc,channels,args,version
            finally:
                for c in channels:c.close()
        except BaseException:
            print(os.pread(log.fileno(),4096,max(0,os.fstat(log.fileno()).st_size-4096)).decode(
                errors="replace"),file=sys.stderr)
            raise
        finally:terminate(proc)


def processes(root):
    # Snapshot after warmup. Fail closed if PID discovery is not permitted.
    try:
        data=subprocess.check_output(["ps","-axo","pid=,ppid="],text=True,stderr=subprocess.DEVNULL)
        edges=[tuple(map(int,x.split())) for x in data.splitlines() if x.strip()]
    except (OSError,subprocess.SubprocessError,ValueError):
        return []
    seen={root}
    while True:
        new={pid for pid,ppid in edges if ppid in seen}
        if new<=seen:return sorted(seen)
        seen.update(new)


def measure(kind,store,model,n,t,ids,rep,counters,slots):
    with launch(kind,store,model,n,t,slots) as (p,clients,cmd,version):
        pids=processes(p.pid)
        if kind=="ollama" and len(pids)<2:pids=[]
        if kind!="ollama":pids=[p.pid]
        def total(f):
            vals=[f(pid) for pid in pids]
            return sum(vals) if vals and min(vals)>=0 else -1
        peak=[-1]
        stop=threading.Event()
        def sample():
            while not stop.is_set():
                peak[0]=max(peak[0],total(counters.lib.memory_bytes))
                stop.wait(.01)
        worker=threading.Thread(target=sample)
        worker.start()
        try:
            idle=counters.environment()
            first=total(counters.lib.storage_bytes)
            a=counters.read(p.pid)
            samples,elapsed=exercise(clients,ids,kind)
            b=counters.read(p.pid)
            final=total(counters.lib.storage_bytes)
        finally:
            stop.set()
            worker.join()
        stable=kind!="ollama" or (pids and pids==processes(p.pid))
        stats=dict(elapsed_ns=elapsed,accepted_tokens=sum(s["tokens"] for s in samples),completed=len(samples),
                   process_disk_read_bytes=delta(first,final) if stable else None,device_read_bytes=delta(a[0],b[0]),
                   device_read_ops=delta(a[1],b[1]),peak_rss_bytes=peak[0] if stable and peak[0]>=0 else None,
                   memory_method="10ms sampled process tree RSS",processes=len(pids),version=version)
        # Keep machine-specific install and weight paths out of portable records.
        cmd=[Path(cmd[0]).name,*["examples/cues.gguf" if a==str(model) else a for a in cmd[1:]]]
        return result("tcp",kind,n,str(t),rep,ids,stats,samples,idle,cmd)


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("output",type=Path)
    ap.add_argument("--agents",type=int,nargs="+",default=list(range(1,17)),choices=range(1,17))
    ap.add_argument("--modes",nargs="+",default=["ollama","llama-server","convoy","interleaved"],
                    choices=["ollama","llama-server","convoy","interleaved"])
    ap.add_argument("--repeats",type=int,default=1)
    a=ap.parse_args()
    model=Path("examples/cues.gguf").resolve()
    if digest(model)!=MODEL_SHA:raise ValueError("unexpected checkpoint")
    a.output.parent.mkdir(exist_ok=True,parents=True)
    counters=Counters()
    todo=[]
    for n in a.agents:
        for kind in a.modes:
            for t in ([1,2,4] if kind in ("ollama","llama-server") else [1]):
                todo.append(("tune",kind,n,t,0))
            for rep in range(a.repeats):todo.append(("test",kind,n,None,rep))
    existing=[] if not a.output.exists() else list(map(json.loads,a.output.read_text().splitlines()))
    if len(existing)>len(todo): raise ValueError("output contains a different trial plan")
    with tempfile.TemporaryDirectory(dir=".local") as work,a.output.open("a") as f:
        store=Path(work).resolve()
        (store/"home").mkdir()
        (store/"models").mkdir()
        os.link(model,store/"cues.gguf")
        runs=[]
        for ix,(phase,kind,n,t,rep) in enumerate(todo):
            if t is None:
                key=max((r for r in runs if r["phase"]=="tune" and r["mode"]==kind and r["agents"]==n),
                        key=lambda x:x["tasks_per_hour"])
                t=int(key["tuning"])
            ids=list(range(16,32)) if phase=="tune" else list(range(16))
            random.Random(883+rep*31+n).shuffle(ids)
            if ix<len(existing):
                row=existing[ix]
                assert (row["phase"],row["mode"],row["agents"],int(row["tuning"]),row["repeat"],
                        row["order"],row["sha256"])==(phase,kind,n,t,rep,ids,MODEL_SHA)
                verify(ids,row["samples"])
            else:
                row=measure(kind,store,model,n,t,ids,rep,counters,2)
                row.update(phase=phase,sha256=MODEL_SHA)
                f.write(json.dumps(row,separators=(",",":"),allow_nan=False)+"\n")
                f.flush()
                os.fsync(f.fileno())
                print(phase,kind,n,t,rep,round(row["tasks_per_hour"]),flush=True)
            runs.append(row)


if __name__=="__main__": main()
