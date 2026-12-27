"""Run the pinned Ollama HTTP server with connected sockets and a local GGUF.

The benchmark process uses a dedicated model store. Both levels of HTTP are
real. No TCP port, user model registry, or running Ollama instance is used.
"""
from __future__ import annotations
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time

from wire import server
from measure import MODEL_SHA, CTXT, request, digest, stream


def config(path, agents, threads, model_hash):
    path=path.resolve()
    options=dict(num_gpu=0,num_thread=threads,num_ctx=CTXT,num_batch=128,temperature=0,repeat_penalty=1.0)
    host=path/model_hash[:16]
    host.mkdir(parents=True,exist_ok=True,mode=0o700)
    # Scrub unrelated service credentials, proxy variables and daemon defaults.
    env={"PATH":os.environ["PATH"],"TMPDIR":str(host),"HOME":str(host),
         "OLLAMA_MODELS":str(host/"models"),"OLLAMA_NO_CLOUD":"1","OLLAMA_NOPRUNE":"1",
         "OLLAMA_CONTEXT_LENGTH":str(CTXT),"OLLAMA_KEEP_ALIVE":"30m","OLLAMA_MAX_LOADED_MODELS":"1",
         "OLLAMA_NUM_PARALLEL":str(agents),"OLLAMA_HOST":"127.0.0.1:11434",
         "CONVOY_RUNNER":str(Path("build/ollama-runner-fd").resolve()),
         "OLLAMA_LOAD_TIMEOUT":"30m","GIN_MODE":"release"}
    return env,options


def import_model(ctrl,store,model,sha):
    # Inspect state before publishing a new manifest. Reuse an existing import
    # only if the exact model layer is still the pinned input.
    model=Path(model).resolve()
    blobs=store/"blobs"
    blobs.mkdir(exist_ok=True,parents=True)
    blob=blobs/("sha256-"+sha)
    tags=ctrl.json("/api/tags").get("models") or []
    if not tags:
        if not blob.exists():
            os.link(model,blob)
        if not blob.samefile(model):raise ValueError("mismatched isolated blob")
        reply=ctrl.start("/api/create",dict(model="convoy",files={"convoy.gguf":"sha256:"+sha},stream=False))
        response=reply.read()
        # v0.40.22 links the v2 manifest before pruning the empty legacy
        # directory. Check the committed effect even if that last step failed.
        if reply.status!=200:
            print("Import response",reply.status,response[:512],file=sys.stderr)
        tags=ctrl.json("/api/tags").get("models") or []
        if not tags: raise RuntimeError((reply.status,response[:512]))
    if [t["name"] for t in tags]!=["convoy:latest"]:raise ValueError(tags)
    if not blob.samefile(model):raise ValueError("mismatched isolated blob")
    references=[p for p in (store/"manifests-v2").rglob("latest") if p.is_file()]
    if len(references)!=1:raise ValueError("expected one v2 manifest")
    manifest=references[0]
    if manifest.resolve().parent!=blobs.resolve() and not manifest.resolve().is_relative_to(store.resolve()):
        raise ValueError("unexpected manifest location")
    info=json.loads(manifest.read_text())
    layers=[l for l in info["layers"] if l["mediaType"]=="application/vnd.ollama.image.model"]
    if len(layers)!=1 or layers[0]["digest"]!="sha256:"+sha or layers[0]["size"]!=model.stat().st_size:
        raise ValueError("Ollama rewrote the model")


class Options:
    def __init__(self,c,options):
        self.channel=c
        self.options=options

    def start(self,path,body):
        body["options"].update(self.options)
        return self.channel.start(path,body)


@contextlib.contextmanager
def ollama(model,n,t,sha=MODEL_SHA,store=Path(".local/bench-ollama")):
    env,options=config(store,n,t,sha)
    with server(["build/ollama-fd"],n,service="ollama",env=env,startup=1800) as (channels,ctrl,p):
        version=ctrl.json("/api/version")["version"]
        if version!="0.40.22":raise RuntimeError(version)
        import_model(ctrl,Path(env["OLLAMA_MODELS"]),model,sha)
        clients=[Options(c,options) for c in channels]
        # Load weights outside the measured interval, like the other servers.
        # An empty prompt is a load request in the pinned Ollama API.
        check=ctrl.json("/api/generate",{"model":"convoy","options":options,"stream":False,"raw":True})
        if not check.get("done"):raise RuntimeError(check)
        status=ctrl.json("/api/ps")
        if not status["models"]:raise RuntimeError(status)
        p.runner_info=status["models"][0]
        yield clients,ctrl,p


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--agents",type=int,default=4)
    ap.add_argument("--threads",type=int,default=1)
    opt=ap.parse_args()
    if digest("examples/cues.gguf")!=MODEL_SHA:raise ValueError("unexpected model")
    with ollama("examples/cues.gguf",opt.agents,opt.threads) as (clients,control,p):
        print(p.runner_info,flush=True)
        print(stream(clients[0],"France","ollama"),flush=True)
        from measure import exercise
        print(exercise(clients,list(range(opt.agents)),"ollama"),flush=True)
        print(p.server_log()[-1900:].decode(errors="replace"),flush=True)
