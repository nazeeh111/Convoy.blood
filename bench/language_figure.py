"""Illustrate a measured load serving unrelated, unequal-length continuations."""
from __future__ import annotations

import argparse
import html
import json
from pathlib import Path

from fixtures import digest
from read_audit import verify
from shakespeare import fingerprint,need

INK="#132f45"
MUTED="#445f6c"
TEAL="#006b60"
FAINT="#dfebe7"
SAND="#fff5d9"


def select(ref,events):
    """Favor many different prefixes at their shortest common length."""
    def score(event):
        readers=event["readers"]
        n=min(t for i,t,k in readers)
        heads={tuple(ref[i]["token_ids"][:n]) for i,t,k in readers}
        return len(heads),len({t for i,t,k in readers}),-event["fetch"]
    options=[e for e in events if len(e["readers"])==score(e)[0]]
    need(options,"no all-diverged event")
    event=max(options,key=score)
    users=sorted(event["readers"],key=lambda q:(-q[1],q[0]))
    def distinct(n):return len({tuple(ref[i]["token_ids"][:n]) for i,t,k in users})==len(users)
    common=next(n for n in range(1,min(q[1] for q in users)+1) if distinct(n))
    return event,users,common


def chart(folder):
    file=folder/"reference.json"
    ref=json.loads(file.read_text())["test"]["routes"]
    arm=json.loads((folder/"grouped.json").read_text())
    need(arm["policy"]=="grouped" and not arm["differences"] and arm["digest"]==fingerprint(ref)
         and arm["reference"]==digest(file),"different independent target")
    s=arm["metrics"]
    need(verify(ref,s,arm["events"],lanes=16,layers=3,experts=8,top=2,batch=64,span=4)==arm["audit"],
         "inconsistent load provenance")
    event,readers,prefix=select(ref,arm["events"])
    step_count=len({r[1] for r in readers})
    count=len(readers)
    lo,hi=readers[-1][1],readers[0][1]
    size=hi
    y0=211
    pitch=42
    bottom=y0+pitch*(count-1)+25
    height=bottom+115
    col=min(33,735//size)
    start=144
    def left(index):return start+col*index
    def symbol(i):
        need(i in (10,32) or 33<=i<127,"this drawing needs single-token ASCII")
        return {32:"·",10:"↵"}.get(i,chr(i))
    title=f"One expert read advanced {count} different continuations"
    desc=(f"Grouped load {event['fetch']} served {count} distinct generated prefixes at {step_count} "
          f"different lengths, from {lo} through {hi} tokens. The first {prefix} tokens already differ.")
    out=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1120 {height}" '
         'role="img" aria-labelledby="title desc">',
         f'<title id="title">{title}</title>',f'<desc id="desc">{desc}</desc>',
         f'<rect width="1120" height="{height}" rx="16" fill="#faf9f6"/>',
         '<g font-family="system-ui, sans-serif">']
    def rect(x,y,width,h,fill,r=5):
        out.append(f'<rect x="{x}" y="{y}" width="{width}" height="{h}" rx="{r}" fill="{fill}"/>')
    def text(x,y,label,size=15,weight=500,color=INK,anchor="start",mono=False):
        font=' font-family="ui-monospace, Menlo, monospace"' if mono else ""
        out.append(f'<text x="{x}" y="{y}" text-anchor="{anchor}" fill="{color}" font-weight="{weight}"'
                   f' font-size="{size}"{font}>{html.escape(str(label))}</text>')
    text(36,39,"CONVOY.BLOOD    /    LIVE ROUTE AUDIT",14,680,TEAL)
    text(1080,39,f"LOAD {event['fetch']:,}    /    LAYER {event['layer']}    /    EXPERT {event['expert']}",
         14,680,MUTED,"end")
    text(35,85,title,34,710)
    text(36,117,f"The {count} requests were at {step_count} different positions. "
                f"The first {prefix} generated tokens distinguish all of them.",18,460,MUTED)
    rect(28,142,1064,1,"#d6e1df",0)
    text(35,174,"Request",15,630,MUTED)
    text(start,174,"Tokens already generated",15,630,MUTED)
    text(940,174,"Length",15,630,MUTED,"middle")
    text(1040,174,"Rank",15,630,MUTED,"middle")
    for index,(i,n,k) in enumerate(readers):
        y=y0+index*pitch
        tokens=ref[i]["token_ids"][:n]
        out.append(f'<g data-task="{i}" data-length="{n}" data-rank="{k}">')
        text(62,y+6,i,17,640,INK,"middle")
        for j,v in enumerate(tokens):
            active=j<prefix
            rect(left(j),y-15,col-3,31,TEAL if active else FAINT,4)
            text(left(j)+(col-3)/2,y+6,symbol(v),18,620,"#ffffff" if active else INK,"middle",True)
        text(940,y+6,n,17,670,INK,"middle")
        rect(1010,y-14,60,29,SAND,7)
        text(1040,y+6,("1st","2nd")[k],16,630,"#764614","middle")
        out.append("</g>")
    rect(28,bottom+9,1064,1,"#d6e1df",0)
    rect(37,bottom+32,16,16,TEAL,3)
    text(64,bottom+46,"Distinguishing prefix",16,620)
    text(292,bottom+46,"·   Space",16,620)
    text(407,bottom+46,"↵   Line break",16,620)
    text(1081,bottom+46,"Rank is the original router choice",16,510,MUTED,"end")
    text(36,bottom+84,"Tiny Shakespeare    /    Raw generation    /    16 lanes with four slots    /    "
         "One box per emitted byte token",15,500,MUTED)
    return "\n".join(out+["</g>","</svg>",""])


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("--check",action="store_true")
    a=p.parse_args()
    svg=chart(a.folder)
    dest=a.folder/"continuations.svg"
    need(not dest.is_symlink(),"linked figure")
    if a.check or dest.exists():need(dest.read_text()==svg,"different figure")
    else:
        with dest.open("x") as f:f.write(svg)
    print("verified continuation figure",len(svg))
