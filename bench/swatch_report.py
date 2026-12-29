"""Paired comparison of CPU serving on disjoint color-recall histories."""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import io
import json
from pathlib import Path
from statistics import median

from calibration import choices
from chart import draw_points
from fixtures import digest
from report import display,pooled
from swatch_runs import ARMS,ROOT,expected_answers,histories,need,read_part,select


def read(folder,reference):
    record=json.loads(reference.read_text())
    meta=json.loads((folder/"manifest.json").read_text())
    need(digest(reference)==meta["reference"] and meta["inputs"]==record["inputs"] and
         meta["model"]==record["training"]["sha256"],"different reference or checkpoint")
    need(all(len(bytes.fromhex(v))==32 for v in meta["binaries"].values()),"invalid binary fingerprint")
    development,test=histories()
    dev_ids,test_ids=expected_answers(dict(record,development=meta["development"]))
    _,cal,_=read_part(folder,True,development,dev_ids)
    chosen=select(cal)
    _,rows,_=read_part(folder,False,test,test_ids,chosen)
    return meta,record,chosen,cal,rows


def totals(rows):
    groups=defaultdict(list)
    for r in rows:groups[r["scope"],r["arm"],r["agents"]].append(r)
    results={}
    for key,members in groups.items():
        scope,arm,n=key
        need(len(members)==4 and sorted(r["repeat"] for r in members)==list(range(4)),
             "different repeat groups")
        need(sorted(s["task"] for r in members for s in r["samples"])==list(range(128)),
             "incomplete history set")
        cell=pooled(members)
        cell["mode"]=arm
        cell["correct"]=sum(r["correct"] for r in members)
        cell["correct_per_hour"]=cell["correct"]*3600/cell["seconds"]
        cell["owner_turns"]=sum(r["stats"]["owner_turns"] for r in members) if arm in ("convoy","interleaved","span4") else None
        cell["read_batches"]=sum(r["stats"]["read_batches"] for r in members) if arm in ("convoy","interleaved","span4") else None
        results[key]=cell
    need(set(results)=={(s,a,n) for s,arms in ARMS.items() for a in arms for n in range(1,17)},"missing cell")
    return results


def csv_table(records):
    stream=io.StringIO()
    out=csv.DictWriter(stream,list(records[0]),lineterminator="\n")
    out.writeheader()
    out.writerows(records)
    return stream.getvalue()


def comparisons(rows,cells):
    by_key={(r["scope"],r["arm"],r["agents"],r["repeat"]):r for r in rows}
    for scope,arms in ARMS.items():
        for candidate,baseline in [("convoy","interleaved"),("span4","convoy"),
                                   ("span4","interleaved"),*((p,m) for p in ("convoy","span4") for m in arms[3:])]:
            for n in range(1,17):
                wins=0
                timings=[]
                for i in range(4):
                    a,b=(by_key[scope,m,n,i] for m in (candidate,baseline))
                    need(a["order"]==b["order"] and a["correct"]==b["correct"] and
                         a["stats"]["accepted_tokens"]==b["stats"]["accepted_tokens"],"different work")
                    wins+=int(a["stats"]["elapsed_ns"]<b["stats"]["elapsed_ns"])
                    timings.append((a["stats"]["elapsed_ns"],b["stats"]["elapsed_ns"]))
                # Every pair covers equal task counts. Compare pooled rates
                # after omitting one corresponding input block at a time.
                leave_out=[sum(y for j,(x,y) in enumerate(timings) if i!=j)/
                           sum(x for j,(x,y) in enumerate(timings) if i!=j)-1 for i in range(4)]
                x,y=(cells[scope,m,n] for m in (candidate,baseline))
                def change(key):
                    if not y[key] or x[key] is None:return None
                    return x[key]/y[key]-1
                yield dict(scope=scope,candidate=candidate,control=baseline,agents=n,faster_blocks=wins,
                           rate_change=change("tasks_per_hour"),p95_change=change("p95_ms"),
                           omit_one_min_rate_change=min(leave_out),omit_one_max_rate_change=max(leave_out),
                           fetch_change=change("fetches"),range_change=change("read_batches"),
                           owner_turn_change=change("owner_turns"))


