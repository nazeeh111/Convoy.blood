"""Create the causal bounds report from checked aggregate and cohort counts."""
import argparse
from collections import Counter, defaultdict
import csv
from pathlib import Path


def report(folder):
    with (folder/"meetings.csv").open() as f:
        rows={(r["model"],int(r["agents"]),int(r["window"])):r for r in csv.DictReader(f)}
    pairs=defaultdict(Counter)
    with (folder/"pairs.csv").open() as f:
        for r in csv.DictReader(f):
            if r["window"]!="1":raise ValueError("expected the primary window")
            pairs[r["model"],int(r["agents"])].update({k:int(v) for k,v in r.items() if k!="model"})
    if set(pairs)!={(m,n) for m,n,w in rows if w==1}:
        raise ValueError("incomplete pair results")
    lines=[
        "# Sharing across generated positions",
        "",
        "A cold load serves only ranks that are ready at the same time. No weights survive the load. "
        "The position limit applies to consumers of that load. The optimizer can see the future. "
        "See the [rules and proof](../../docs/meeting-bound.md), [all windows](meetings.csv) "
        "and [pair calculations by cohort](pairs.csv).",
        "",
        "## One position of separation",
        "",
        "The denominator is the number of loads with all requests aligned. Lower counts are better. "
        "The schedule column gives a verified feasible count. The floor combines independent key "
        "counts with pairwise order constraints. Savings fall between the two percentages in the "
        "interval column. At two requests the endpoints agree. The last column shows the looser "
        "savings ceiling when keys are considered in isolation.",
        "",
        "| Model | Requests | Cohorts | Aligned | Schedule | Floor | Possible additional saving | Keys alone |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    names={"olmoe":"OLMoE","granite":"Granite"}
    for (model,n),s in pairs.items():
        r=rows[model,n,1]
        a=int(r["aligned"])
        f=int(r["feasible"])
        g=int(r["relaxed"])
        b=s["lower"]
        if (s["aligned"],s["relaxed"])!=(a,g) or not g<=b<=f<=a:
            raise ValueError("inconsistent intervals")
        pct=lambda x:f"{100*(a-x)/a:.2f}%"
        span=pct(f) if b==f else f"{pct(f)} to {pct(b)}"
        lines.append(f"| {names[model]} | {n} | {r['groups']} | {a:,} | {f:,} | {b:,} | {span} | {pct(g)} |")
    lines.extend([
        "",
        "Counts are summed before computing percentages. Cohorts are disjoint at each concurrency. "
        "Different concurrencies can exclude different incomplete tails. A zero in the schedule "
        "column's implied saving does not exclude a better schedule with three or more lanes.",
        "",
        "## Wider offsets",
        "",
        "The following are savings attained by the selected offline schedule. The two-request "
        "solution is exact. Larger groups use the same menu of two-way partitions for all windows. "
        "Only the primary window above uses the extra pairwise floor.",
        "",
        "| Model | Requests | Same position only | Within 1 | Within 2 | Within 4 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ])
    for model,n in pairs:
        data=[rows[model,n,w] for w in (0,1,2,4)]
        a=int(data[0]["aligned"])
        rates=[f"{100*(a-int(r['feasible']))/a:.2f}%" for r in data]
        lines.append(f"| {names[model]} | {n} | "+" | ".join(rates)+" |")
    lines.extend([
        "",
        "These are logical expert loads. There is no time model, retained cache, speculation, "
        "range merging, engine measurement or physical device counter in these results.",
    ])
    return "\n".join(lines)+"\n"


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path,nargs="?",default=Path("results/trace"))
    a=p.parse_args()
    out=a.folder/"MEETINGS.md"
    data=report(a.folder)
    if out.exists():
        if out.read_text()!=data:raise ValueError("existing report differs")
    else:
        with out.open("x") as f:f.write(data)
    print(data,end="")
