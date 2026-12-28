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


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path,nargs="?",default=Path("results/trace"))
    a=p.parse_args()
    text=report(a.folder)
    out=a.folder/"RETENTION.md"
    if out.exists():
        if out.read_text()!=text:raise ValueError("different report, use a fresh output")
    else:
        with out.open("x") as f:f.write(text)
    print(text,end="")
