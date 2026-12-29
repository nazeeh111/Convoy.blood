"""Check a two-sided bound for covered speculation, with or without a compiler."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from branch_oracle import exact,extract,relaxed
from measure import guard
from shakespeare import ROOT,need
from verification import load,render,write
from verification_budget import RULES,simulate

SCALE=256
ROUNDS=384
OBJECTIVES=("loads","ranges")
COUNTS=(4,8,16)
BITS=tuple(tuple(i for i in range(8) if mask>>i&1) for mask in range(256))
EMPTY=(0,0,0)


def intervals(mask):
    """Independent leftmost cut of a contiguous run, at most four keys."""
    count=0
    while mask:
        left=(mask&-mask).bit_length()-1
        for j in range(left,left+4):
            if not mask>>j&1:break
            mask^=1<<j
        count+=1
    return count


COST={"loads":tuple(m.bit_count() for m in range(256)),
      "ranges":tuple(map(intervals,range(256)))}


@dataclass(frozen=True)
class Frame:
    # Each edge has (start, end, mandatory masks, all retained masks).
    lanes:list
    possible:list


def jumps(path,j):
    if j==len(path):
        yield j,j,EMPTY,EMPTY
    else:
        for advance,mask in enumerate(path[j].prefix,1):
            yield j,j+advance,path[j].base,mask


def prepare(paths):
    """Keep all the starts from the previous relaxed reachability proof."""
    length=len(paths[0])
    need(all(len(p)==length for p in paths),"unequal continuation lengths")
    frames=[]
    def visit(wave,starts,ends):
        need(wave==len(frames),"wave order")
        edges=[[e for j in sorted(now) for e in jumps(path,j) if e[1] in nxt]
               for path,now,nxt in zip(paths,starts,ends,strict=True)]
        possible=[]
        for l in range(3):
            unions={0}
            for line,now in zip(paths,starts,strict=True):
                roots={line[j].base[l] if j<length else 0 for j in now}
                unions={x|y for x in unions for y in roots}
            possible.append(sorted(unions))
        frames.append(Frame(edges,possible))
    lower=relaxed(paths,visit)
    return frames,lower


def flatten(masks):
    return masks[0]+(masks[1]<<8)+(masks[2]<<16)


def prices_for(optimizer,frames,objective,rounds=ROUNDS):
    cost=COST[objective]
    words=[len(frames[0].lanes),len(frames),rounds]
    for frame in frames:
        for entries in frame.lanes:
            words.append(len(entries))
            for j,end,m,r in entries:words.extend((j,end,flatten(m),flatten(r)))
        for options in frame.possible:
            words.append(len(options))
            for y in options:words.extend((y,cost[y]))
    cmd=subprocess.run([optimizer],input=" ".join(map(str,words)),text=True,
                       capture_output=True,check=True,timeout=300)
    score,index,*prices=map(int,cmd.stdout.split())
    need(0<=index<=rounds,"invalid search step")
    return dict(scaled_lower=score,iteration=index,prices=prices)


def evaluate(frames,objective,prices):
    """Verify forward distances and all quantized prices using integer arithmetic."""
    n=len(frames[0].lanes)
    need(len(prices)==len(frames)*(n+1)*24 and
         all(type(p) is int and 0<=p<65536 for p in prices),"malformed certificate")
    paths=[{0:0} for _ in range(n)]
    cost=COST[objective]
    subtotal=0
    for wave,frame in enumerate(frames):
        start=wave*(n+1)*24
        # p is lane-major, then layer, then expert. q follows the n lanes.
        p=[prices[j:j+24] for j in range(start,start+n*24,24)]
        q=prices[start+24*n:start+24*(n+1)]
        for i,edges in enumerate(frame.lanes):
            result={}
            for a,b,must,need_all in edges:
                if a not in paths[i]:continue
                value=paths[i][a]
                for l in range(3):
                    value+=sum(p[i][8*l+k] for k in BITS[need_all[l]])
                    value-=sum(q[8*l+k] for k in BITS[must[l]])
                if b not in result or value<result[b]:result[b]=value
            paths[i]=result
        adjusted=[value-sum(charges[k] for charges in p) for k,value in enumerate(q)]
        for l,unions in enumerate(frame.possible):
            subtotal+=min(SCALE*cost[mask]+sum(adjusted[8*l+k] for k in BITS[mask]) for mask in unions)
    return subtotal+sum(d[len(frames)] for d in paths)


def normalize(line,choices):
    """Reconstruct all required and mandatory keys from integer advances."""
    need(len(choices)==len(line),"wrong horizon")
    j=0
    rows=[]
    for size in choices:
        need(type(size) is int,"noninteger advance")
        if j==len(line):
            need(size==0,"advance after termination")
            rows.append((EMPTY,EMPTY))
        else:
            need(1<=size<=len(line[j].prefix),"incorrect guess or skipped wave")
            rows.append((line[j].base,line[j].prefix[size-1]))
            j+=size
    need(j==len(line),"incomplete schedule")
    return rows


def union(rows,omit=None):
    pairs=[]
    for w in range(len(rows[0])):
        mandatory=[0,0,0]
        retained=[0,0,0]
        for i,line in enumerate(rows):
            if i==omit:continue
            base,all_keys=line[w]
            for l in range(3):
                mandatory[l]|=base[l]
                retained[l]|=all_keys[l]
        pairs.append((mandatory,retained))
    return pairs


def score(paths,advances,objective):
    """Directly check every wave. Costs of the layers are additive."""
    rows=[normalize(p,steps) for p,steps in zip(paths,advances,strict=True)]
    total=0
    for base,needed in union(rows):
        need(base==needed,"a retained position requires an unavailable expert")
        total+=sum(COST[objective][m] for m in base)
    return total


def polish(paths,seed,objective):
    """A feasible offline schedule. Never present this as a causal rule."""
    plan=[steps.copy() for steps in seed]
    rows=[normalize(line,steps) for line,steps in zip(paths,plan,strict=True)]
    cost=COST[objective]
    current=score(paths,plan,objective)
    for turn in range(4):
        changed=False
        for lane in (range(len(paths)) if turn%2==0 else reversed(range(len(paths)))):
            line=paths[lane]
            peers=union(rows,lane)
            state={0:(0,())}
            for other,required in peers:
                following={}
                for j,(spent,route) in state.items():
                    for a,b,must,needed in jumps(line,j):
                        batch=[x|y for x,y in zip(must,other,strict=True)]
                        if any((needed[l]|required[l])&~batch[l] for l in range(3)):continue
                        option=(spent+sum(cost[mask] for mask in batch),route+(b-a,))
                        if b not in following or option<following[b]:following[b]=option
                state=following
            best,path=state[len(line)]
            need(best<=current,"lost feasible schedule")
            if best<current:
                plan[lane]=list(path)
                rows[lane]=normalize(line,plan[lane])
                current=best
                changed=True
        if not changed:break
    need(score(paths,plan,objective)==current,"incorrect search result")
    return plan


def candidates(group):
    choices={}
    for name in RULES:
        lines=[[0]*len(x["steps"]) for x in group]
        head=[0]*len(group)
        def observe(i,j,spent,answers):
            lines[i][head[i]]=len(answers)
            head[i]+=1
        scores,_=simulate(group,name,observe)
        choices[name]=(lines,scores)
    return choices


def measured(folder):
    meta,data=load(folder)
    need(len(data)==64 and all(not meta["checks"][k] for k in
         ("canonical_mismatches","prefix_mismatches","retained_mismatches")),"failed branch parity")
    return meta,data


def build(folder,tool):
    meta,rows=measured(folder)
    pairs=[]
    for n in COUNTS:
        for j in range(0,len(rows),n):
            group=rows[j:j+n]
            paths=extract(group)
            frames,_=prepare(paths)
            seen=candidates(group)
            for metric in OBJECTIVES:
                rule=min(RULES,key=lambda name:seen[name][1][metric])
                best=polish(paths,seen[rule][0],metric)
                values=prices_for(tool,frames,metric)
                pairs.append(dict(agents=n,start=j,metric=metric,advances=best,**values))
            print("certificate",n,"agents",j,"to",j+n-1,flush=True)
    return dict(scale=SCALE,rounds=ROUNDS,target=meta["model"],branches=meta["routes"],groups=pairs)


def validate(folder,doc):
    meta,rows=measured(folder)
    need(doc["scale"]==SCALE and doc["rounds"]==ROUNDS and doc["target"]==meta["model"] and
         doc["branches"]==meta["routes"],"different branch data")
    it=iter(doc["groups"])
    details=[]
    overall=[]
    for n in COUNTS:
        base=len(details)
        for j in range(0,len(rows),n):
            group=rows[j:j+n]
            paths=extract(group)
            frames,prior=prepare(paths)
            choices=candidates(group)
            optima=exact(paths)[0] if n<=4 else None
            for metric in OBJECTIVES:
                r=next(it)
                need((r["agents"],r["start"],r["metric"])==(n,j,metric),"changed cohort or objective")
                need(type(r["iteration"]) is int and 0<=r["iteration"]<=ROUNDS,"invalid round")
                raw=evaluate(frames,metric,r["prices"])
                need(type(r["scaled_lower"]) is int and r["scaled_lower"]==raw,"invalid adjusted objective")
                lower=(raw+SCALE-1)//SCALE
                upper=score(paths,r["advances"],metric)
                old=getattr(prior,metric)
                comparison={key:choices[key][1][metric] for key in RULES}
                for key in RULES:
                    need(score(paths,choices[key][0],metric)==comparison[key],"control path differs")
                need(old<=lower<=upper<=min(comparison.values()),"invalid cost interval")
                optimum=None if optima is None else getattr(optima,metric)
                if optimum is not None:need(lower<=optimum<=upper,"missed known optimum")
                details.append(dict(agents=n,first=j,metric=metric,relaxed=old,lower=lower,upper=upper,
                                    optimum=optimum,best_group_policy=min(comparison.values()),
                                    **comparison))
        for metric in OBJECTIVES:
            batch=[x for x in details[base:] if x["metric"]==metric]
            def total(k):return sum(x[k] for x in batch)
            start=total("greedy")
            lower,upper=total("lower"),total("upper")
            overall.append(dict(agents=n,metric=metric,greedy=start,relaxed=total("relaxed"),
                                lower=lower,upper=upper,exact=total("optimum") if n<=4 else None,
                                best_fixed=min(map(total,RULES)),best_by_group=total("best_group_policy"),
                                least_saving=1-upper/start,most_saving=1-lower/start,
                                closed_groups=sum(x["lower"]==x["upper"] for x in batch)))
    need(next(it,None) is None,"extra certificate")
    return overall,details


def report(overall):
    lines=["# How much room is left for an ideal verifier?","",
        "This is an offline optimization with full knowledge of the correct target decisions. "
        "Every retained input must fit that wave's mandatory expert union in every layer. "
        "The lower end of each savings interval comes from complete feasible schedules. The upper "
        "end comes from a price certificate. No online algorithm is assumed to know which guesses "
        "will succeed.","",
        "[Derivation](../../docs/path-bounds.md) · [Certificate](prices.json) · [Totals](paths.csv) · "
        "[Every group](path-groups.csv) · [Original replay](BUDGET.md)","",
        "| Agents | Objective | Greedy | Old floor | New floor | Feasible cost | Exact | Best fixed rule | Savings interval |",
        "| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for r in overall:
        cells=[str(r["agents"]),r["metric"]]+[f"{r[k]:,}" if r[k] is not None else "—" for k in (
            "greedy","relaxed","lower","upper","exact","best_fixed")]
        lines.append("| "+" | ".join(cells)+f" | {r['least_saving']:.2%} to {r['most_saving']:.2%} |")
    lines.extend(["","The exact four-agent search is a cross-check. Its answer must lie inside the independently "
        "computed interval for each group. At eight and 16 agents the larger search leaves uncertainty. "
        "The fixed rule column takes the best of the same five rules in the [work study](BUDGET.md) "
        "over all groups for that count and objective. A feasible schedule may use a different initial "
        "rule in each group before improving one request at a time.","",
        "Minimize logical loads and ranges separately. One schedule need not attain both minima. "
        "The measured drafts, original cohort order, no-idling rule and lack of cache retention limit "
        "the result. No claim about physical reads or throughput follows.",""])
    return "\n".join(lines)


def outputs(folder):
    cert=folder/"prices.json"
    need(cert.is_file() and not cert.is_symlink() and cert.stat().st_size<2<<20,"unexpected certificate")
    overall,groups=validate(folder,json.loads(cert.read_text()))
    return {"PATHS.md":report(overall),"paths.csv":render(overall),"path-groups.csv":render(groups)}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--search",action="store_true",help="compile the optional price search and write results")
    p.add_argument("--cxx",default=os.environ.get("CXX","c++"))
    p.add_argument("--reserve-gib",type=int,default=40)
    p.add_argument("--min-free-percent",type=int,default=16 if sys.platform=="darwin" else 0)
    a=p.parse_args()
    if a.search:
        if a.reserve_gib<1 or not 0<=a.min_free_percent<=100 or (sys.platform!="darwin" and a.min_free_percent):
            p.error("invalid resource limits")
        need(a.folder.is_dir() and not a.folder.is_symlink(),"choose the existing branch directory")
        for dest in (a.folder,Path(tempfile.gettempdir())):
            guard(dest,a.reserve_gib,a.min_free_percent)
        with tempfile.TemporaryDirectory(prefix="convoy-path-") as d:
            tool=Path(d)/"search"
            subprocess.run([a.cxx,"-std=c++17","-O2","-Wall","-Wextra","-Werror",
                            ROOT/"bench/price_search.cpp","-o",tool],env=dict(os.environ,TMPDIR=d),
                           timeout=300,check=True)
            data=build(a.folder,tool)
        need(not Path(d).exists(),"search cleanup failed")
        write(a.folder/"prices.json",json.dumps(data,separators=(",",":"))+"\n")
    for name,text in outputs(a.folder).items():
        if a.search:write(a.folder/name,text)
        else:need((a.folder/name).read_text()==text,"different path report")
        print(name,len(text))


if __name__=="__main__":main()
