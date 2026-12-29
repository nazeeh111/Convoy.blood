"""Compare the published continuation diagram with the actual live reader list."""
from __future__ import annotations

import itertools
import json
from pathlib import Path
import sys
from xml.etree import ElementTree


def check(folder):
    original=json.loads((folder/"reference.json").read_text())["test"]["routes"]
    events=json.loads((folder/"grouped.json").read_text())["events"]
    data=next(e for e in events if e["fetch"]==3813)
    assert (data["layer"],data["expert"],data["width"])==(2,2,1)
    assert len(data["readers"])==11 and len({r[1] for r in data["readers"]})==9
    def different(e):
        n=min(r[1] for r in e["readers"])
        words=[original[i]["token_ids"][:n] for i,t,k in e["readers"]]
        return all(x!=y for x,y in itertools.combinations(words,2))
    assert different(data)
    assert max(len(e["readers"]) for e in events if different(e))==11
    words=[original[i]["token_ids"][:2] for i,_,_ in data["readers"]]
    assert len({tuple(w) for w in words})==11 and len({w[0] for w in words})<11
    svg=ElementTree.parse(folder/"continuations.svg")
    panels=[q for q in svg.findall(".//{*}g") if q.get("data-task") is not None]
    assert len(panels)==11
    cells=0
    for p,(i,n,k) in zip(panels,sorted(data["readers"],key=lambda x:(-x[1],x[0])),strict=True):
        assert (int(p.get("data-task")),int(p.get("data-length")),int(p.get("data-rank")))==(i,n,k)
        r=original[i]
        idx=5+3*(n-1)+data["layer"]
        assert r["layers"][idx]==data["layer"] and r["routes"][idx][k]==data["expert"]
        texts=p.findall("{*}text")
        assert texts[0].text==str(i) and texts[-2].text==str(n) and texts[-1].text=="1st" and k==0
        chars="".join(t.text for t in texts[1:-2]).replace("·"," ").replace("↵","\n").encode()
        assert chars==bytes(r["token_ids"][:n])
        blocks=p.findall("{*}rect")[:-1]
        assert len(blocks)==n
        for j,(box,ch) in enumerate(zip(blocks,texts[1:-2],strict=True)):
            assert box.get("fill")==("#006b60" if j<2 else "#dfebe7")
            x,y=float(box.get("x")),float(box.get("y"))
            assert x<float(ch.get("x"))<x+float(box.get("width"))<900
            assert y<float(ch.get("y"))<y+float(box.get("height"))
            cells+=1
    print("11 distinct two-token prefixes,",cells,"rendered tokens and rank assignments verified")


if __name__=="__main__":
    check(Path(sys.argv[1]))
