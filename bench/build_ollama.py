"""Build the pinned Ollama server with an in-project HTTP transport overlay.

No changes to Ollama API handlers, scheduler, prompt processor, request
serialization, sampling or response streaming. The overlay substitutes the
socket dialer and supplies the same forced CPU flags as our llama.cpp server.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess

ROOT=Path(__file__).resolve().parents[1]
BENCH=ROOT/"bench"/"ollama"
VERSION="0.40.22"


def one(s,old,new):
    if s.count(old)!=1:raise ValueError("unexpected Ollama source near "+old)
    return s.replace(old,new)


def build(src):
    src=src.resolve()
    orig=src/"llm"/"llama_server.go"
    data=orig.read_text()
    data=one(data,'"math/rand"', '"math/rand"\n\t"syscall"')
    data=one(data,"func FindLlamaServer() (string, error) {",
             'func FindLlamaServer() (string, error) {\n\tif runner:=os.Getenv("CONVOY_RUNNER"); runner!="" { return runner,nil }')
    data=one(data,"DisableKeepAlives: true,", "DisableKeepAlives: true,\n\t\t\tDialContext: benchDial,")
    left=data.index("// Allocate a port")
    right=data.index("// Build CLI flags",left)
    data=data[:left]+"""// Placeholder URL authority, no listening TCP port.
    port=11481
    """+data[right:]
    data=one(data,"cmd = exec.Command(exe, params...)",'''params=append(params,"--device","none","--fit","off","--no-kv-offload","--no-op-offload","--no-cache-prompt","--cache-ram","0","--no-warmup","--no-repack")
    cmd = exec.Command(exe, params...)''')
    data=one(data,"if err = cmd.Start(); err != nil {",'''benchFile, err := attachBenchRunner(cmd)
    if err!=nil {return nil,0,err}
    defer benchFile.Close()
    if err = cmd.Start(); err != nil {''')
    data=one(data,"if err = AddRunnerToJob(cmd.Process.Pid);", 'fmt.Fprintf(os.Stderr,"convoy_runner_pid=%d\\n",cmd.Process.Pid)\n\tif err = AddRunnerToJob(cmd.Process.Pid);')
    data+= (BENCH/"dial.go.inc").read_text()
    stage=ROOT/"build"/"ollama-overlay"
    stage.mkdir(parents=True,exist_ok=True)
    altered=stage/"llama_server.go"
    altered.write_text(data)
    overlay=stage/"overlay.json"
    overlay.write_text(json.dumps({"Replace":{str(orig):str(altered)}}))
    subprocess.run(["go","build","-tags","nomsgpack","-mod=readonly","-overlay",overlay,
                    "-ldflags","-X github.com/ollama/ollama/version.Version="+VERSION,
                    "-o",ROOT/"build"/"ollama-fd",BENCH/"main.go"],cwd=src,check=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--source",type=Path,default=ROOT/".local"/"ollama-src"/("ollama-"+VERSION))
    build(p.parse_args().source)
