"""Small integration test of all capacity paths, without large weights."""
import argparse
from contextlib import contextmanager
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from capacity import command, LIMIT, private_ollama, receive, scratch_checkpoint
from capacity_report import aggregate, read, outputs
from fixtures import digest, F32
from measure import guard


class Events(list):
    status=200

    def start(self,url,body):
        assert url=="/completion" and body["n_predict"]==3
        return self


def throws(expected,fn):
    try:fn()
    except expected:return
    raise AssertionError(f"expected {expected}")


def unit():
    for n in range(1,17):
        cmd=command("engine","llama-batch",n,"1-unified","model.gguf",False)
        assert cmd[-2]==LIMIT==3 and cmd[2]==n
        assert command("server","llama-server",n,"1-unified","file",False)[-1]=="--no-repack"
    throws(ValueError,lambda:command("server","llama-batch",1,"1-unified","file",False))
    throws(ValueError,lambda:command("server","ollama",1,"1","file",True))
    reply=Events([b":\n",b"\n",b'data:{"content":"ok","tokens":[10,11],"stop":false}\n',
                  b":keepalive\r\n",b'data: {"content":"!","tokens":[12],"stop":true,'
                  b'"timings":{"prompt_n":4,"cache_n":0}}\n'])
    r=receive(reply,"llama-server",0)
    assert r["text"]=="ok!" and r["ids"]==[10,11,12] and r["tokens"]==3
    throws(ValueError,lambda:receive(Events(reply[:3]),"llama-server",0))
    # One failed suffix still costs time. One unmeasured cell supplies no estimate.
    plan=[["engine","convoy",1,i,"4-0-sync"] for i in (0,1)]+[
          ["server","ollama",1,0,"1"]]
    case=dict(samples=[dict(tokens=3,matched=False,elapsed_ns=5,first_ns=2)],
              stats=dict(elapsed_ns=10,device_read_ops=9,peak_rss_bytes=1048576))
    a,b=list(aggregate({"plan":plan},[case]))
    assert a["status"]=="partial with mismatch" and a["tasks_per_hour"]==0
    assert a["device_read_ops_per_token"]==3 and a["peak_mib"]==1
    assert b["status"]=="missing" and b["tasks_per_hour"] is None and b["p95_ms"] is None
    print("three-token limit, SSE pings, missing cells and mismatch accounting passed")


def hardlink():
    @contextmanager
    def fake(model,n,threads,sha,store):
        linked=store/"weights"
        os.link(model,linked)
        yield linked
    with tempfile.TemporaryDirectory(prefix="convoy-links-") as folder:
        path=Path(folder)/"example"
        path.write_text("preserve me")
        start=path.stat()
        try:
            with private_ollama(fake,path,1,1,"test") as linked:
                assert not path.samefile(linked) and path.stat().st_nlink==1
                os.utime(linked,(1,1))
                linked.write_text("private registry contents")
                raise RuntimeError("forced exit")
        except RuntimeError as e:
            assert str(e)=="forced exit"
        assert not linked.exists() and path.stat().st_nlink==1 and path.read_text()=="preserve me"
        assert path.stat().st_mtime_ns==start.st_mtime_ns
        throws(FileExistsError,lambda:scratch_checkpoint(path,path))
        large=Path(folder)/"over-budget"
        with large.open("xb") as out:
            out.write(b"c"*((2<<20)+1))
        clone=Path(folder)/"clone"
        try:
            scratch_checkpoint(large,clone)
        except (OSError,subprocess.CalledProcessError,ValueError) as e:
            print("copy-on-write unavailable, full copy refused",type(e).__name__)
        else:
            assert not clone.samefile(large) and clone.read_bytes()==large.read_bytes()
            with clone.open("r+b") as out:out.write(b"x")
            assert large.read_bytes()[:1]==b"c"
            print("copy-on-write isolation passed")
    print("temporary Ollama import removed after a forced failure")


def integration(args):
    guard(Path(tempfile.gettempdir()),args.reserve_gib,args.min_free_percent)
    model=ROOT/F32.label
    assert model.stat().st_size==1525408 and digest(model)==F32.sha
    start=model.stat()
    original=model.read_bytes()
    hardlink()
    with tempfile.TemporaryDirectory(prefix="convoy-trial-") as folder:
        dest=Path(folder)
        cmd=[sys.executable,"-B","bench/capacity.py","examples/cues.gguf","--cue-check","--out",folder,
             "--agents","1","4","16","--reserve-gib",str(args.reserve_gib),
             "--min-free-percent",str(args.min_free_percent)]
        subprocess.run(cmd,check=True,timeout=1800)
        meta,rows=read(dest,False)
        assert len(rows)==21 and sum(r["matches"] for r in rows)==147
        assert meta["cue_check"] and all(r["matches"]==r["agents"] for r in rows)
        report=outputs(dest,False)
        assert "21 of 21" in report["REPORT.md"] and len(report)==3
        path=dest/"sweep.jsonl"
        saved=path.read_bytes()
        assert os.fsencode(ROOT) not in saved and os.fsencode(tempfile.gettempdir()) not in saved
        repeat=subprocess.run(cmd,check=True,capture_output=True,text=True,timeout=60)
        assert "21 previous trials verified" in repeat.stdout and path.read_bytes()==saved
        # Exercise a one-cell interruption using our own scratch data.
        path.write_bytes(b"".join(saved.splitlines(keepends=True)[:-1]))
        assert "20 of 21" in outputs(dest,False)["REPORT.md"]
        subprocess.run(cmd,check=True,timeout=600)
        _,again=read(dest,False)
        assert len(again)==21 and again[:-1]==rows[:-1]
        wrong=copy.deepcopy(again[0])
        wrong["cmd"][0]="wrong-backend"
        path.write_text(json.dumps(wrong)+"\n")
        throws(ValueError,lambda:read(dest,False))
        before=path.read_bytes()
        failure=subprocess.run(cmd,capture_output=True,text=True,timeout=60)
        assert failure.returncode!=0 and "mismatched command" in failure.stderr and path.read_bytes()==before
    assert os.path.samestat(start,model.stat()) and start.st_nlink==model.stat().st_nlink
    assert start.st_mtime_ns==model.stat().st_mtime_ns and model.read_bytes()==original
    print("all 7 paths across 1, 4 and 16 lanes, 147 exact suffixes, restart and drift checks passed")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--live",action="store_true")
    p.add_argument("--reserve-gib",type=int,default=40)
    p.add_argument("--min-free-percent",type=int,choices=range(101),metavar="PERCENT",
                   default=16 if sys.platform=="darwin" else 0)
    args=p.parse_args()
    if args.reserve_gib<1:p.error("positive storage reserve required")
    if args.min_free_percent and sys.platform!="darwin":p.error("memory guard requires Darwin")
    unit()
    if args.live:integration(args)
