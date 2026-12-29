"""Draw an offline, dependency-free SVG from the pooled CSV files."""
from __future__ import annotations
import argparse
import csv
import math
from pathlib import Path


def comparison(folder,scope):
    with (folder/(scope+".csv")).open() as f:
        cells={(int(r["agents"]),r["mode"]):r for r in csv.DictReader(f)}
    points=[]
    for n in range(1,17):
        a,b=cells[n,"convoy"],cells[n,"interleaved"]
        if any(a[k]!=b[k] for k in ("trials","completed","accepted_tokens")):
            raise ValueError("unequal delivered work")
        points.append((100*(1-int(a["fetches"])/int(b["fetches"])),
                       100*(float(a["tasks_per_hour"])/float(b["tasks_per_hour"])-1)))
    return points


def draw(folder):
    return draw_points([comparison(folder,scope) for scope in ["engine","server"]])


def draw_points(runs, *, swatch=False):
    output=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1120 682" role="img" aria-labelledby="title desc">',
            '<title id="title">Convoy relative to interleaved offloading</title>',
            '<desc id="desc">Each column shows one to sixteen agents. The upper charts measure logical expert fetches avoided. Lower charts show how completed tasks per hour changed. Positive values favor Convoy. Each bar has an exact tooltip.</desc>',
            '<rect width="1120" height="682" rx="16" fill="#faf9f6"/>',
            '<g font-family="system-ui, sans-serif" fill="#102941">']
    def label(x,y,text,size=15,weight=500,anchor="start",color="#102941"):
        output.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}" fill="{color}">{text}</text>')
    label(32,46,"Convoy vs. interleaved offloading",30,720)
    subtitle="Swatch   /   single-key sharing" if swatch else "Cues"
    label(32,75,subtitle+"   /   equal completed work   /   positive values favor Convoy",17,450,color="#485b68")
    for column,label_text in enumerate(("Engine","Streaming HTTP")):
        label(300+column*540,120,label_text,23,680,"middle")
    for row,(name,top,height) in enumerate((("Logical expert fetches avoided",168,134),
                                             ("Change in completed tasks per hour",404,166))):
        vals=[p[row] for run in runs for p in run]
        step=10 if row==0 else 25
        if swatch:
            while math.ceil(max(0,max(vals))/step)-math.floor(min(0,min(vals))/step)>6:
                step*=2
        upper=max(step,step*math.ceil(max(vals)/step))
        lower=min(0,step*math.floor(min(vals)/step))
        def y(v):
            return top+height*(upper-v)/(upper-lower)
        for col,points in enumerate(runs):
            left=74+col*540
            label(left,top-17,name,16,610)
            for i in range(lower,upper+1,step):
                color="#7e8e98" if i==0 else "#d7dedf"
                output.append(f'<path d="M{left} {y(i):.2f} h450" stroke="{color}"/>')
                label(left-8,round(y(i)+5),f"{i}%",13,500,"end","#526670")
            for ix,p in enumerate(points):
                val=p[row]
                x=left+450*(ix+.5)/16
                h=abs(y(val)-y(0))
                color="#b24529" if val<0 else ("#006c63" if row==0 else "#1c5b9e")
                output.append(f'<rect x="{x-9:.2f}" y="{min(y(0),y(val)):.2f}" width="18" height="{h:.2f}" fill="{color}"><title>Concurrency {ix+1}, {name.lower()} {val:+.2f}%</title></rect>')
                label(round(x),top+height+21,str(ix+1),13,550,"middle")
            label(left+225,top+height+44,"Concurrent agents",14,500,"middle","#526670")
    label(32,654,"The test model fits in RAM. Fewer logical fetches do not establish a reduction in physical SSD reads.",16,450,color="#485b68")
    output+=["</g>","</svg>"]
    return "\n".join(output)+"\n"


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("folder",type=Path)
    args=ap.parse_args()
    content=draw(args.folder)
    out=args.folder/"sharing.svg"
    if out.exists():
        if out.read_text()!=content:raise ValueError("existing chart differs")
    else:
        with out.open("x") as f:f.write(content)
    print(out)
