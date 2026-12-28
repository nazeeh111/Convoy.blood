"""Draw and validate one in-progress, all-lane sharing event from Swatch."""
from __future__ import annotations

import argparse
from html import escape
import json
from pathlib import Path

from swatch import suite


def draw(doc):
    event,=[e for e in doc["engine"]["grouped"]["events"] if e["fetch"]==69]
    if (event["batch"],event["width"],event["layer"],event["expert"])!=(34,2,1,6):
        raise ValueError("unexpected load")
    tasks=suite()
    rows=[]
    for i,step,rank in event["readers"]:
        reference=doc["reference"][i]
        token=step*3+event["layer"]
        choices=reference["routes"][token]
        answer=bytes(reference["token_ids"]).decode("ascii")
        if not (step==4 and reference["layers"][token]==1 and len(choices)==2 and
                rank in (0,1) and choices[rank]==6 and tasks[i].key=="A" and answer==tasks[i].answer):
            raise ValueError("different destination, rank, prefix or output")
        rows.append((i,answer[:step],answer[step:],choices))
    if ([r[0] for r in rows]!=list(range(16)) or len({r[1] for r in rows})!=16 or
            sum(choices[1]==6 for i,a,b,choices in rows)!=1):
        raise ValueError("need all 16 distinct prefixes and both ranks")
    parts=['<svg xmlns="http://www.w3.org/2000/svg" role="img" width="1120" height="768" '
           'viewBox="0 0 1120 768" aria-labelledby="title desc">',
           '<title id="title">One expert load, sixteen different answers in progress</title>',
           '<desc id="desc">Each user asks A after giving a different pair of colors. All sixteen generated prefixes '
           'differ after four digits. In layer 1 all requests selected expert 6. Request 11 ranked it second. '
           'Every answer matched its own history and independent decoding.</desc>',
           '<rect width="1120" height="768" fill="#f8f9f6" rx="16"/>',
           '<g font-family="system-ui, sans-serif" fill="#142f43">']
    def label(x,y,body,size=17,color="#142f43",weight=500,mono=False,anchor="start"):
        face=' font-family="ui-monospace, Menlo, monospace"' if mono else ""
        parts.append(f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" '
                     f'fill="{color}" font-weight="{weight}"{face}>{escape(str(body))}</text>')
    def box(x,y,w,h,color,r=6):
        parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{color}"/>')
    dark="#142f43"
    muted="#4c626c"
    teal="#006550"
    label(36,48,"One load, sixteen answers in progress",32,dark,620)
    label(36,81,"Each history supplied two unseen colors. All clients asked for A. The first four generated digits already differed.",18,muted,450)
    box(36,108,1048,68,dark,10)
    label(60,150,"Load 69",24,"#fff",610)
    label(232,150,"Layer 1",20,"#cee4e3",500)
    label(380,150,"Expert 6",24,"#fff",610)
    label(584,150,"48 KiB of weights",18,"#cee4e3")
    label(1058,150,"16 decoder requests",20,"#fff",550,False,"end")
    for col in (0,1):
        x=36+col*544
        for pos,title in ((0,"Request"),(100,"Answer so far"),(263,"Rest"),(357,"Router order")):
            label(x+pos,222,title,16,muted,540)
        for j in range(8):
            index=col*8+j
            i,base,end,selected=rows[index]
            y=260+56*j
            parts.append(f'<path d="M{x} {y-28}h504" stroke="#d3dddd"/>')
            label(x+4,y+7,f"{i+1:02d}",18,muted,460,True)
            box(x+56,y-16,32,32,"#"+base+end,8)
            label(x+100,y+8,base,22,dark,600,True)
            parts.append(f'<path d="M{x+192} {y}h46m-6 -6l6 6 -6 6" fill="none" stroke="#90a2a6" stroke-width="1.6"/>')
            label(x+263,y+8,end,22,muted,500,True)
            for k,key in enumerate(selected):
                left=x+360+k*54
                active=key==6
                box(left,y-16,44,32,teal if active else "#e4ebe8")
                label(left+22,y+6,key,18,"#fff" if active else dark,560,True,"middle")
    parts.append('<path d="M560 204V682M36 684H1084" stroke="#c5d2d3"/>')
    label(36,718,"The router put expert 6 second for request 11 and first for the other 15. Convoy preserved that order.",17,dark,550)
    label(36,746,"Swatch audit   /   Grouped run   /   Batch 34 read two neighboring experts   /   Every output matched independent llama.cpp",15,muted,450)
    return "\n".join([*parts,"</g>","</svg>"])+"\n"


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path,nargs="?",default=Path("results/swatch"))
    a=p.parse_args()
    source=a.folder/"recall.json"
    target=a.folder/"load69.svg"
    content=draw(json.loads(source.read_text()))
    if target.exists():
        if target.read_text()!=content:raise ValueError("different figure")
    else:
        with target.open("x") as f:f.write(content)
    print("checked all 16 destinations in load 69")
