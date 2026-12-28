"""Assemble a single offline page from the published CPU and sensitivity CSVs."""
from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
PROFILES={"guarded":"Generation · F32","q4":"Generation · Q4_0 experts","chat":"Chat · F32"}
MODES={"server":("convoy","interleaved","llama-server","ollama"),
       "engine":("convoy","interleaved","llama-batch")}


def read(folder):
    tables={}
    for scope,modes in MODES.items():
        cells={m:[] for m in modes}
        with (folder/(scope+".csv")).open() as f:
            for r in csv.DictReader(f):
                n=int(r["agents"])
                samples=int(r["completed"])
                key=r["mode"]
                if n!=len(cells[key])+1 or samples!=96 or int(r["trials"])!=4:
                    raise ValueError("incomplete or misordered cells")
                cell={k:float(r[k]) for k in ("tasks_per_hour","p95_ms","p95_first_ms","peak_mib",
                                      "device_read_ops_per_token","process_disk_bytes_per_token")}
                if not all(math.isfinite(v) and v>=0 for v in cell.values()):
                    raise ValueError("invalid cell")
                cell["tuning"]=r["tuning"]
                tokens=int(r["accepted_tokens"])
                if tokens!=400:raise ValueError("unexpected work")
                if r["fetches"]:
                    cell["loads"]=int(r["fetches"])/tokens
                    cell["shared"]=int(r["shared_decode_reads"])
                    cell["decode"]=int(r["decode_misses"])
                if "cached_prompt_tokens" in r:
                    cell["cached"]=int(r["cached_prompt_tokens"])
                    cell["prompts"]=int(r["prompt_tokens"])
                cells[key].append(cell)
        if not all(len(v)==16 for v in cells.values()):raise ValueError("missing lane count")
        tables[scope]=cells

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


def render(results=ROOT/"results",profiles=None):
    profiles=PROFILES if profiles is None else profiles
    data={name:dict(title=title,**read(results/name)) for name,title in profiles.items()}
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
    print("verified",len(PROFILES)*112,"matched cells in",a.out.name)