def accounting(raw,reference):
    """Price saved dispatches against the hits in the matched cyclic control."""
    demand=[sum(len(set(wave)) for wave in q["routes"]) for q in reference]
    pooled_counts=defaultdict(lambda:defaultdict(int))
    for r in raw:
        if r["arm"] not in ("convoy","span4","interleaved"):continue
        s=r["stats"]
        # One private use per distinct key in a given lane's routed operation.
        # A prefill can select the same expert for many token positions.
        expected=sum(demand[i] for i in r["order"])
        need(s["dispatches"]+s["additional_lanes"]==expected,"lane work differs from independent routes")
        need(s["dispatches"]==s["hits"]+s["fetches"],"missing cache outcome")
        counts=pooled_counts[r["scope"],r["arm"],r["agents"]]
        for key in ("dispatches","additional_lanes","hits","fetches","read_batches"):
            counts[key]+=s[key]
    for scope in ARMS:
        for n in range(1,17):
            b=pooled_counts[scope,"interleaved",n]
            need(b["dispatches"]==sum(demand) and b["additional_lanes"]==0,"bad interleaved control")
            for arm in ("convoy","span4"):
                a=pooled_counts[scope,arm,n]
                saved=b["dispatches"]-a["dispatches"]
                fewer_hits=b["hits"]-a["hits"]
                net=b["fetches"]-a["fetches"]
                need(saved==a["additional_lanes"] and net==saved-fewer_hits,"unexplained load difference")
                yield dict(scope=scope,agents=n,candidate=arm,private_uses=sum(demand),
                           control_hits=b["hits"],control_loads=b["fetches"],
                           dispatches=a["dispatches"],hits=a["hits"],loads=a["fetches"],
                           saved_dispatches=saved,fewer_hits=fewer_hits,saved_loads=net,
                           saved_read_batches=b["read_batches"]-a["read_batches"])


