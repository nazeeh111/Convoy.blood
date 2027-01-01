"""Find the exact memory threshold for a recorded pair and export a private offline map.

The two requests can interleave freely. No prompt, token, expert index,
model label or local path goes into the page. No model weights are read.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import stat

import audit_log
import cache_bound
from cache_bound import require
import lifetime
import selection_input

ROOT = Path(__file__).resolve().parents[1]
MAX_CELLS = 250000


def forward(left,right,order,max_lead=None):
    """Minimum slot budget to reach each progress state, starting from zero.

    Masks record which of the two current rows have had the opportunity
    to use a transient slot. After a row advances its own bit is cleared.
    """
    labels={}
    a,b=[lifetime.stages(lifetime.index(lane,labels)) for lane in (left,right)]
    m,n=len(left),len(right)
    xa,xb=a[-1][0],b[-1][0]
    inf=len(labels)+1
    worth=[]
    next_row=[[inf]*3 for _ in a]
    next_row[0][0]=0
    for j,(before_b,future_b,y,unique_b) in enumerate(b):
        row=next_row
        next_row=[[inf]*3 for _ in a]
        for i,(before_a,future_a,x,unique_a) in enumerate(a):
            cost=min(row[i])
            if cost==inf:
                require(max_lead is not None,"unreachable with all observed experts")
                worth.append(-1)
                continue
            go_x=i<m and (max_lead is None or j==n or abs(i+1-j)<=max_lead)
            go_y=j<n and (max_lead is None or i==m or abs(j+1-i)<=max_lead)
            worth.append(cost)
            if i==m and j==n:
                continue
            future=future_a|future_b
            required=(before_a|before_b)&future
            tx=(required|x&future).bit_count()
            ty=(required|y&future).bit_count()
            free=max(required.bit_count()+1,cost)
            if go_x:
                row[i+1][2]=min(row[i+1][2],max(free,tx))
            if go_y:
                next_row[i][1]=min(next_row[i][1],max(free,ty))
            if unique_a&unique_b:
                continue
            for state,here in enumerate(row[i]):
                if go_x and (state==1 or not unique_a&~xb):
                    idx=state&2
                    row[i+1][idx]=min(row[i+1][idx],max(here,tx))
                if go_y and (state==2 or not unique_b&~xa):
                    idx=state&1
                    next_row[i][idx]=min(next_row[i][idx],max(here,ty))

    i=j=0
    peak=[]
    for step in order:
        p,f,x,_=a[i]
        q,g,y,_=b[j]
        keys=x if step.lower()=="a" else y
        boundary=((p|q|keys)&(f|g)).bit_count()
        transient=((p|q)&(f|g)).bit_count()+int(step.isupper())
        peak.append(max(boundary,transient))
        i+=int(step.lower()=="a")
        j+=int(step.lower()=="b")
    require(max(peak)==worth[-1] and (i,j)==(m,n),"row order disagrees with forward search")
    return worth,peak


def build(lanes,pair=(1,2),slot_bytes=None,max_lead=None):
    require(len(lanes)==2 and all(lanes),"need two nonempty requests")
    require(len(pair)==2 and all(type(i) is int and i>0 for i in pair) and pair[0]!=pair[1], "invalid pair")
    m,n=map(len,lanes)
    require((m+1)*(n+1)<=MAX_CELLS,"choose shorter requests for a map of at most 250,000 cells")
    distinct=len(set(k for lane in lanes for row in lane for k in row))
    require(sum(len(r) for lane in lanes for r in lane)<=1<<18 and
            (m+n+4)*(48+distinct//7)<12<<20, "pair exceeds the map work budget")
    slots,gap,word=lifetime.balanced(*lanes,max_lead)
    values,peak=forward(*lanes,word,max_lead)
    require(values[-1]==slots==lifetime.replay(*lanes,word),"slot witness failed")
    aligned=cache_bound.peak_live(cache_bound.aligned(lanes,2))
    require(slots<=aligned<=distinct,"invalid memory limits")
    return dict(schema=1,pair=list(pair),width=m+1,height=n+1,minimum=slots,
                aligned=aligned,distinct=distinct,slot_bytes=slot_bytes,
                steps=word,needed=peak,grid=values,lead=gap,max_lead=max_lead)


def source(args):
    if args.selections:
        samples,shape=selection_input.load(args.selections,args.chunk or 64)
    elif args.archive:
        import trace_inputs
        samples,depth,experts=trace_inputs.traces(args.trace_dir or ROOT/".local/traces",args.archive,4)
        shape=dict(experts=experts,layers=depth)
    else:
        from policy_model import PromptTrace
        from read_audit import prefill_rows
        rows,shape,batch=(audit_log.load(args.audit_log,args.experts) if args.audit_log
                          else audit_log.capacity(ROOT))
        samples=[PromptTrace(q["routes"],q["layers"],shape["top_k"],
                             prefill_rows(q["prompt_eval_count"],batch,shape["layers"])) for q in rows]
    require(all(1<=i<=len(samples) for i in args.pair) and args.pair[0]!=args.pair[1],
            "select two different recorded requests by their one-based positions")
    lanes=[]
    for request in args.pair:
        task=samples[request-1]
        start=task.prefill if args.decode_only else 0
        rows=[tuple(layer*shape["experts"]+k for k in dict.fromkeys(row)) for layer,row in
              zip(task.levels[start:],task.routes[start:],strict=True)]
        lanes.append(rows)
    stride=args.slot_bytes
    if not (args.selections or args.archive or args.audit_log):
        metrics=json.loads((ROOT/"results/capacity/first-metrics.json").read_text())
        stride=metrics["cache_bytes"]//8
        require(stride==6119424,"public slot size changed")
    return build(lanes,args.pair,stride,args.max_lead)


def render(doc):
    raw=json.dumps(doc,allow_nan=False,separators=(",",":"))
    require("<" not in raw and ">" not in raw,"unsafe map payload")
    template=Path(__file__).with_name("slot_view.html").read_text()
    require(template.count("__PAIR_DATA__")==1,"invalid page template")
    return template.replace("__PAIR_DATA__",raw).encode()


def save(path,data):
    # Exclusive create. Confirm the same inode and contents on the open
    # descriptor, without reopening a filename another process may change.
    fd=os.open(path,os.O_RDWR|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"w+b") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(fd)
        stream.seek(0)
        st=os.fstat(fd)
        require(stream.read()==data and os.path.samestat(path.lstat(),st)
                and stat.S_ISREG(st.st_mode) and st.st_nlink==1,"page changed during save")


def summary(doc):
    m,n=doc["width"],doc["height"]
    k=doc["minimum"]
    full=m+n-2
    before=max(i%m+i//m for i,v in enumerate(doc["grid"]) if 0<=v<k)
    stride=doc["slot_bytes"]
    size=f" ({k*stride/(1<<20):,.1f} MiB of expert buffers)" if stride else ""
    units="slot" if k==1 else "slots"
    constraint=f" (limit {doc['max_lead']})" if doc['max_lead'] is not None else ""
    return [f"Requests {doc['pair'][0]} and {doc['pair'][1]} · {full:,} rows · {doc['distinct']:,} distinct experts across layers",
            f"Minimum to avoid reloads · {k:,} {units}{size}. Row alignment requires {doc['aligned']:,}.",
            f"Smallest maximum lead at that capacity · {doc['lead']:,} completed rows{constraint}.",
            f"With {k-1:,} slots, at most {before:,} of {full:,} rows can finish while retaining all future uses.",
            "Verified an offline slot assignment. Live service can require more space."]


def main():
    p=argparse.ArgumentParser(prog="./convoy map",description=__doc__)
    src=p.add_mutually_exclusive_group()
    src.add_argument("--selections",type=Path,help="anonymous JSON Lines, or - for stdin")
    src.add_argument("--audit-log",type=Path,help="Convoy engine audit, or - for stdin. Requires --experts")
    src.add_argument("--archive",choices=("olmoe","granite"),help="pinned local prompt and first four decoder inputs")
    p.add_argument("--trace-dir",type=Path)
    p.add_argument("--chunk",type=int,help="prompt positions per chunk for --selections, defaults to 64")
    p.add_argument("--experts",type=int,help="expert count per layer for --audit-log")
    p.add_argument("--pair",nargs=2,type=int,default=[1,2],metavar=("A","B"),help="one-based request numbers")
    p.add_argument("--max-lead",type=int,help="bound the lead in row releases until the first completion")
    p.add_argument("--decode-only",action="store_true",help="omit prompt rows")
    p.add_argument("--slot-bytes",type=int,help="known bytes per complete expert slot for external inputs")
    p.add_argument("--out",type=Path,help="write a new self-contained offline HTML page")
    args=p.parse_args()
    if bool(args.audit_log)!=(args.experts is not None):
        p.error("use --audit-log and --experts together")
    if args.chunk is not None and (not args.selections or not 1<=args.chunk<=64 or args.decode_only):
        p.error("use --chunk 1 to 64 with --selections and prompt rows")
    if args.max_lead is not None and not 1<=args.max_lead<=MAX_CELLS:
        p.error("choose a positive maximum lead up to 250,000 rows")
    if args.trace_dir and not args.archive:
        p.error("use --trace-dir with --archive")
    if args.slot_bytes is not None and (not 1<=args.slot_bytes<=1<<40 or not (
            args.selections or args.audit_log or args.archive)):
        p.error("supply a valid slot size only for an external input")
    if args.out and (args.out.suffix.lower()!=".html" or args.out.exists() or args.out.is_symlink()
                     or not args.out.parent.is_dir()):
        p.error("choose a new .html file in an existing directory")
    try:
        doc=source(args)
        if args.out:
            save(args.out,render(doc))
    except OSError:
        p.error("could not access the source or create a new private map")
    except ValueError as exc:
        p.error(str(exc))
    print(*summary(doc),sep="\n")
    if args.out:
        print("Saved the private interactive page. Keep workload maps local.")
    else:
        print("Add --out budget.html to inspect each budget and row transition.")


if __name__=="__main__":
    main()
