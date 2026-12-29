"""The four fixed-order tests and the best savings allowed by their tag lifetimes."""
from __future__ import annotations

import argparse
from pathlib import Path
from shadow import ROOT,need
from shadow_report import checked


def draw(source):
    table=checked(source)
    ink="#142f45"
    teal="#00695e"
    orange="#ac4325"
    quiet="#425e70"
    gray="#d7dfe2"
    out=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1120 520" role="img" aria-labelledby="title desc">',
         '<title id="title">Logical expert loads saved at a fixed cache order</title>',
         '<desc id="desc">Four CPU replay comparisons. A bar measures actual savings from shadow scheduling. '
         'A ring marks the largest possible savings with the given tag order and deadlines. '
         'Staggered Granite stays below ten percent even at that limit.</desc>',
         '<rect width="1120" height="520" rx="16" fill="#faf9f6"/>',
         '<g font-family="system-ui, sans-serif">']
    def label(x,y,text,size=16,weight=500,color=ink,anchor="start"):
        out.append(f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" font-weight="{weight}" '
                   f'text-anchor="{anchor}">{text}</text>')
    def x(v):return round(307+v*2120,2)
    label(32,47,"How much can sharing save at a fixed cache order?",30,700)
    label(32,78,"Logical loads avoided relative to interleaving    /    eight expert slots    /    CPU replay",17,450,quiet)
    out.append(f'<path d="M33 113h30" stroke="{teal}" stroke-width="12"/>')
    label(74,118,"Shadow policy",15)
    out.append(f'<path d="M232 113h33" stroke="{ink}" stroke-width="2"/>')
    out.append(f'<circle cx="265" cy="113" r="6" fill="#faf9f6" stroke="{ink}" stroke-width="2.5"/>')
    label(279,118,"Best possible at the same order",15)
    out.append(f'<path d="M583 102v21" stroke="{orange}" stroke-width="2" stroke-dasharray="5 3"/>')
    label(598,118,"10% requirement",15,550,orange)
    for at,heading in ((32,"Trace"),(166,"Arrival")):label(at,164,heading,15,600,quiet)
    for at,heading in ((959,"Saved"),(1085,"Limit")):label(at,164,heading,15,600,quiet,"end")
    for tick in range(0,26,5):
        at=x(tick/100)
        label(at,164,f"{tick}%",14,500,quiet,"middle")
        out.append(f'<path d="M{at} 178V409" stroke="{gray}" stroke-width="1"/>')
    for i,(tag,name,n,arrival) in enumerate((("olmoe","OLMoE",16,"together"),("olmoe","OLMoE",16,"staggered"),
                                             ("granite","Granite",12,"together"),("granite","Granite",12,"staggered"))):
        key=(tag,n,8,arrival)
        control=table[key+("interleaved",)]["loads"]
        shadow=table[key+("shadow",)]["loads"]
        best=table[key+("drain",)]["loads"]
        a,b=1-shadow/control,1-best/control
        need(0<=a<=b<=.25,"outside the fixed savings scale")
        tone=teal if a>=.1 else orange
        y=205+58*i
        if i==2:out.append(f'<path d="M32 {y-29}H1088" stroke="{gray}"/>')
        label(32,y+6,f"{name} · {n}",17,620)
        label(166,y+6,arrival.title(),16,480,quiet)
        out.append(f'<rect x="{x(0)}" y="{y-11}" width="{x(a)-x(0):.2f}" height="22" rx="3" fill="{tone}">'
                   f'<title>{control:,} private loads, {shadow:,} with shadow scheduling</title></rect>')
        out.append(f'<path d="M{x(a)} {y}H{x(b)}" stroke="{ink}" stroke-width="2.5"/>')
        out.append(f'<circle cx="{x(b)}" cy="{y}" r="6.5" fill="#faf9f6" stroke="{ink}" stroke-width="2.5">'
                   f'<title>{best:,} minimum logical loads</title></circle>')
        label(959,y+6,f"{a:.1%}",19,650,tone,"end")
        label(1085,y+6,f"{b:.1%}",19,650,ink,"end")
    out.append(f'<path d="M{x(.1)} 177V405" stroke="#faf9f6" stroke-width="4"/>')
    out.append(f'<path d="M{x(.1)} 177V405" stroke="{orange}" stroke-width="2" stroke-dasharray="6 5"/>')
    out.append(f'<rect x="29" y="428" width="1062" height="66" rx="8" fill="#f2ebe2"/>')
    key=("granite",12,8,"staggered")
    before=table[key+("interleaved",)]["loads"]
    gap=before-table[key+("drain",)]["loads"]
    need(10*gap<before,"caption requires a sub-threshold optimum")
    label(48,455,f"Staggered Granite can save at most {gap:,} of {before:,} loads with these tag lifetimes.",18,650)
    label(48,479,"Meeting the target would require changing the cache order or the scheduling constraints.",15,450,quiet)
    return "\n".join(out+["</g>","</svg>",""])


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("path",type=Path)
    a=p.parse_args()
    svg=draw(ROOT/"results/trace/shadow.csv")
    need(not a.path.is_symlink(),"linked output")
    if a.path.exists():need(svg==a.path.read_text(),"different existing diagram")
    else:
        with a.path.open("x") as f:f.write(svg)
