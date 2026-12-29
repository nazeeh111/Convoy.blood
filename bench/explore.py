"""Assemble a single offline page from the published CPU and sensitivity CSVs."""
from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
PROFILES={"guarded":"Cues · F32 generation","q4":"Cues · Q4_0 generation","chat":"Cues · F32 chat",
          "swatch":"Swatch · Single key","grouped":"Swatch · Grouped","neon":"Swatch · Grouped NEON"}
HISTORY={"swatch":"convoy","grouped":"span4","neon":"grouped-neon"}
MODES={"server":("convoy","interleaved","llama-server","ollama"),
       "engine":("convoy","interleaved","llama-batch")}


def display_modes(scope,candidate):
    # Keys are the controls displayed in the viewer. Values are raw arm names.
    modes={"convoy":candidate}
    if candidate=="grouped-neon":
        modes.update(ggml="grouped",interleaved="interleaved-neon",single="single-neon")
    elif candidate=="span4":modes["single"]="convoy"
    modes.update({m:m for m in MODES[scope] if m not in modes})
    return modes


def read(folder,profile=None):
    history=profile in HISTORY
    candidate=HISTORY.get(profile,"convoy")
    tables={}
    for scope in MODES:
        names=display_modes(scope,candidate)
        reverse={v:k for k,v in names.items()}
        cells={m:[] for m in names}
        with (folder/(scope+".csv")).open() as f:
            for r in csv.DictReader(f):
                n=int(r["agents"])
                samples=int(r["completed"])
                if r["mode"] not in reverse:continue
                key=reverse[r["mode"]]
                if n!=len(cells[key])+1 or samples!=(128 if history else 96) or int(r["trials"])!=4:
                    raise ValueError("incomplete or misordered cells")
                cell={k:float(r[k]) for k in ("tasks_per_hour","p95_ms","p95_first_ms","peak_mib",
                                      "device_read_ops_per_token","process_disk_bytes_per_token")}
                if not all(math.isfinite(v) and v>=0 for v in cell.values()):
                    raise ValueError("invalid cell")
                cell["tuning"]=r["tuning"]
                tokens=int(r["accepted_tokens"])
                if tokens!=(768 if history else 400):raise ValueError("unexpected work")
                if r["fetches"]:
                    cell["loads"]=int(r["fetches"])/tokens
                    cell["shared"]=int(r["shared_decode_reads"])
                    cell["decode"]=int(r["decode_misses"])
                if "cached_prompt_tokens" in r:
                    cell["cached"]=int(r["cached_prompt_tokens"])
                    cell["prompts"]=int(r["prompt_tokens"])
                if r.get("tile_fraction"):
                    cell["tile_percent"]=100*float(r["tile_fraction"])
                cells[key].append(cell)
        if not all(len(v)==16 for v in cells.values()):raise ValueError("missing lane count")
        tables[scope]=cells

    if history:
        block_ranges(folder,tables,candidate)
        return tables
    seen=set()
    with (folder/"sensitivity.csv").open() as f:
        for r in csv.DictReader(f):
            scope,mode,i=r["scope"],r["control"],int(r["agents"])-1
            if (scope,mode,i) in seen or mode=="convoy" or i not in range(16):
                raise ValueError("unexpected sensitivity cell")
            seen.add((scope,mode,i))
            row=tables[scope][mode][i]
            trial=tables[scope]["convoy"][i]
            for metric,stem,field,direction in (("tasks_per_hour","rate","task_rate_change",1),
                                                ("p95_ms","p95","p95_change",-1)):
                change=trial[metric]/row[metric]-1
                if not math.isclose(change,float(r[field]),abs_tol=1e-11):raise ValueError("relative metric drift")
                lo,hi=sorted(direction*float(r[f"{key}_{stem}_change_without_one"]) for key in ("min","max"))
                row[stem]=[lo,hi]
            row["wins"]=int(r["faster_pairs"])
    if len(seen)!=80:raise ValueError("missing sensitivity cells")
    return tables


def block_ranges(folder,tables,candidate):
    """Pool each omission over 96 request latencies and three elapsed times."""
    samples={}
    compact=candidate=="grouped-neon"
    files=[folder/f"block{i}.jsonl" for i in range(1,5)] if compact else [folder/"trials.jsonl"]
    for path in files:
        with path.open() as f:
            for line in f:
                r=json.loads(line)
                key=r["scope"],r["arm"],r["agents"],r["repeat"]
                if key in samples:raise ValueError("duplicate block")
                samples[key]=r["stats"]["elapsed_ns"],[s[-1] if compact else s["elapsed_ns"] for s in r["samples"]]
    for scope,arms in tables.items():
        modes=display_modes(scope,candidate)
        for count in range(1,17):
            def trials(name):return [samples[scope,modes[name],count,j] for j in range(4)]
            def reduced(trial,excluded):
                keep=[item for j,item in enumerate(trial) if j!=excluded]
                latencies=sorted(t for _,values in keep for t in values)
                if len(latencies)!=96:raise ValueError("wrong block size")
                return sum(d for d,_ in keep),latencies[91]
            selected=trials("convoy")
            for name,series in arms.items():
                if name=="convoy":continue
                control=trials(name)
                cell=series[count-1]
                cell["wins"]=sum(x[0]<y[0] for x,y in zip(selected,control,strict=True))
                rate,p95=[],[]
                for i in range(4):
                    a,x=reduced(selected,i)
                    b,y=reduced(control,i)
                    rate.append(b/a-1)
                    p95.append(1-x/y)
                cell["rate"]=[min(rate),max(rate)]
                cell["p95"]=[min(p95),max(p95)]


def render(results=ROOT/"results",profiles=None):
    profiles=PROFILES if profiles is None else profiles
    data={}
    for name,title in profiles.items():
        path="runtime" if name=="neon" else "swatch/performance" if name in HISTORY else name
        data[name]=dict(title=title,history=name in HISTORY,**read(results/path,name))
    packed=json.dumps(data,separators=(",",":"),ensure_ascii=True,allow_nan=False)
    packed=packed.replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026")
    page=Path(__file__).with_name("explore.html").read_text()
    if page.count("{{TABLES}}")!=1:raise ValueError("missing insertion point")
    return page.replace("{{TABLES}}",packed)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,default=ROOT/"build/convoy-results.html")
    parser.add_argument("--check",action="store_true")
    a=parser.parse_args()
    page=render()
    if a.check or a.out.exists():
        if a.out.read_text()!=page:raise ValueError("different content, use a new output")
    else:
        a.out.parent.mkdir(exist_ok=True,parents=True)
        with a.out.open("x") as f:f.write(page)
    count=sum(16*len(display_modes(s,HISTORY.get(p,"convoy"))) for p in PROFILES for s in MODES)
    print("verified",count,"displayed cells in",a.out.name)
