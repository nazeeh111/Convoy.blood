"""Plot every matched block-omission range with the full pooled rate change."""
from __future__ import annotations
import argparse
import csv
import html
import math
from pathlib import Path
from statistics import median

DARK="#132f45"
MUTED="#475f6b"
WIN="#006b60"
LOSS="#ad4324"
GRID="#d5dedd"


def effect_rows(folder,candidate,control):
    points={}
    with (folder/"comparisons.csv").open() as f:
        for r in csv.DictReader(f):
            if (r["candidate"],r["control"])!=(candidate,control):continue
            k=r["scope"],int(r["agents"])
            if k in points:raise ValueError("duplicate comparison")
            a,b=(("omit_min_rate","omit_max_rate") if "omit_min_rate" in r
                 else ("omit_one_min_rate_change","omit_one_max_rate_change"))
            point=(float(r["rate_change"]),float(r[a]),float(r[b]),float(r["p95_change"]),int(r["faster_blocks"]))
            if not all(math.isfinite(x) for x in point) or point[1]>point[2] or not 0<=point[4]<=4:
                raise ValueError("invalid point")
            points[k]=point
    if set(points)!={(s,n) for s in ("server","engine") for n in range(1,17)}:
        raise ValueError("incomplete rate comparison")
    return points


def scale(points):
    values=[100*x for row in points.values() for x in row[:3]]
    low,high=min(*values,0),max(*values,0)
    raw=max(.5,(high-low)/5)
    power=10**math.floor(math.log10(raw))
    step=next(x*power for x in (1,2,2.5,5,10) if x*power>=raw)
    lower,upper=math.floor(low/step),math.ceil(high/step)
    return step,min(lower,-1),max(upper,1)


def signed(x):
    if abs(x)<.0005:return "0.0%"
    return f"{x:+.1%}".replace("-","−")


def draw(points,title,subtitle,*,sample="128 Swatch histories",footer=None):
    step,lo,hi=scale(points)
    out=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1120 808" role="img" aria-labelledby="title desc">',
         f'<title id="title">{html.escape(title)}</title>',
         f'<desc id="desc">Each dot is the pooled rate change for {html.escape(sample)}. Each horizontal '
         'line spans the four changes obtained by dropping one matched block at a time. Positive values '
         'favor the first policy. Lower completion latency is better.</desc>',
         '<rect width="1120" height="808" rx="16" fill="#faf9f6"/>',
         '<g font-family="system-ui, sans-serif">']
    def text(x,y,value,size=15,weight=500,color=DARK,anchor="start"):
        out.append(f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" font-weight="{weight}" '
                   f'text-anchor="{anchor}">{html.escape(str(value))}</text>')
    def line(x1,y1,x2,y2,color,thickness=1):
        out.append(f'<path d="M{x1} {y1}L{x2} {y2}" stroke="{color}" stroke-width="{thickness}"/>')
    def dot(x,y,r,color):
        out.append(f'<circle fill="{color}" stroke="#faf9f6" stroke-width="1.5" cx="{x}" cy="{y}" r="{r}"/>')
    text(32,44,title,29,700)
    text(32,75,subtitle,16,460,MUTED)
    dot(39,109,6,WIN)
    text(52,114,"Faster",15)
    dot(141,109,6,LOSS)
    text(154,114,"Slower",15)
    line(249,109,283,109,MUTED,2)
    for x in (249,283):line(x,105,x,113,MUTED)
    text(294,114,"Range after omitting one matched block",15)
    text(1084,114,"Shading marks 8–16 agents",15,500,MUTED,"end")
    top=211
    pitch=27
    bottom=top+15*pitch
    out.append(f'<rect x="21" y="{top+7*pitch-13}" width="1078" height="{9*pitch}" rx="8" fill="#e9f1f0"/>')
    text(33,180,"Agents",14,610,MUTED)
    for n in range(1,17):text(55,top+(n-1)*pitch+5,n,15,630,DARK,"middle")
    for s,L,header in (("engine",111,"Direct engine"),("server",627,"Streaming HTTP")):
        def position(pct):
            return round(L+390*(pct/step-lo)/(hi-lo),2)
        text(L+195,152,header,20,650,DARK,"middle")
        for t in range(lo,hi+1):
            x=position(t*step)
            text(x,181,f"{t*step:g}%".replace("-","−"),13,520,MUTED,"middle")
            line(x,193,x,bottom+13,"#8a9ea5" if not t else GRID,1.6 if not t else 1)
        primary=[]
        for n in range(1,17):
            rate,lower,upper,p95,wins=points[s,n]
            if n>=8:primary.append((rate,p95,wins))
            y=top+pitch*(n-1)
            x,a,b=(position(p*100) for p in (rate,lower,upper))
            color=WIN if rate>0 else LOSS if rate<0 else MUTED
            tooltip=f"{n} agents, {signed(rate)} pooled, {signed(lower)} to {signed(upper)} after one omission"
            out.append(f'<g data-scope="{s}" data-lanes="{n}"><title>{tooltip}</title>')
            line(a,y,b,y,MUTED,2)
            for edge in (a,b):line(edge,y-4,edge,y+4,MUTED)
            dot(x,y,6,color)
            text(L+461,y+5,signed(rate),14,610,color,"end")
            out.append("</g>")
        task,latency,wins=zip(*primary)
        text(L,668,"Median rate change",14,500,MUTED)
        text(L+160,668,"Median p95 change",14,500,MUTED)
        text(L+343,668,"Faster blocks",14,500,MUTED)
        text(L,699,signed(median(task)),23,650)
        text(L+160,699,signed(median(latency)),23,650)
        text(L+343,699,f"{sum(wins)} / 36",23,650)
    line(32,724,1088,724,GRID)
    text(32,752,footer or "Each dot compares 128 histories at the same concurrency. Each block contains 32 different histories.",16)
    text(32,778,"Summaries cover the nine shaded counts. A positive p95 change means higher latency. Ranges show block sensitivity.",15,460,MUTED)
    return "\n".join(out+["</g>","</svg>",""])


def kernel(folder):
    return draw(effect_rows(folder,"grouped-neon","grouped"),
                "Does register reuse increase task throughput?",
                "Swatch    /    grouped expert reads    /    F32 NEON relative to GGML    /    positive changes favor NEON")


def base(folder):
    return draw(effect_rows(folder,"span4","interleaved"),
                "When do grouped reads beat interleaving?",
                "Swatch    /    up to four adjacent experts    /    task rate relative to interleaving    /    higher is better")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("--base",action="store_true")
    p.add_argument("--out",type=Path)
    a=p.parse_args()
    data=(base if a.base else kernel)(a.folder)
    path=a.out or a.folder/"effects.svg"
    if path.is_symlink():raise ValueError("linked diagram")
    if path.exists():
        if data!=path.read_text():raise ValueError("different existing diagram")
    else:
        with path.open("x") as f:f.write(data)
