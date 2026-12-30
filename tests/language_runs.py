"""Check the raw-text benchmark plan, all transports and rejection behavior."""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
import language_audit as audit
import language_runs as study
from fixtures import digest,F32
from unittest.mock import patch
from shakespeare import corpus,dataset,decode,sha


def reject(call):
    try:call()
    except (ValueError,KeyError):return
    raise AssertionError("invalid trial accepted")


def plan():
    tuning=list(study.plan(True))
    assert len(tuning)==44
    seen=Counter()
    rows=[]
    for scope,arm,n,setting,rep,order in tuning:
        seen[scope,arm,n,setting,rep]+=1
        assert sorted(order)==list(range(8))
        rows.append(dict(scope=scope,arm=arm,agents=n,tuning=setting,repeat=rep,
                         matches=8,stats=dict(elapsed_ns=1 if setting==study.CAL[scope,arm][0] else 3)))
    assert len(seen)==44 and set(seen.values())=={1}
    expected={k:v[0] for k,v in study.CAL.items()}
    assert study.winner(rows)==expected
    reject(lambda:study.winner(rows[:-1]))
    reject(lambda:study.winner(rows+[rows[0]]))
    for row in rows:
        if row["tuning"]==expected[row["scope"],row["arm"]]:row["matches"]=0
    assert study.winner(rows)=={k:v[1] for k,v in study.CAL.items()}
    samples=Counter()
    plans={}
    count=0
    for item in study.plan(False,expected):
        s,a,n,k,r,order=item
        cmd=study.command(item)
        assert not any(x.startswith("/") for x in cmd) and cmd.count(study.LABEL)==1
        assert sorted(order)==list(range(16*r,16*r+16))
        assert plans.setdefault((n,r),order)==order
        for i in order:samples[s,a,n,i]+=1
        if a in ("interleaved","single","grouped"):
            assert cmd[1]==("serve" if s=="server" else "engine")
            for flag,value in (("--batch","64"),("--window-us","0"),("--threads","1"),("--slots","4"),
                               ("--lanes",str(n)),("--ctx","256")):
                assert cmd[cmd.index(flag)+1]==value
            assert "--sync" in cmd and "--f32-neon" not in cmd and "--uncached" not in cmd
            assert ("--read-span" in cmd)==(a=="grouped")
            assert cmd[cmd.index("--mode")+1]==("interleaved" if a=="interleaved" else "convoy")
        if a=="llama-server":assert "--cache-prompt" in cmd
        if a=="llama-batch":assert cmd[-3:]==["32","1","--hex-prompts"]
        count+=1
    assert count==576 and len(plans)==64
    assert set(samples)=={(s,a,n,i) for s,arms in study.ARMS.items() for a in arms for n in range(1,17)
                          for i in range(64)}
    assert set(samples.values())=={1}
    print(len(tuning),"calibration and",count,"timed settings,",len(samples),"planned continuations")


def sensitivity():
    from language_report import omit_ranges,plot
    def trial(success,elapsed):
        return dict(matches=success,stats=dict(elapsed_ns=elapsed))
    blocks=[(trial(2+i,4),trial(2,4)) for i in range(4)]
    assert omit_ranges(blocks)==(.5,1.)
    assert omit_ranges([(trial(0,3),trial(1,3))]*4)==(-1.,-1.)
    zero=[(trial(1,3),trial(0,3))]*3+[(trial(1,3),trial(1,3))]
    assert omit_ranges(zero)==(None,None)
    cases=[dict(scope=s,agents=n,candidate="grouped",control="interleaved",
                success_change=.5,omit_min=.25,omit_max=.75,p95_change=-.1,faster_blocks=3)
           for n in range(1,17) for s in ("engine","server")]
    picture=plot(cases)
    assert picture.count("data-scope=")==32 and "64 held-out passages" in picture and "Swatch" not in picture
    cases[0]["omit_min"]=None
    assert plot(cases) is None


def file_check():
    with tempfile.TemporaryDirectory(prefix="convoy-checkpoint-precheck-") as d:
        p=Path(d)/"copy"
        p.write_bytes(b"1234")
        stat=p.stat()
        # Reading a file to hash it may refresh atime even without a write.
        # Check identity and content metadata at nanosecond resolution.
        os.utime(p,ns=(stat.st_atime_ns-10**10,stat.st_mtime_ns))
        stat=p.stat()
        expected=digest(p)
        after=study.checked_file(p,stat,expected)
        assert os.path.samestat(after,stat)
        assert (after.st_size,after.st_mtime_ns,after.st_nlink)==(stat.st_size,stat.st_mtime_ns,stat.st_nlink)
        os.utime(p,ns=(stat.st_atime_ns,stat.st_mtime_ns-10**10))
        reject(lambda:study.checked_file(p,stat,expected,after_import=True))
        link=Path(d)/"linked"
        os.link(p,link)
        reject(lambda:study.checked_file(p,stat,expected))
        stat=study.checked_file(p,stat,expected,after_import=True)
        # Same inode, length and timestamp with changed bytes.
        p.write_bytes(b"1235")
        os.utime(p,ns=(stat.st_atime_ns,stat.st_mtime_ns))
        for importing in (False,True):
            reject(lambda:study.checked_file(p,stat,expected,after_import=importing))
        other=Path(d)/"different"
        other.write_bytes(b"1234")
        reject(lambda:study.checked_file(other,stat,expected,after_import=True))
        symlink=Path(d)/"symbolic"
        symlink.symlink_to(other)
        reject(lambda:study.checked_file(symlink,other.stat(),expected,after_import=True))


