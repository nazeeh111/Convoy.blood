"""Build the pinned Ollama server with an in-project HTTP transport overlay.

No changes to Ollama API handlers, scheduler, prompt processor, request
serialization, sampling or response streaming. The overlay substitutes the
socket dialer and supplies the same forced CPU flags as our llama.cpp server.
"""
import argparse
import hashlib
import shutil
import tarfile
import tempfile
import json
import os
from pathlib import Path
import subprocess

ROOT=Path(__file__).resolve().parents[1]
BENCH=ROOT/"bench"/"ollama"
VERSION="0.40.22"
ARCHIVE="eb81870c325d7ba15840fd731fd4ba9de665be0fc06ee605b4755eea2fbd46e3"
SOURCE=ROOT/".local"/"ollama-src"/("ollama-"+VERSION)
FILES={
    "go.mod":"5ff444280fed4d3ae8ba8009736647967a58d4937b08b45e0b3e6dc9fb6fcea8",
    "go.sum":"777e3ae6f27db2625421a59d369ed4f173882268123f52eca9144faa6b6fa765",
    "llm/llama_server.go":"75be55382b0011b3bf5328f823938bfda859b520163dbc922e92b3b7675f49db",
    "server/routes.go":"583829972499283af73d958d5e09b451c8e18e4f5fa908e04a1f6c034c24bdb7",
    "server/sched.go":"54312b65284ab96f6d5078e2967d263afaabfc7a8e93db9f8c82c81e9af8257e",
}


def verify(src):
    if (src/"LLAMA_CPP_VERSION").read_text().strip()!="b13085":
        raise ValueError("unexpected llama.cpp dependency")
    for name,expected in FILES.items():
        if hashlib.sha256((src/name).read_bytes()).hexdigest()!=expected:
            raise ValueError(f"unexpected source digest for {name}")


def fetch():
    SOURCE.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        work=Path(folder)
        archive=work/"ollama.tgz"
        url="https://codeload.github.com/ollama/ollama/tar.gz/refs/tags/v"+VERSION
        subprocess.run(["curl","-fLsS","--retry","2","--max-filesize","41943040",
                        url,"-o",archive],check=True)
        with archive.open("rb") as f:
            if hashlib.file_digest(f,"sha256").hexdigest()!=ARCHIVE:
                raise ValueError("Ollama release archive digest mismatch")
        with tarfile.open(archive) as tf:
            for entry in tf:
                name=Path(entry.name)
                if name.is_absolute() or ".." in name.parts or name.parts[0]!=SOURCE.name:
                    raise ValueError("unexpected release path")
                if not entry.isfile() or name.name.startswith(".env") or name.name.endswith(".env"):
                    continue
                dest=work/name
                dest.parent.mkdir(parents=True,exist_ok=True)
                with tf.extractfile(entry) as src,dest.open("xb") as target:
                    shutil.copyfileobj(src,target)
        unpacked=work/SOURCE.name
        verify(unpacked)
        if SOURCE.is_symlink() or SOURCE.exists():raise FileExistsError(SOURCE)
        shutil.copytree(unpacked,SOURCE)
        verify(SOURCE)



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
    p.add_argument("--source",type=Path,help="use a trusted existing Ollama v0.40.22 checkout")
    p.add_argument("--verify-only",action="store_true",help="verify existing sources without downloads or compilation")
    args=p.parse_args()
    src=args.source or SOURCE
    if not args.source and not src.exists() and not args.verify_only:fetch()
    verify(src)
    print("verified Ollama",VERSION,"with llama.cpp b13085",flush=True)
    if not args.verify_only:build(src)
