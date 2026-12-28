"""Roll up deterministic cache counts. Do not average cohort percentages."""
import argparse
from collections import Counter,defaultdict
import csv
from pathlib import Path


def report(folder):
    def key(r):return tuple(r[k] for k in ("model","agents","first","skew","slots"))
    with (folder/"waves.csv").open() as f:
        reference={key(r):r for r in csv.DictReader(f)}
    totals=defaultdict(Counter)
    with (folder/"retention.csv").open() as f:
        for r in csv.DictReader(f):
            old=reference[key(r)]
            if r["lru"]!=old["fanout"]:raise ValueError("baseline changed")
            group=(r["model"],int(r["agents"]),int(r["skew"]),int(r["slots"]))
            cell=totals[group]
            cell.update({k:int(r[k]) for k in ("lru","dispatch","ranks")})
            cell["floor"]+=int(old["offline"])
            cell["cohorts"]+=1
    maxima={"olmoe":16,"granite":12}
    names={"olmoe":"OLMoE","granite":"Granite"}
    def change(cell,method):
        return f"{(cell['lru']-cell[method])*100/cell['lru']:+.2f}%"

    primary=[(name,n,skew,64) for name,n in maxima.items() for skew in (0,1)]
    passes=sum(100*totals[k]["dispatch"]<=95*totals[k]["lru"] for k in primary)
    if not all(totals[k]["lru"] for k in primary):raise ValueError("missing main comparison")
    lines=["# Cache replacement on recorded routes","",
           "A positive percentage means fewer loads than shared LRU. The dispatch column counts each joint "
           "execution once. The rank column gives one vote per consumer. The floor can see the future and "
           "bypass the cache. All three online policies must install each miss. "
           "[Design](../../docs/retention.md) · [Per-cohort counts](retention.csv) · "
           "[Original wave counts](waves.csv)","",
           "## Primary comparison","",
           f"The dispatch counter achieved the 5% reduction threshold in **{passes} of 4** primary cells. "
           "These measurements count expert groups, with no model of execution time.",""]
    def table(keys):
        lines.extend(["| Model | Requests | Waves | Slots | Cohorts | LRU | Dispatch | Saving | Rank | Saving | Floor |",
                      "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"])
        for k in keys:
            name,n,skew,slots=k
            a=totals[k]
            waves="skewed" if skew else "aligned"
            lines.append(f"| {names[name]} | {n} | {waves} | {slots} | {a['cohorts']} | {a['lru']:,} | "
                         f"{a['dispatch']:,} | {change(a,'dispatch')} | {a['ranks']:,} | "
                         f"{change(a,'ranks')} | {a['floor']:,} |")
        lines.append("")
    table(primary)
    lines.extend(["## All settings","",
                  "The following rows include the four primary cells. The larger capacity covers a quarter "
                  "of each model’s expert groups. Each row pools all complete disjoint cohorts.",""])
    table(list(totals))
    return "\n".join(lines)


def aging(folder):
    def key(r):return tuple(r[k] for k in ("model","agents","first","skew","slots"))
    with (folder/"retention.csv").open() as f:
        base={key(r):r for r in csv.DictReader(f)}
    cells=defaultdict(Counter)
    with (folder/"aging.csv").open() as f:
        for r in csv.DictReader(f):
            old=base[key(r)]
            if old["lru"]!=r["lru"]:raise ValueError("different reference counts")
            k=r["model"],int(r["agents"]),int(r["skew"]),int(r["slots"])
            cell=cells[k]
            cell.update({c:int(r[c]) for c in ("lru","reverse","precise","both","mru",
                                               "clipped","erased","clipped16","erased16")})
            cell["dispatch"]+=int(old["dispatch"])
    primary=[(model,n,skew,64) for model,n in (("olmoe",16),("granite",12)) for skew in (0,1)]
    if not all(cells[k]["lru"] for k in primary):raise ValueError("missing primary cells")
    passes=sum(100*cells[k]["both"]<=95*cells[k]["lru"] for k in primary)
    names={"olmoe":"OLMoE","granite":"Granite"}
    lines=["# Does aging erase useful history?","",
           "This follow-up uses the [same route selections and capacity](RETENTION.md). "
           "An increment of 16 retains four extra binary digits of history when a counter is halved. "
           "Ties evict either the least recently used entry (LRU) or the most recently used (MRU). "
           "The plain MRU control uses no counters. [Test design](../../docs/retention.md) · "
           "[Raw counts](aging.csv)","",
           f"The combined policy met the 5% reduction threshold in **{passes} of 4** primary cells. "
           "All percentages compare pooled cold-start loads against shared LRU. Positive is better.","",
           "## Primary comparison","",
           "| Model | Lanes | Waves | LRU loads | +1 LRU | +16 LRU | +1 MRU | +16 MRU | Plain MRU |",
           "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for k in primary:
        model,n,skew,_=k
        c=cells[k]
        pct=[f"{100*(c['lru']-c[t])/c['lru']:+.2f}%" for t in ("dispatch","precise","reverse","both","mru")]
        lines.append(f"| {names[model]} | {n} | {'skewed' if skew else 'aligned'} | {c['lru']:,} | "
                     +" | ".join(pct)+" |")
    lines.extend(["","## What the counter lost","",
                  "An erasure is one nonzero key counter becoming zero during aging. A clip is one "
                  "increment that would exceed 255. The same key can be counted multiple times. "
                  "These events are independent of capacity and tie order on a fixed sequence. "
                  "Count each sequence at 64 slots only.","",
                  "| Model | Lanes | Waves | +1 erasures | +16 erasures | +1 clips | +16 clips |",
                  "| --- | ---: | --- | ---: | ---: | ---: | ---: |"])
    for (model,n,skew,slots),c in cells.items():
        if slots!=64:continue
        lines.append(f"| {names[model]} | {n} | {'skewed' if skew else 'aligned'} | "
                     f"{c['erased']:,} | {c['erased16']:,} | {c['clipped']:,} | {c['clipped16']:,} |")
    lines.extend(["","## Loads in all settings","",
                  "| Model | Lanes | Waves | Slots | LRU | +1 LRU | +16 LRU | +1 MRU | +16 MRU | Plain MRU | Combined saving |",
                  "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"])
    for (model,n,skew,slots),c in cells.items():
        counts=" | ".join(f"{c[k]:,}" for k in ("lru","dispatch","precise","reverse","both","mru"))
        saved=(c["lru"]-c["both"])*100/c["lru"]
        lines.append(f"| {names[model]} | {n} | {'skewed' if skew else 'aligned'} | {slots} | "
                     f"{counts} | {saved:+.2f}% |")
    return "\n".join(lines)+"\n"


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path,nargs="?",default=Path("results/trace"))
    p.add_argument("--diagnostic",action="store_true")
    a=p.parse_args()
    text=aging(a.folder) if a.diagnostic else report(a.folder)
    out=a.folder/("AGING.md" if a.diagnostic else "RETENTION.md")
    if out.exists():
        if out.read_text()!=text:raise ValueError("different report, use a fresh output")
    else:
        with out.open("x") as f:f.write(text)
    print(text,end="")
