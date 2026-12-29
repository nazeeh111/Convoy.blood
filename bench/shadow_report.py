"""Rebuild the paired, turn-conditioned comparison using exact counts."""
import argparse
import csv
from itertools import product
from pathlib import Path

from shadow import ROOT,POLICIES,SUMS,PEAKS,need

# Available histories, rows per history, rank outputs per history, widest row.
MODELS={"olmoe":(36,512,4096,8),"granite":(12,288,2304,8),"swatch":(128,21,282,8)}
ARRIVALS=("together","staggered")


def checked(path):
    cells={}
    with path.open() as f:
        for item in csv.DictReader(f):
            r={k:(v if k in ("source","policy","arrival") else None if k=="control_floor" and not v else int(v))
               for k,v in item.items()}
            tag,n,slots,arrival,p=(r[k] for k in ("source","agents","slots","arrival","policy"))
            key=(tag,n,slots,arrival,p)
            need(key not in cells,"duplicate shadow cell")
            need(all(r[k]>=0 for k in SUMS+PEAKS if k!="control_floor"),"negative count")
            size,depth,ranks,width=MODELS[tag]
            tasks=size//n*n
            need(r["cohorts"]==size//n and r["retirements"]==tasks*depth,"different cohorts or rows")
            need(r["destinations"]==tasks*ranks,"missing routed work")
            expected=6909 if tag=="swatch" else tasks*ranks
            need(r["uses"]==expected,"different private uses")
            need(r["turns"]+r["eviction_dispatches"]==r["dispatches"]+r["skips"] and
                 r["dispatches"]==r["loads"]+r["hits"] and
                 0<r["loads"]<=r["tag_misses"]<=r["turns"]<=expected and
                 r["shared_loads"]<=r["loads"],"visit accounting")
            need(0<r["max_visit_gap"]<=n and 0<r["max_row_age"]<=n*width,"unbounded service")
            need(r["tag_misses"]-r["loads"]==r["empty_insertions"]-r["late_loads"] and
                 r["empty_insertions"]<=r["skips"] and r["late_loads"]<=r["loads"],"unfunded reads")
            if p!="drain":need(r["eviction_dispatches"]==0,"unexpected victim work")
            if p=="eager":need(r["control_floor"] is None,"floor does not apply to eager releases")
            else:need(0<r["control_floor"]<=r["loads"],"bound violated")
            if p not in ("shadow","drain") or n==1:
                need(not any(r[k] for k in ("skips","empty_insertions","late_loads","max_control_lead")),
                     "late loading without a skipped visit")
            if p=="interleaved" or n==1:
                need(r["dispatches"]==expected and r["shared_loads"]==0,"sharing in negative control")
            if arrival=="together":need(r["idle"]==0,"unexpected idle gap")
            cells[key]=r
    expected={(tag,n,s,a,p) for tag,(size,*_) in MODELS.items()
              for n,s,a,p in product((1,2,4,8,min(size,16)),(1,4,8,32),ARRIVALS,POLICIES)}
    need(set(cells)==expected,"incomplete shadow comparison")
    need(any(r["late_loads"] for r in cells.values()),"missing control hits on unfilled tags")
    for (tag,n,s,a,p),r in cells.items():
        if p not in ("shadow","drain"):continue
        if p=="drain":need(r["loads"]==r["control_floor"],"failed to attain the lower bound")
        control=cells[tag,n,s,a,"interleaved"]
        for key in ("turns","tag_misses","idle","max_visit_gap","max_row_age","control_floor"):
            need(r[key]==control[key],"control mismatch at "+key)
        if n==1:
            eager=cells[tag,n,s,a,"eager"]
            need(all(eager[k]==r[k]==control[k] for k in SUMS+PEAKS if k!="control_floor"),"one-lane mismatch")
    return cells


def report(path):
    cells=checked(path)
    pairs={key[:-1]:(cells[key[:-1]+("interleaved",)],r,cells[key[:-1]+("eager",)])
           for key,r in cells.items() if key[-1]=="shadow"}
    def primary(key):
        tag,n,slots,_=key
        return tag!="swatch" and n==min(16,MODELS[tag][0]) and slots==8
    tests=[(b,r) for key,(b,r,e) in pairs.items() if primary(key)]
    need(len(tests)==4,"missing primary experiment")
    passed=sum(10*r["loads"]<=9*b["loads"] for b,r in tests)
    summary=f"The shadow policy saved at least 10% of logical loads in **{passed} of 4** primary cells. "
    summary+=("It qualified for a live test." if passed==4 else "It missed the requirement for a live test.")
    lines=[
        "# Preserving the control load budget","",summary,"",
        "An interleaved owner turns to a resident key first. Shadow preserves that order and lets other lanes "
        "use the same weights immediately. When their own turns arrive, it updates the control's cache metadata "
        "without recomputing finished work. Eager sharing releases completed rows immediately and can alter "
        "the next sequence of layer arrivals.","",
        "[Design and proof](../../docs/shadow.md) · [All 480 profiles](shadow.csv) · "
        "[Simulator](../../bench/shadow.py) · [Independent tests](../../tests/shadow.py)","",
        "## Maximum concurrent requests","",
        "The four primary comparisons are OLMoE and Granite with eight slots and both arrival patterns. "
        "Swatch adds multi-position prefill. Each value pools whole cohorts. The savings column compares "
        "shadow with interleaving. The late column counts real loads on hits to an empty control tag.","",
        "| Source | Lanes | Arrival | Slots | Private loads | Shadow loads | Saved | Eager loads | Skipped turns | Late |",
        "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for (tag,n,slots,a),(b,r,e) in sorted(pairs.items()):
        if n!=min(16,MODELS[tag][0]):continue
        lines.append(f"| {tag} | {n} | {a} | {slots} | {b['loads']:,} | {r['loads']:,} | "
                     f"{1-r['loads']/b['loads']:.1%} | {e['loads']:,} | {r['skips']:,} | {r['late_loads']:,} |")
    high=[v for k,v in pairs.items() if k[1]>1]
    wins=sum(r["loads"]<b["loads"] for b,r,e in high)
    losses=sum(r["loads"]>e["loads"] for b,r,e in high)
    eager=sum(e["loads"]>b["loads"] for b,r,e in high)
    lines.extend(["","## When preserving order costs work","",
        f"Across the {len(high)} multi-lane comparisons, shadow reduced loads relative to interleaving in "
        f"{wins} and tied in {len(high)-wins}. Shadow needed more loads than eager sharing in {losses}. "
        f"Eager sharing exceeded interleaving in {eager}. The one-lane checks agree exactly.","",
        "Every shadow turn still pays for scheduling, even if the key has already been applied. The maximum "
        "number of turns from row admission to release was "
        f"{max(r['max_row_age'] for _,r,_ in high)} for shadow and "
        f"{max(e['max_row_age'] for _,_,e in high)} for eager sharing. An owner turn can consist of a "
        "metadata update, a cache hit or a full expert transfer. Turn counts do not predict latency.","",
        "The prefix guarantee compares policies with the same admitted rows and the same control decisions. "
        "The replay checks this reference by reference. Independent live runs need not share arrival timing. "
        "These measurements count logical expert groups, not physical device operations.",""])
    lines.extend(["## Extra test of eviction-time service","",
        "On the same private turns, the drain policy completed waiting work just before replacing a loaded "
        "slot. Its load count equaled the [independent lower bound](../../docs/shadow-windows.md) in every "
        "cohort. The bound fixes admissions, tag lifetimes and private deadlines. The eager policy changes "
        "these conditions. The original decision above uses plain shadow only.","",
        "| Source | Lanes | Arrival | Slots | Shadow | Minimum | Saved by draining | Eviction dispatches |",
        "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |"])
    for (tag,n,slots,a),(_,r,_) in sorted(pairs.items()):
        if n!=min(16,MODELS[tag][0]) or slots not in (4,8):continue
        d=cells[tag,n,slots,a,"drain"]
        lines.append(f"| {tag} | {n} | {a} | {slots} | {r['loads']:,} | {d['control_floor']:,} | "
                     f"{r['loads']-d['loads']:,} | {d['eviction_dispatches']:,} |")
    improved=sum(r["loads"]>r["control_floor"] for _,r,_ in high)
    lines.extend(["",f"Draining reduced loads in {improved} of {len(high)} multi-lane cells. "
        "An eviction dispatch can retire several pending uses. It may also move work that would otherwise "
        "have hit a later loaded tag. The bound column is blank for eager sharing.",""])
    return "\n".join(lines)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path,nargs="?",default=ROOT/"results/trace")
    a=p.parse_args()
    target=a.folder/"SHADOW.md"
    value=report(a.folder/"shadow.csv")
    if target.is_symlink():raise ValueError("refuse linked output")
    if target.exists():
        need(target.read_text()==value,"report differs")
    else:
        with target.open("x") as f:f.write(value)
    print(value)