def outputs(folder,reference):
    meta,doc,chosen,cal,raw=read(folder,reference)
    suffix=".dylib" if meta["system"]=="Darwin" else ".so"
    same_build=all(meta["binaries"][path]==doc[key] for path,key in (
        ("build/llama-batch","oracle"),("build/convoy","binary"),("build/lib/libconvoy_native"+suffix,"library")))
    build_note=("The reference and timing runs used identical Convoy, native library and independent engine binaries."
                if same_build else "The build differs from the audit. The driver rechecked all independent routes "
                "and IDs on the same model before timing.")
    calibration=[]
    for (s,arm),winner in sorted(chosen.items()):
        a=choices([r for r in cal if r["scope"]==s and r["arm"]==arm])
        need(a["selected"]==winner,"winner mismatch")
        calibration.append(dict(scope=s,arm=arm,**a))
    stable=sum(item["unchanged"]==4 for item in calibration)
    def pretrial(records):
        values=[r["idle"]["device_ops"]*1e9/r["idle"]["duration_ns"] for r in records
                if r["idle"]["device_ops"] is not None and r["idle"]["duration_ns"]>0]
        if len(values)!=len(records):return "unavailable"
        return f"{median(values):,.0f}"
    longest=max(r["stats"]["elapsed_ns"] for r in cal)/1e9
    stats=totals(raw)
    pairs=list(comparisons(raw,stats))
    balance=list(accounting(raw,doc['reference']))
    measured=sum(r["stats"]["completed"] for r in raw)
    correct=sum(r["correct"] for r in raw)
    need(len(raw)==576 and measured==18432 and correct==144*doc["accuracy"]["exact"],
         "wrong number of completions or correct answers")
    report=["# Swatch on CPU","",
        f"The model answered **{doc['accuracy']['exact']} of 128 unseen histories** correctly. "
        f"All {measured:,} measured replies over {len(raw)} runs matched its independent greedy outputs. "
        f"{correct:,} replies also matched the requested color. The 128 histories recur across 144 cells. "
        "The [task design and sharing audit](../../../docs/swatch.md) describe model accuracy, rank parity and isolation.",
        "",
        build_note,"",
        "Every offload arm used the same four 48 KiB slots, a 64-token prefill chunk, no grace, cyclic ownership "
        "and synchronous compute. Interleaving serves just the owner. Convoy can execute other pending uses of the "
        "same key. The span4 arm adds eviction assistance and contiguous groups of at most four cold experts. "
        "Differences in arrival and eviction order are part of the measured effect.",
        "",
        "**Timing sensitivity.** The drive was already serving a median of "
        f"{pretrial(cal)} reads/s immediately before the calibration trials and "
        f"{pretrial(raw)} before the evaluation trials. These short samples describe activity on the whole drive. "
        "The report retains all timed trials without subtracting a background estimate. "
        f"The slowest eight-request calibration took {longest:.2f} seconds. "
        "Treat these rates as observations under shared-machine load.","",
        "After 44 calibration runs the direct llama.cpp engine used "
        f"`{chosen['engine','llama-batch']}`, its HTTP server used `{chosen['server','llama-server']}` "
        f"and Ollama used a thread count of {chosen['server','ollama']}. "
        "Ollama delegates this GGUF to llama.cpp. Its HTTP result includes the server and runner. "
        "Both upstream HTTP servers allow prompt reuse. The direct engines use the same pre-rendered inputs. "
        f"The selected setting survived all four single-block omissions for {stable} of 3 controls. "
        "[Inspect every selection](calibration.csv).",
        "",
        f"Hardware was {meta['cpu']} {meta['system']} {meta['os_version']} with {meta['mem_bytes']/2**30:g} GiB RAM. "
        "The model fits in memory. Each cell uses all 128 requests once, in four different 32-history blocks. "
        "Rates pool total wall time. P95 uses nearest rank over individual requests. RSS is the largest recorded peak. "
        "Ollama uses a sampled sum over two processes. All HTTP runs use connected local sockets.",
        "",
        "**SSD operations include unrelated activity on the physical drive.** A dash means unavailable. "
        "Logical misses, process disk bytes and physical read operations are different counters.",
        "",
        "[Protocol](../../../docs/swatch-comparison.md) · [Calibration](tuning.jsonl) · "
        "[Raw trials](trials.jsonl) · [Manifest](manifest.json) · [Every pair](comparisons.csv)",
        "",
        "![Logical expert loads avoided and task rate changes across all 16 agent counts](sharing.svg)","",
        "## Changes at 8–16 agents","",
        "Each percentage is the median of nine within-count changes. Positive rates and negative latency or load "
        "changes favor the candidate. Faster blocks compare the same 32 histories at the same concurrency. "
        "The four blocks contain different questions or histories. Their outcomes provide no confidence interval.",
        "",
        "| Scope | Candidate | Control | Rate | p95 | Loads | Read batches | Owner turns | Faster blocks |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    points=[[(-p["fetch_change"]*100,p["rate_change"]*100) for p in pairs if
             p["scope"]==scope and p["candidate"]=="convoy" and p["control"]=="interleaved"]
            for scope in ("engine","server")]
    tables={"comparisons.csv":csv_table(pairs),"balance.csv":csv_table(balance),
            "sharing.svg":draw_points(points,swatch=True),
            "calibration.csv":csv_table(calibration)}
    for scope,arms in ARMS.items():
        grouped=defaultdict(list)
        for p in pairs:
            if p["scope"]==scope and p["agents"]>=8:
                grouped[p["candidate"],p["control"]].append(p)
        for (candidate,base),values in grouped.items():
            need(len(values)==9,"incomplete comparison")
            metrics=[]
            for key in ("rate_change","p95_change","fetch_change","range_change","owner_turn_change"):
                metrics.append("—" if values[0][key] is None else f"{median(r[key] for r in values):+.1%}")
            faster=sum(r["faster_blocks"] for r in values)
            report.append(f"| {scope} | {candidate} | {base} | "+" | ".join(metrics)+f" | {faster}/36 |")
    report.extend(["","The primary comparison pairs Convoy with interleaving. Recompute the task rate "
        "at each agent count after leaving out each of the four input blocks in turn. "
        "This measures dependence on blocks and timing, with no refitting."])
    for scope in ARMS:
        subset=[r for r in pairs if r["candidate"]=="convoy" and r["control"]=="interleaved"
                and r["scope"]==scope and r["agents"]>=8]
        positive=sum(r["omit_one_min_rate_change"]>0 for r in subset)
        negative=sum(r["omit_one_max_rate_change"]<0 for r in subset)
        report.append(f"In the {scope}, {positive} of nine high-concurrency cells stayed positive "
                      f"and {negative} stayed negative across all four omissions.")
    report.extend(["","## Why shared work can increase reads","",
        f"The independent routes require {balance[0]['private_uses']:,} uses across the 128 histories. "
        "One use covers all the positions requesting the same expert within a single operation of one request. "
        "A dispatch can serve several uses. Each dispatch either hits the cache or loads an expert. "
        "Relative to interleaving, **saved loads equal saved dispatches minus the decrease in hits**. "
        "A negative value under saved loads means additional expert loads.","",
        "The hit difference includes hits absorbed into a shared dispatch as well as changes in cache order. "
        "This accounting cannot assign a cause to each missing hit. Several loads can occupy one read batch. "
        "[All 64 comparisons](balance.csv) include the underlying counts.","",
        "| Scope | Agents | Candidate | Saved dispatches | Fewer hits | Saved loads | Saved batches |",
        "| --- | ---: | --- | ---: | ---: | ---: | ---: |"])
    for b in balance:
        if b["agents"] not in (1,4,8,16):continue
        values=[b["scope"],str(b["agents"]),b["candidate"]]
        values.extend(f"{b[k]:+,}" for k in ("saved_dispatches","fewer_hits","saved_loads","saved_read_batches"))
        report.append("| "+" | ".join(values)+" |")
    for scope,arms in ARMS.items():
        cells=[stats[scope,m,n] for n in range(1,17) for m in arms]
        tables[scope+".csv"]=csv_table(cells)
        report.extend(["",f"## {scope.title()}","",
            f"[Every concurrency]({scope}.csv) includes rates for both completed and correct tasks, "
            "first-output latency, sample peaks, process disk bytes, cached prompt tokens and expert counters.","",
            "| Agents | Implementation | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Loads |",
            "| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |"])
        for r in cells:
            if r["agents"] not in (1,2,4,8,16):continue
            values=[str(r["agents"]),r["mode"],display(r["tasks_per_hour"],0),display(r["p95_ms"]),
                    display(r["peak_mib"],1),display(r["device_read_ops_per_token"]),
                    display(r["process_disk_bytes_per_token"],1),display(r["fetches"],0)]
            report.append("| "+" | ".join(values)+" |")
        report.append("")
        for control in ("interleaved",*arms[3:]):
            matched=[p for p in pairs if p["scope"]==scope and p["candidate"]=="convoy" and p["control"]==control]
            wins=sum(p["rate_change"]>0 for p in matched)
            worse=sum(p["p95_change"]>0 for p in matched)
            report.append(f"* Convoy finished more tasks per hour than {control} at {wins} of 16 agent counts. "
                          f"Convoy p95 was higher at {worse} counts.")
    report.extend(["","Compare the single-key arm with interleaving first. A one-agent difference cannot "
                   "come from cross-request sharing. The grouped arm changes more than one mechanism.",""])
    tables["REPORT.md"]="\n".join(report)
    return tables


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("--record",type=Path,default=ROOT/"results/swatch/recall.json")
    p.add_argument("--check",action="store_true")
    a=p.parse_args()
    for name,content in outputs(a.folder,a.record).items():
        target=a.folder/name
        if target.exists() or a.check:
            need(target.read_text()==content,"report differs at "+name)
        else:
            with target.open("x") as f:f.write(content)
        print(name,len(content))
