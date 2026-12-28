"""Rebuild the Q4_0 HTTP matched controls directly from recorded samples."""
from collections import defaultdict
import argparse
import csv
import io
import math
from pathlib import Path
import statistics

from q4_control import ARMS,load
from range_report import pool,require,fmt

PAIRS=(("worker","sync"),("sync","share"),("share","drain"),("worker","drain"))


def summarize(folder):
    meta,_,rows=load(folder)
    trials=defaultdict(list)
    groups=defaultdict(list)
    for row in rows:
        trials[row["agents"],row["repeat"]].append(row)
        groups[row["agents"],row["arm"]].append(row)
    cells={k:pool(v) for k,v in groups.items()}
    comparisons={}
    for n in sorted(meta["agents"]):
        pairs=set()
        for rep in range(4):
            block=trials[n,rep]
            require(len(block)==4 and {r["arm"] for r in block}==set(ARMS),"missing arm")
            require(all(r["order"]==block[0]["order"] for r in block),"different prompts")
            require(len({r["stats"]["rank_outputs"] for r in block})==1,"unequal work")
            order=[r["arm"] for r in block]
            pairs.update(zip(order,order[1:]))
        require(len(pairs)==12,"unbalanced order")
        for a,b in PAIRS:
            x,y=cells[n,a],cells[n,b]
            def change(k):
                if not x[k] or y[k] is None:return None
                return y[k]/x[k]-1
            wins=sum(v["stats"]["elapsed_ns"]<u["stats"]["elapsed_ns"]
                     for u,v in zip(groups[n,a],groups[n,b],strict=True))
            comparisons[n,a,b]=dict(agents=n,base=a,candidate=b,wins=wins,
                load_change=change("fetches"),rate_change=change("tasks_per_hour"),
                p95_change=change("p95_ms"),first_change=change("p95_first_ms"),
                process_bytes_change=change("process_bytes_per_token"),
                device_ops_change=change("device_ops_per_token"))
        product=math.prod(1+comparisons[n,a,b]["rate_change"] for a,b in PAIRS[:3])
        require(math.isclose(product,1+comparisons[n,"worker","drain"]["rate_change"]),"ratio mismatch")
    return sorted(meta["agents"]),cells,comparisons


def table(values):
    out=io.StringIO()
    writer=csv.DictWriter(out,list(values[0]),lineterminator="\n")
    writer.writeheader()
    writer.writerows(values)
    return out.getvalue()


def render(folder):
    counts,cells,changes=summarize(folder)
    high=[n for n in counts if n>=8]
    require(high,"include at least one concurrency above seven for the summary")
    lines=["# Q4_0 HTTP controls","",
           "How much does the result change when both policies use the same compute settings? "
           "The [design](../../docs/q4-control.md) fixes the prompt orders, four slots, single-key reads "
           "and zero grace. Each step changes one feature. The final comparison combines all three.","",
           f"All {len(cells)*96:,} responses matched the expected answers. The rates use all elapsed "
           "time in four matched trials per cell. Changes below are the median of per-concurrency ratios "
           "for "+", ".join(map(str,high))+" agents. Lower loads and p95, and higher task rate, favor the candidate.","",
           "| Base → candidate | Loads | Tasks/h | p95 | Faster pairs |",
           "| --- | ---: | ---: | ---: | ---: |"]
    for a,b in PAIRS:
        selected=[changes[n,a,b] for n in high]
        loads,rate,tail=[statistics.median(r[k] for r in selected)
                         for k in ("load_change","rate_change","p95_change")]
        wins=sum(r["wins"] for r in selected)
        tail_label=f"{tail:+.3%}" if abs(tail)<0.0005 else f"{tail:+.1%}"
        lines.append(f"| {a} → {b} | {loads:+.1%} | {rate:+.1%} | {tail_label} | {wins}/{len(selected)*4} |")
        if (a,b)==("sync","share"):
            qualifies=loads<0 and rate>0 and tail<=0 and wins>2*len(selected)
    lines.extend(["",("The sharing-only comparison passed" if qualifies else
                      "The sharing-only comparison failed")+" the stated decision rule. "
                  "The worker contrast covers both I/O overlap and the scheduling cost of a second thread. "
                  "The final rate ratio factors into the three step ratios at each concurrency. "
                  "There is no assumption of independent effects.","",
                  "[Pooled results](server.csv) · [Every change](changes.csv) · [Trial data](trials.jsonl) "
                  "· [Build and input digests](manifest.json)","",
                  "| Agents | Arm | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Loads | Shared decode loads |",
                  "| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"])
    for n in counts:
        if n in (1,4,8,12,16):
            for arm in ARMS:
                r=cells[n,arm]
                lines.append("| "+" | ".join([str(n),arm,fmt(r["tasks_per_hour"]),fmt(r["p95_ms"],1),
                    fmt(r["peak_mib"],1),fmt(r["device_ops_per_token"],2),fmt(r["process_bytes_per_token"],1),
                    fmt(r["fetches"]),fmt(r["shared_decode_reads"])])+" |")
    lines+=["","SSD operations include the entire physical device. Zero process bytes can reflect "
            "ordinary file caching. The checkpoint fits in memory. Task rates here cannot establish a "
            "speedup on a larger model. A dash means unavailable or an undefined relative change.",""]
    return {"REPORT.md":"\n".join(lines),
            "server.csv":table([cells[n,arm] for n in counts for arm in ARMS]),
            "changes.csv":table(list(changes.values()))}


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("--check",action="store_true")
    args=p.parse_args()
    for name,data in render(args.folder).items():
        out=args.folder/name
        if args.check or out.exists():
            require(out.read_text()==data,"report differs")
        else:
            with out.open("x") as f:f.write(data)
        print(out)
