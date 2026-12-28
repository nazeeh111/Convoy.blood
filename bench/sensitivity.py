"""Report timing reversals when omitting one matched repetition at a time.

Every trial stays in the headline rates. The ranges below are sensitivity
diagnostics, never confidence intervals or an outlier exclusion rule.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import io
from pathlib import Path
import statistics

from report import BACKENDS, check_run, pooled, require


def pair(a,b):
    require(len(a)==len(b)>=2,"need at least two matched repetitions")
    a,b=[sorted(group,key=lambda r:r["repeat"]) for group in (a,b)]
    for x,y in zip(a,b,strict=True):
        require(all(x[k]==y[k] for k in ("agents","repeat","order","scope")),"blocks differ")
        require(x["stats"]["accepted_tokens"]==y["stats"]["accepted_tokens"],"different work")
    def relative(exclude):
        # Sum times before dividing. Pool requests for the p95 in each subset.
        x,y=(pooled([item for i,item in enumerate(rows) if i!=exclude]) for rows in (a,b))
        return x["tasks_per_hour"]/y["tasks_per_hour"]-1,x["p95_ms"]/y["p95_ms"]-1
    rate,tail=relative(None)
    drops=[relative(i) for i in range(len(a))]
    rates,tails=zip(*drops)
    wins=sum(x["stats"]["elapsed_ns"]<y["stats"]["elapsed_ns"] for x,y in zip(a,b,strict=True))
    return dict(scope=a[0]["scope"],control=b[0]["mode"],agents=a[0]["agents"],trials=len(a),
                faster_pairs=wins,task_rate_change=rate,p95_change=tail,
                min_rate_change_without_one=min(rates),max_rate_change_without_one=max(rates),
                min_p95_change_without_one=min(tails),max_p95_change_without_one=max(tails))


def outputs(folder):
    _,data=check_run(folder/"main.jsonl")
    groups=defaultdict(list)
    for r in data:
        groups[r["scope"],r["mode"],r["agents"]].append(r)
    comparisons=[]
    lines=["# How sensitive are the timing results?","",
           "The [main report](REPORT.md) counts every response. This diagnostic compares Convoy to "
           "each alternative on matching task orders. It removes the same one repeat from both sides "
           "in turn and recomputes both the pooled rate and p95. No run is discarded from the main report.","",
           "A stable win means Convoy was faster in the full cell and in every such reduced cell. "
           "A stable loss uses the reverse test. A flip or tie includes all other cases. "
           "These are counts across the 16 concurrency levels. They are descriptive sensitivity checks. "
           "They supply no statistical confidence level and cannot control for unrelated machine activity.","",
           "| Scope | Control | Faster pairs | Median rate change | Stable wins | Stable losses | Flip or tie | Stable lower p95 |",
           "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for scope,modes in BACKENDS.items():
        for control in modes[1:]:
            cells=[pair(groups[scope,"convoy",n],groups[scope,control,n]) for n in range(1,17)]
            wins=sum(r["faster_pairs"] for r in cells)
            total=sum(r["trials"] for r in cells)
            rate=statistics.median(r["task_rate_change"] for r in cells)
            ahead=sum(min(r["task_rate_change"],r["min_rate_change_without_one"])>0 for r in cells)
            behind=sum(max(r["task_rate_change"],r["max_rate_change_without_one"])<0 for r in cells)
            better_tail=sum(max(r["p95_change"],r["max_p95_change_without_one"])<0 for r in cells)
            lines.append(f"| {scope} | {control} | {wins}/{total} | {rate:+.1%} | {ahead} | {behind} | "
                         f"{16-ahead-behind} | {better_tail} |")
            comparisons+=cells
    lines+=["","The median is over the 16 full-cell percentage changes. Faster pairs count individual "
            "matched repeats. In the [per-cell CSV](sensitivity.csv), changes are fractions relative to the "
            "control. Positive task rate and negative p95 favor Convoy. All units and the CPU and HTTP "
            "boundaries follow the [benchmark protocol](../../docs/benchmark.md).",""]
    buf=io.StringIO()
    writer=csv.DictWriter(buf,list(comparisons[0]),lineterminator="\n")
    writer.writeheader()
    writer.writerows(comparisons)
    return {"sensitivity.csv":buf.getvalue(),"SENSITIVITY.md":"\n".join(lines)}


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("folder",type=Path)
    parser.add_argument("--check",action="store_true")
    a=parser.parse_args()
    for name,data in outputs(a.folder).items():
        out=a.folder/name
        if a.check or out.exists():
            require(out.read_text()==data,f"different report at {out}")
        else:
            with out.open("x") as f:
                f.write(data)
        print(out)
