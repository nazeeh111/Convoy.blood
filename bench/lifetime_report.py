"""Recompute zero-reload memory thresholds using only checked project routes."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path

import audit_log
import cache_bound as cache
import lifetime
from read_audit import require

ROOT=Path(__file__).resolve().parents[1]
STORE=ROOT/"results/trace/limits"


def sources():
    graph=ROOT/"results/graphs"
    meta=json.loads((graph/"cases.json").read_text())
    raw=(graph/"cases.routes.jsonl").read_bytes()
    require(hashlib.sha256(raw).hexdigest()==meta["routes"],"public graph input differs")
    for i,(case,r) in enumerate(zip(meta["cases"],map(json.loads,raw.splitlines()),strict=True),1):
        s=case["shape"]
        require(case["sha256"]==r["model"] and len(r["rows"])==16, "wrong graph family or task group")
        yield f"fixture-{i}",s["arch"],s["precision"],cache.routes(r["rows"],s["experts"])
    samples=json.loads((graph/"deadline-feedback.json").read_text())["references"]
    for name in ("cues","language"):
        yield name,"qwen3moe","F32",cache.routes(samples[name],8)


def thresholds():
    for source,arch,kind,rows in sources():
        for n in range(1,17):
            proof=lifetime.limits(rows[:n])
            yield dict(source=source,arch=arch,precision=kind,lanes=n,**proof)


def capacity():
    rows,shape,_=audit_log.capacity(ROOT)
    lanes=cache.routes(rows,shape["experts"])
    peak,gap,path=lifetime.balanced(*lanes)
    summary=lifetime.limits(lanes)
    require(peak==summary["lower"]==summary["upper"]==lifetime.replay(*lanes,path),"inconsistent slot assignment")
    metrics=json.loads((ROOT/"results/capacity/first-metrics.json").read_text())
    stride,r=divmod(metrics["cache_bytes"],8)
    require(not r and stride==6119424,"different expert slot")
    limits=[lifetime.balanced(*lanes,i)[0] for i in range(1,gap+1)]
    return dict(summary,path=path,lead=gap,slots_by_lead=limits,slot_bytes=stride,buffer_bytes=peak*stride)


def render(rows,stress):
    buf=io.StringIO()
    table=csv.DictWriter(buf, list(rows[0]), lineterminator="\n")
    table.writeheader()
    table.writerows(rows)
    fixtures=[r for r in rows if r["source"].startswith("fixture")]
    tighter=sum(r["upper"]<r["aligned"] for r in fixtures)
    lower=sum(r["lower"]>r["individual"] for r in fixtures)
    lines=[
        "# How much cache can eliminate reloads?",
        "",
        "These are offline minima for the recorded routes. A lane can advance as soon as it finishes a row. "
        "Requests can progress at different rates. A schedule may know future routes, delay requests and "
        "choose its own replacement policy. The results count equal expert slots, excluding KV and other memory.",
        "",
        "## Two requests from the capacity run",
        "",
        f"The original [36.23 GB run](../../../docs/capacity.md) touched {stress['distinct']} different keys. "
        f"One request alone needed as many as {stress['individual']} slots to avoid reloads. "
        f"Synchronizing the requests at each row needs {stress['aligned']}. "
        f"Allowing the two requests to advance independently needs **{stress['lower']} slots**, "
        f"or **{stress['buffer_bytes']/2**20:.1f} MiB** of expert buffers at {stress['slot_bytes']:,} bytes per slot. "
        "The actual run used eight slots and did reload keys.",
        "",
        f"The smallest maximum lead at that capacity is {stress['lead']} completed rows. "
        "Allowing a lead of only two needs 84 slots. A one-row lead needs 85. This counts releases, not time.",
        "",
        "![No complete path with 82 slots and a verified path with 83](threshold.svg)",
        "",
        "[Interactive map](index.html) · [Row order and slot counts](capacity.json) · [Why this is exact](../../../docs/residency.md) · "
        "[Source routes](../../capacity/first.jsonl)",
        "",
        "## First one through sixteen requests",
        "",
        f"The lower and upper limits agree on {sum(r['exact'] for r in fixtures)} of "
        f"{len(fixtures)} prefixes of the 15 [graph fixtures](../../../docs/model-coverage.md). "
        f"Aligning the rows requires more slots in {tighter} cases. "
        f"Checking requests one at a time gives too low an estimate in {lower}. "
        "Each prefix retains the original task order, including short answers. "
        "The final two rows are separate examples from the replay command.",
        "",
        "| Source | Architecture | Weights | Distinct | Largest individual | Aligned | Minimum at 16 lanes |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: |"]
    for row in rows:
        if row["lanes"]==16:
            size = str(row["lower"]) if row["exact"] else f"{row['lower']}–{row['upper']}"
            lines.append(f"| {row['source']} | {row['arch']} | {row['precision']} | {row['distinct']} | "
                         f"{row['individual']} | {row['aligned']} | {size} |")
    lines.extend(["", "[All prefixes](slots.csv) · [Implementation](../../../bench/lifetime.py) · "
                  "[Independent tests](../../../tests/lifetime_paths.py)","",""
                  "These particular workloads close tightly. The general search has a state limit and "
                  "reports an interval when it cannot prove an exact threshold."])
    return {"slots.csv":buf.getvalue(), "capacity.json":json.dumps(stress,indent=2,sort_keys=True)+"\n",
            "SLOTS.md":"\n".join(lines)+"\n"}


def outputs():
    return render(list(thresholds()),capacity())


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check",action="store_true")
    p.add_argument("--out",type=Path,default=STORE)
    o=p.parse_args()
    files=outputs()
    if not o.check:
        o.out.mkdir(parents=True,exist_ok=False)
    for name,text in files.items():
        path=o.out/name
        if not o.check:
            with path.open("xb") as f:
                f.write(text.encode())
        require(path.read_bytes()==text.encode(), "different threshold report")
    print(files["SLOTS.md"])
