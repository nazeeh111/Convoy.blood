"""Draw one recorded load. Use only the published, authored Cues workload."""
import argparse
from html import escape
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tests"))
from sharing import PROMPTS, check


def draw(doc,fetch):
    check(doc)
    matches=[q for q in doc["trials"]["grouped"]["events"] if q["fetch"]==fetch]
    if len(matches)!=1:
        raise ValueError("select a shared expert load from the grouped trial")
    event=matches[0]
    readers=event["readers"]
    data=[]
    for i,step,rank in readers:
        ids=doc["reference"][i]["token_ids"]
        data.append((PROMPTS[i],bytes(ids[:step]).decode(),rank,bytes(ids).decode()))
    height=205+len(data)*48
    mid=159+(len(data)-1)*24
    title=f"One expert load served {len(data)} decoding requests"
    alt=f"At layer {event['layer']}, expert {event['expert']} was used by " + ", ".join(
        f"{p[:-1]} after {s}" for p,s,_,_ in data)+"."
    svg=[f'<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="{height}" '
         f'viewBox="0 0 1120 {height}" role="img" aria-labelledby="title desc">',
         f'<title id="title">{escape(title)}</title><desc id="desc">{escape(alt)}</desc>',
         f'<rect width="1120" height="{height}" fill="#f7f8f5" rx="16"/>',
         '<g font-family="system-ui, sans-serif" fill="#142f43">']

    def label(x,y,msg,size=17,weight=500,color="#142f43",mono=False):
        face=' font-family="ui-monospace, Menlo, monospace"' if mono else ""
        svg.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" '
                   f'fill="{color}"{face}>{escape(str(msg))}</text>')

    label(32,46,title,30,700)
    label(32,78,"Cues  /  16 lanes  /  greedy generation  /  independently checked routes",18,450,"#435e6a")
    for x,name in ((338,"Prompt"),(516,"Text so far"),(715,"Router rank"),(927,"Final text")):
        label(x,121,name,16,640,"#46606c")
    y0=mid-81
    svg.append(f'<rect x="32" y="{y0}" width="224" height="162" rx="12" fill="#12344d"/>')
    label(53,y0+34,f"GGUF  /  load {fetch}",16,570,"#b4dbda")
    label(53,y0+74,f"Expert {event['expert']}",29,710,"#ffffff")
    label(53,y0+103,f"Layer {event['layer']}",19,500,"#ffffff")
    label(53,y0+139,"48 KiB of weights",16,500,"#c6dbe4")
    svg.append(f'<path d="M256 {mid} H289 M289 159 V{159+(len(data)-1)*48}" stroke="#19786e" '
               'stroke-width="2.5" fill="none"/>')
    for j,(prompt,prefix,rank,full) in enumerate(data):
        y=159+48*j
        svg.append(f'<path d="M289 {y} H316" stroke="#19786e" stroke-width="2.5"/>')
        svg.append(f'<circle cx="316" cy="{y}" r="4" fill="#19786e"/>')
        svg.append(f'<path d="M338 {y-24} H1087" stroke="#d7dfdf"/>')
        label(338,y+6,prompt,19,560,mono=True)
        label(516,y+6,prefix,19,680,"#006960",True)
        label(715,y+6,"First" if rank==0 else "Second",18,490)
        label(927,y+6,full,19,560,mono=True)
    last=135+48*len(data)
    svg.append(f'<path d="M338 {last} H1087" stroke="#d7dfdf"/>')
    label(32,height-27,f"Batch {event['batch']} read {event['width']} adjacent experts. "
          "Only consumers of this expert are shown. Each retained its own state.",16,450,"#435e6a")
    return "\n".join([*svg,"</g>","</svg>"])+"\n"


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("record",type=Path)
    parser.add_argument("--fetch",required=True,type=int)
    parser.add_argument("--out",required=True,type=Path)
    args=parser.parse_args()
    content=draw(json.loads(args.record.read_text()),args.fetch)
    if args.out.exists():
        if args.out.read_text()!=content:
            raise ValueError("existing illustration differs")
    else:
        with args.out.open("x") as f:f.write(content)
    print(args.out)
