"""Compile and exercise the exact Ollama Go client used by the CLI.

Build from the existing verified release source. Never start an Ollama
daemon or install anything in a user model store. Requires Go 1.26.11.
"""
import argparse
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
import scheduling
from build_ollama import SOURCE, verify
from measure import INPUTS, digest, MODEL_SHA
from wire import convoy_cmd,server

PINNED={"api/client.go":"18cd7263794ac2ad16f7cde8e9e5b405e15f8c962622dbe0fbdacb91f82dd03a",
        "api/types.go":"3282544166186e06a6b5d3ef26027b24883db64463b243e5b76dc7694a0fe014"}


def compile_client(source):
    verify(source)
    for name,expected in PINNED.items():
        if digest(source/name)!=expected:
            raise ValueError("modified upstream client source: "+name)
    binary=ROOT/"build/ollama-api-test"
    binary.parent.mkdir(exist_ok=True)
    env=dict(os.environ,GOWORK="off",GOENV="off",GOTOOLCHAIN="local",
             CGO_ENABLED="0",GOTELEMETRY="off")
    subprocess.run(["go","build","-mod=readonly","-p=1",
                    "-o",binary,ROOT/"tests/go/client.go"],cwd=source,env=env,check=True)
    return binary


def run(binary,host,n,channels=()):
    address=urlsplit(host)
    if (address.scheme!="http" or address.hostname not in ("127.0.0.1","::1","localhost")
        or address.username or address.password or address.query or address.fragment
        or address.path not in ("","/")):
        raise ValueError("use an HTTP loopback origin")
    fds=[c.sock.fileno() for c in channels]
    # The SDK needs only a private, empty home for this local test.
    with tempfile.TemporaryDirectory(prefix="convoy-sdk-") as folder:
        p=subprocess.run([binary,host,str(n),*map(str,fds)],input=json.dumps(INPUTS[:n]),
                         env={"HOME":folder,"PATH":os.environ["PATH"]},text=True,check=True,
                         stdout=subprocess.PIPE,timeout=360,pass_fds=fds)
    doc=json.loads(p.stdout)
    assert doc["answers"]==[a for q,a in INPUTS[:n]] and doc["streams"]==n
    return doc


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--source",type=Path,default=SOURCE)
    p.add_argument("--host",help="an already running loopback Cues server")
    p.add_argument("--lanes",type=int,default=16,choices=range(2,17))
    p.add_argument("--binary",default="build/convoy")
    p.add_argument("--read-span",type=int,default=1,choices=range(1,17))
    p.add_argument("--cache-layout",choices=("slots","planes"),default="slots")
    scheduling.options(p)
    args=p.parse_args()
    if not (args.source/"api/client.go").is_file():
        p.error("provide the pinned Ollama v0.40.22 source with --source, or run make ollama first")
    if not shutil.which("go"):
        p.error("Go 1.26.11 is required for this SDK test")
    binary=compile_client(args.source)
    if args.host:
        doc=run(binary,args.host,args.lanes)
    else:
        if digest(ROOT/"examples/cues.gguf")!=MODEL_SHA:
            p.error("expected the original Cues file")
        cmd=convoy_cmd(lanes=args.lanes,binary=args.binary)
        cmd[cmd.index("--slots")+1]=str(max(2,args.read_span))
        cmd.extend(["--cache-layout",args.cache_layout,"--read-span",str(args.read_span),
                    *scheduling.flags(args.sweep_turns)])
        with server(cmd,args.lanes+2) as (channels,ctrl,_):
            doc=run(binary,"http://127.0.0.1:11435",args.lanes,channels)
            metrics=ctrl.json("/metrics")
            scheduling.verify(metrics,args.lanes,args.sweep_turns)
            assert metrics["completed"]==args.lanes+2 and metrics["rejected"]==2
            assert metrics["failures"]==metrics["cancelled"]==0
            if args.read_span>1:assert metrics["merged_fetches"]>0
            doc["metrics"]=metrics
    if not args.host:
        doc["engine"]=digest(args.binary)
    doc["upstream"]=PINNED
    print(json.dumps(doc,indent=2))


if __name__=="__main__":
    main()
