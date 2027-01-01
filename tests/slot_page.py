"""Reproduce the interactive budget map and check small inputs and privacy."""
from __future__ import annotations

import json
from pathlib import Path
import random
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import xml.etree.ElementTree as xml

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
import audit_log
import cache_bound
import lifetime
import slot_map
import slot_view as view


def page(doc):
    raw=view.render(doc)
    assert b"<script src" not in raw and b"default-src 'none'" in raw
    assert b"__PAIR_DATA__" not in raw
    encoded=raw.split(b'id="data">',1)[1].split(b"</script>",1)[0]
    assert set(doc)==set("schema pair width height minimum aligned distinct slot_bytes steps needed grid lead max_lead".split())
    assert json.loads(encoded)==doc and len(raw)<2<<20
    return raw


def certified():
    root=ROOT/"results/trace/limits"
    slot_map.verify(root)
    args=SimpleNamespace(selections=None,archive=None,audit_log=None,slot_bytes=None,pair=[1,2],decode_only=False,max_lead=None)
    doc=view.source(args)
    assert (root/"index.html").read_bytes()==page(doc)
    assert doc["minimum"]==83 and doc["width"]==doc["height"]==85
    assert doc["grid"].count(0)==1 and max(doc["needed"])==83
    assert sum(v<=82 for v in doc["grid"])==552 and sum(v<=83 for v in doc["grid"])==3901
    assert doc["lead"]==3 and lifetime.lead(doc["steps"])==3
    assert max(doc["needed"])==83
    raw,shape,_=audit_log.capacity(ROOT)
    lanes=cache_bound.routes(raw,shape["experts"])
    cut=json.loads((root/"frontier.json").read_text())["cut"]
    # A second cut check using only row sets and closure under unit steps.
    forbid={(i,j,s):w for i,j,s,w in cut}
    assert len(forbid)==len(cut)==57
    reachable={(0,0)}
    stack=[(0,0)]
    used=set()
    while stack:
        i,j=stack.pop()
        assert i+j<=53
        for tag,(x,y) in (("a",(i+1,j)),("b",(i,j+1))):
            if (i,j,tag) in forbid:
                done=set().union(*lanes[0][:x],*lanes[1][:y])
                later=set().union(*lanes[0][i+1:],*lanes[1][j+1:])
                assert len(done&later)==forbid[i,j,tag]>82
                used.add((i,j,tag))
            elif (x,y) not in reachable:
                reachable.add((x,y))
                stack.append((x,y))
    assert len(reachable)==552 and used==set(forbid)
    assert reachable=={(p%85,p//85) for p,q in enumerate(doc["grid"]) if q<=82}
    assert max(x+y for x,y in reachable)==53
    assert lifetime.replay(*lanes,doc["steps"])==83
    svg=xml.parse(root/"threshold.svg").getroot()
    assert svg.get("viewBox")=="0 0 900 558"
    assert len(svg.findall("{*}polyline"))==2
    assert all(len(e.get("points").split())==169 for e in svg.findall("{*}polyline"))
    print("Independently checked all 57 blocked exits, 169 positions and both capacity figures.",flush=True)


def examples():
    rng=random.Random(810345)
    for t in range(120):
        keys=rng.randint(2,20)
        lanes=[[tuple(rng.sample(range(keys),rng.randint(1,min(6,keys))))
                for _ in range(rng.randint(1,12))] for _ in range(2)]
        report=view.build(lanes)
        rev=view.build(lanes[::-1])
        m,n=report["width"],report["height"]
        assert all(report["grid"][j*m+i]==rev["grid"][i*n+j] for i in range(m) for j in range(n))
        assert report["minimum"]==rev["minimum"]==report["grid"][-1]
        page(report)
        constrained=view.build(lanes,max_lead=1)
        assert constrained["minimum"]>=report["minimum"] and constrained["lead"]==1
        assert constrained["minimum"]<=constrained["aligned"]
        assert all(w<0 or w>=v for v,w in zip(report["grid"],constrained["grid"],strict=True))
    # No persistent demand at either boundary, but the key itself needs a slot.
    direct=view.build([[(0,)],[(0,)]])
    assert direct["minimum"]==1 and direct["grid"]==[0,1,1,1]
    print("Forward and reverse checks agree on 120 irregular pairs and transient-only demand.",flush=True)


def cli():
    def run(*args,data=None,ok=True):
        result=subprocess.run([ROOT/"convoy","map",*map(str,args)],input=data,capture_output=True,
                              cwd=tmp,timeout=600)
        assert b"Traceback" not in result.stderr and bool(result.returncode)==(not ok)
        assert b"PRIVATE" not in result.stdout+result.stderr
        return result.stdout
    records=[dict(experts=30001,prompt=[[[30000],[0]],[[30000],[2]]],decode=[[[3],[8]]]),
             dict(experts=30001,prompt=[[[0],[1]]],decode=[]),
             dict(experts=30001,prompt=[[[0],[2]]],decode=[[[8],[1]]])]
    data=b"".join((json.dumps(r)+"\n").encode() for r in records)
    with tempfile.TemporaryDirectory() as tmp:
        dest=Path(tmp)/"PRIVATE.html"
        run("--selections","-","--pair",3,1,"--slot-bytes",8192,"--out",dest,data=data)
        saved=dest.read_bytes()
        assert stat.S_IMODE(dest.stat().st_mode)==0o600
        assert all(x not in saved for x in (b"PRIVATE",b"30000",b"30001",b'"prompt":',b'"routes":',b'"decode":'))
        for args in (("--out",dest),("--out",Path(tmp)/"bad.json"),("--pair",1,1),
                     ("--selections","-","--decode-only"),("--selections","-","--pair",1,4),
                     ("--audit-log","-"),("--chunk",2),("--slot-bytes",5)):
            run(*args,data=data,ok=False)
        run("--selections","-",data=b'{"PRIVATE":true}',ok=False)
        assert dest.read_bytes()==saved and list(Path(tmp).iterdir())==[dest]
        summary=run("--audit-log","-","--experts",224,data=(ROOT/"results/capacity/first.jsonl").read_bytes())
        assert b"83 slots" in summary and b"53 of 168" in summary
        run("--max-lead","0",ok=False)
        assert b"85 slots" in run("--max-lead",1)
        assert b"84 slots" in run("--max-lead",2)
        assert b"83 slots" in run("--max-lead",3)
    print("Tested anonymous stdin, raw engine input, reversed lanes and exclusive private output.")


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    certified()
    examples()
    cli()