def resume_check(temp,record,case,reference):
    # Model an interruption with exactly one valid completed trial.
    folder=Path(temp)/"resume"
    folder.mkdir()
    path=folder/"trials.jsonl"
    line=json.dumps(record)+"\n"
    with path.open("x") as f:f.write(line)
    with patch.object(study,"plan",lambda *args:iter((case,case))):
        call=lambda:study.read(folder,False,reference,complete=False)
        _,grid,rows=call()
        assert len(grid)==2 and len(rows)==1 and rows[0]["matches"]==2
        reject(lambda:study.read(folder,False,reference))
        for invalid in (line[:-1],line*3,line.replace("generated/shakespeare.gguf","changed.gguf")):
            path.write_text(invalid)
            reject(call)
            assert path.read_text()==invalid
        path.write_text(line*2)
        assert len(study.read(folder,False,reference)[2])==2


def live(agents=2):
    # One output position on an already available 1.5 MB file. The main
    # study uses a separately trained language model with the full cap.
    from prompt_reference import independent
    from measure import Counters,guard
    from report import pooled
    from shakespeare import Window
    assert digest(F32.label)==F32.sha
    rows=[Window(i,"\n"*(96-len(q))+q,"") for i,q in enumerate(("France:","NaCl:"))]
    reference=independent(F32.label,[q.prefix for q in rows],64,1)
    assert [q["prompt_eval_count"] for q in reference]==[96]*2 and all(q["token_ids"] for q in reference)
    old=study.LIMIT,audit.LIMIT
    study.LIMIT=audit.LIMIT=1
    count=0
    try:
        with tempfile.TemporaryDirectory(prefix="convoy-generation-precheck-") as d:
            model=Path(d)/"fixture.gguf"
            guard(Path(d),40,16 if sys.platform=="darwin" else 0)
            with model.open("xb") as f:f.write(Path(F32.label).read_bytes())
            for scope,arms in study.ARMS.items():
                for arm in arms:
                    n=agents
                    order=[0,1]
                    key=study.CONFIG[arm] if arm in study.CONFIG else study.CAL[scope,arm][0]
                    case=scope,arm,n,key,0,order
                    before=study.checked_file(model,model.stat(),F32.sha)
                    cmd=study.command(case,model)
                    if scope=="engine":stats,samples=study.engine(cmd,arm,order,rows)
                    else:stats,samples=study.http(cmd,arm,order,rows,model,F32.sha,Path(d)/"registry",n,Counters())
                    study.checked_file(model,before,F32.sha,after_import=arm=="ollama")
                    record=dict(scope=scope,arm=arm,agents=n,tuning=key,repeat=0,order=order,
                                cmd=study.command(case),samples=samples,stats=stats,matches=2,idle=dict(duration_ns=1,device_ops=None))
                    checked=study.validate(record,case,reference)
                    if not count:resume_check(d,record,case,reference)
                    cell=pooled([checked])
                    assert cell["completed"]==cell["accepted_tokens"]==cell["reported_eval_count"]==2
                    assert cell["prompt_tokens"]==192 and 0<cell["p95_first_ms"]<=cell["p95_ms"]
                    assert cell["idle_device_ops_per_sec"] is None
                    assert all(s["text_sha256"]==sha(decode(reference[s["task"]]["token_ids"]).encode())
                               for s in checked["samples"])
                    assert all(z.prefix not in json.dumps(record) for z in rows)
                    for field,invalid in ((0,samples[1][0]),(1,"00"*32),(2,0),(3,98),(4,999),(5,-1),(6,-1)):
                        bad=deepcopy(record)
                        bad["samples"][0][field]=invalid
                        reject(lambda:study.validate(bad,case,reference))
                        if field==1:
                            bad["matches"]=1
                            assert study.validate(bad,case,reference)["matches"]==1
                    count+=2
                    print(scope,arm,"passed",flush=True)
        assert not Path(d).exists()
    finally:
        study.LIMIT,audit.LIMIT=old
    assert digest(F32.label)==F32.sha
    print(count,"short outputs, 63 deliberately bad samples, nine honestly scored mismatch controls")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--live",action="store_true")
    a=p.parse_args()
    plan()
    sensitivity()
    file_check()
    if a.live:live()
