"""Aggregate the position holdout without averaging cohort percentages."""
import argparse
from collections import Counter,defaultdict
import csv
from pathlib import Path

from holdout import PRIMARY,OTHER


def report(path):
    totals=defaultdict(Counter)
    with path.open() as f:
        for r in csv.DictReader(f):
            setting=int(r["agents"]),r["profile"],int(r["slots"]),int(r["width"]),int(r["sweep_turns"])
            a=totals[setting,r["policy"]]
            for k in ("fetches","ranges","tokens","ranks","elapsed_units"):
                a[k]+=int(r[k])
            for k in ("slowest_units","max_turn_gap"):
                a[k]=max(a[k],int(r[k]))
    if set(totals)!={(s,p) for s in PRIMARY+OTHER for p in ("lru","frequency_mru")}:
        raise ValueError("missing holdout comparison")
    def pair(s):
        a,b=totals[s,"lru"],totals[s,"frequency_mru"]
        if a["ranks"]!=b["ranks"] or a["tokens"]!=b["tokens"]:
            raise ValueError("different workloads")
        return a,b
    def passed(a,b):
        return b["fetches"]*100<=95*a["fetches"] and b["slowest_units"]*100<=105*a["slowest_units"]
    count=sum(passed(*pair(s)) for s in PRIMARY)
    lines=[
        "# Replacement with arrivals on later OLMoE positions",
        "",
        "One count per dispatch with most-recent tie breaking met both requirements in "
        f"**{count} of 4** primary comparisons. The predeclared test requires all four. "
        "Each comparison covers 32 requests, 1,024 generated positions and 131,072 ranked selections "
        "per policy. The same prompts supplied the earlier positions. This is a temporal holdout.",
        "",
        "[Design](../../docs/held-out.md) · [Source selection](sources.json) · [Cohort records](holdout.csv)",
        "",
        "## Primary comparison",
        "",
        "16 requests per cohort, 64 slots, width four. Positive savings mean fewer loads. "
        "A positive duration change means a slower worst request. Times are simulation units.",
        "",
        "| Starts | Sweep turns | LRU loads | Candidate loads | Saving | LRU slowest | Candidate slowest | Change | Pass |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for s in PRIMARY:
        a,b=pair(s)
        delta=(b["slowest_units"]/a["slowest_units"]-1)*100
        savings=(1-b["fetches"]/a["fetches"])*100
        lines.append(f"| {s[1]} | {s[4]} | {a['fetches']:,} | {b['fetches']:,} | {savings:+.2f}% | "
                     f"{a['slowest_units']:,} | {b['slowest_units']:,} | {delta:+.2f}% | "
                     f"{'Yes' if passed(a,b) else 'No'} |")
    lines.extend([
        "",
        "## All settings",
        "",
        "Loads, ranges and elapsed service units sum over disjoint cohorts. Slowest and turn gap "
        "are maxima. Each gap must be at most the number of lanes plus the sweep turns. "
        "Every configuration reuses the same set of positions.",
        "",
        "| Lanes | Starts | Slots | Width | Sweep turns | Policy | Ranks | Loads | Ranges | Service units | Slowest | Turn gap |",
        "| ---: | --- | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for s in PRIMARY+OTHER:
        for policy,c in zip(("LRU","Frequency + MRU"),pair(s),strict=True):
            lines.append("| "+" | ".join(map(str,s))+f" | {policy} | {c['ranks']:,} | {c['fetches']:,} | "
                         f"{c['ranges']:,} | {c['elapsed_units']:,} | {c['slowest_units']:,} | {c['max_turn_gap']} |")
    lines.extend(["","The replay checks every lane, layer, token position, rank and expert destination. "
                  "It excludes wall-clock cache lookup cost, device activity and model evaluation."])
    return "\n".join(lines)+"\n"


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path,nargs="?",default=Path("results/trace"))
    a=p.parse_args()
    data=report(a.folder/"holdout.csv")
    out=a.folder/"HOLDOUT.md"
    if out.exists():
        if out.read_text()!=data:raise ValueError("different report")
    else:
        with out.open("x") as f:f.write(data)
    print(data,end="")
