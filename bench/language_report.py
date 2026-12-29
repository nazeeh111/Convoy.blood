"""Build the natural-language quality, route, speculative and timing reports."""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path
from statistics import median

from effect_plot import draw
from fixtures import digest
from language_audit import FLAGS
from language_consumers import outputs as consumers
from language_runs import ARMS,CONFIG,read,winner,FIELDS
from report import pooled,display
from shakespeare import fingerprint,need
from swatch_report import csv_table
from verification import POLICIES,LANES,experiment,load,render


def quality(folder):
    doc=json.loads((folder/"model.json").read_text())
    ref=json.loads((folder/"reference.json").read_text())
    need(doc["model"]==ref["model"] and ref["training"]==digest(folder/"model.json"),"reference drift")
    need(ref["inputs"]==fingerprint(doc["inputs"]),"different data")
    lines=["# Next-character evaluation and route parity","",
        f"A {doc['params']:,}-parameter Qwen3MoE learned from {doc['inputs']['training_bytes']:,} bytes of "
        f"Tiny Shakespeare. Training used {doc['updates']:,} updates and {doc['observations']:,} next-token "
        f"targets sampled with replacement. The exported file was {doc['model_bytes']:,} bytes. "
        "The [protocol](../../docs/language.md) fixes the text split and schedule before evaluation.","",
        "[Training and evaluation receipt](model.json) · [Independent continuations and routes](reference.json)","",
        "## Predicting actual text","",
        "Each predictor saw all preceding true characters in the window. These 4,096 predictions use the last "
        "32 positions of 128 held-out windows. Lower bits per byte means more probability on the actual text.","",
        "| Predictor | Bits per byte | Correct next characters | Accuracy |",
        "| --- | ---: | ---: | ---: |"]
    for k,name in (("unigram","Unigram"),("previous_three","Previous three tokens"),("model","MoE")):
        item=doc["quality"][k]
        lines.append(f"| {name} | {item['bits_per_byte']:.4f} | {item['correct']:,} / {item['positions']:,} | "
                     f"{item['correct']/item['positions']:.2%} |")
    score=ref["test"]["accuracy"]
    lines.extend(["","## Predicting from its own outputs","",
        "On a separate set of 64 text windows, the model continued each prompt for 32 tokens. "
        "Only the prompt was given. After a wrong prediction the model receives its own choice as the "
        "next input. Score the first 32 output bytes against the actual continuation at the same offsets. "
        "A merged zz token can spell two bytes.","",
        f"The model produced {score['distinct_generations']} different continuations. "
        f"It matched the entire 32-byte suffix {score['exact']} times. "
        f"The median matching prefix length in bytes was {median(score['common_prefix_bytes']):g}. "
        "Timing measures reproduction of the model's greedy continuation, regardless of agreement with the text.","",
        "| Byte positions | Matched | Accuracy |","| --- | ---: | ---: |"])
    for start,end in ((0,1),(1,4),(4,8),(8,16),(16,32)):
        correct=sum(score["correct_at_distance"][start:end])
        total=(end-start)*64
        label=str(end) if start+1==end else f"{start+1}–{end}"
        lines.append(f"| {label} | {correct} / {total} | {correct/total:.2%} |")
    lines.extend(["","## Same tokens and selected experts","",
        "One pass over all 64 prompts emitted 2,048 token IDs and required 36,608 ordered "
        "expert selections, including 11,904 during decoding. Each private prefill has two chunks. "
        "Only the second needs a last-layer "
        "prediction. Every shared load below was a fresh load serving multiple decoders. A diverged pair "
        "must disagree within their commonly generated length. A load may have other consumers as well.","",
        "| Policy | Lanes | Mismatched replies or routes | Loads | Shared | Diverged | Different ranks | Different steps |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"])
    for suffix in ("","-neon"):
        if suffix and not (folder/"solo-neon.json").exists():continue
        for policy,(n,mode,span) in FLAGS.items():
            name=policy+suffix
            row=json.loads((folder/(name+".json")).read_text())
            need(row["reference"]==digest(folder/"reference.json"),"different independent answers")
            s,a=row["metrics"],row["audit"]
            values=[f"[{name}]({name}.json)",str(n),str(len(row["differences"])),f"{s['fetches']:,}"]
            values.extend(f"{a[k]:,}" for k in ("shared","diverged","different_ranks","different_steps"))
            lines.append("| "+" | ".join(values)+" |")
    lines.extend(["","These runs enable router callbacks and retain no model or prompt bytes. Scheduling can "
        "vary from run to run. The evidence is about ordering and consistency. It does not establish a latency "
        "or physical drive benefit.",""])
    return {"QUALITY.md":"\n".join(lines)}


def speculation(folder):
    meta,branches=load(folder)
    s=meta["checks"]
    lines=["# What did the rejected guesses cost?","",
        f"The target evaluated {s['passes']:,} passes for {s['decisions']:,} decode decisions. "
        f"At {s['offers']:,} decisions a private suffix match supplied a draft. Across all proposal widths, "
        f"the verifier removed {s['rollbacks']:,} tentative KV suffixes and recorded "
        f"{s['checked_rank_positions']:,} ordered rank destinations.","",
        "[Design and limitations](../../docs/verification.md) · [All measured branches](branches.jsonl) · "
        "[Prefix checks](branches.json)","",
        f"The canonical pass disagreed with the independent run {s['canonical_mismatches']} times. "
        f"There were {s['prefix_mismatches']} truncated passes differing from the corresponding prefix of the "
        f"widest pass and {s['retained_mismatches']} passes with a disagreement on retained work.",""]
    if any(s[k] for k in ("canonical_mismatches","prefix_mismatches","retained_mismatches")):
        lines+=["The parity test failed. No exact replay is claimed.",""]
        return {"VERIFICATION.md":"\n".join(lines)}
    rows=list(experiment(branches))
    need(render(rows)==(folder/"verification.csv").read_text(),"replay differs")
    primary=[]
    lines.extend(["## Cold replay from real target branches","",
        "Each setting emits 1,984 new tokens after the first token of each prompt. Loads count distinct expert "
        "groups per layer and wave with a cold start. Ranges count runs of up to four adjacent groups per "
        "matrix. Ranks count all required expert computations. Rejected-only loads are the difference from the "
        "union of the actually committed positions within the same waves. They include any work spent on "
        "prefixes later cut by the budget.","",
        "[All 25 profiles and counters](verification.csv)","",
        "| Agents | Policy | Waves | Accepted guesses | Cut | Rejected | Loads | Rejected-only loads | Ranges | Ranks |",
        "| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"])
    for n in LANES:
        cells={r["policy"]:r for r in rows if r["agents"]==n}
        g,c=cells["greedy"],cells["covered"]
        for p in POLICIES:
            r=cells[p]
            values=[str(n),p]+[f"{r[k]:,}" for k in ("calls","accepted","cut","rejected","loads",
                                                 "rejected_only_loads","ranges","ranks")]
            lines.append("| "+" | ".join(values)+" |")
        if n in (8,16):
            primary.append(dict(agents=n,
                 load_saving=1-c["loads"]/g["loads"],range_saving=1-c["ranges"]/g["ranges"],
                 additional_ranks=c["ranks"]/g["ranks"]-1,
                 passed=(c["max_extra_per_layer"]==0 and 100*c["loads"]<=95*g["loads"]
                         and 100*c["ranges"]<=95*g["ranges"] and 100*c["ranks"]<=120*g["ranks"])))
    lines.extend(["","## Decision","",
        "The covered policy lets speculative positions use only the experts already selected by the active "
        "requests' mandatory tokens. The wave schedule itself changes. Private coverage allows only the "
        "mandatory keys of the same request. One extra permits one additional expert per layer across "
        "the active requests. A cut stops the suffix even if a later guess would have been correct.","",
        "| Agents | Loads saved | Ranges saved | Extra ranks | Passed |",
        "| ---: | ---: | ---: | ---: | --- |"])
    for x in primary:
        lines.append(f"| {x['agents']} | {x['load_saving']:+.2%} | {x['range_saving']:+.2%} | "
                     f"{x['additional_ranks']:+.2%} | "+("yes" if x["passed"] else "no")+" |")
    message=("Both required settings passed. A live timing check is still needed."
             if all(x["passed"] for x in primary) else
             "The replay missed the predeclared gate. The coverage rule stays in the research code.")
    lines.extend(["",message+" The pass criteria require at least 5% fewer loads and ranges, no additional "
                  "keys within a layer and at most 20% more rank work at both counts. This is a cold logical "
                  "I/O test. It makes no claim about a change in wall time, cache misses or SSD reads.",""])
    return {"VERIFICATION.md":"\n".join(lines)}


def omit_ranges(blocks):
    """Use the same held-out block on both sides. Preserve zero denominators."""
    changes=[]
    for skip in range(4):
        rates=[]
        for arm in (0,1):
            keep=[b[arm] for i,b in enumerate(blocks) if i!=skip]
            rates.append(sum(r["matches"] for r in keep)/sum(r["stats"]["elapsed_ns"] for r in keep))
        if not rates[1]:return None,None
        changes.append(rates[0]/rates[1]-1)
    return min(changes),max(changes)


def plot(comparisons):
    points={}
    for r in comparisons:
        if (r["candidate"],r["control"])!=("grouped","interleaved"):continue
        values=tuple(r[k] for k in ("success_change","omit_min","omit_max","p95_change","faster_blocks"))
        if None in values:return None
        points[r["scope"],r["agents"]]=values
    need(len(points)==32,"incomplete grouped comparison")
    return draw(points,"Do grouped reads help on longer continuations?",
                "Tiny Shakespeare    /    exact greedy replies per hour relative to interleaving    /    higher is better",
                sample="64 held-out passages",
                footer="Each dot covers 64 prompts. Each omitted block removes the same 16 passages from both policies.")


def timing(folder):
    ref=json.loads((folder.parent/"reference.json").read_text())
    meta=json.loads((folder/"manifest.json").read_text())
    need(meta["model"]==ref["model"] and meta["reference"]==digest(folder.parent/"reference.json")
         and meta["fields"]==list(FIELDS),"manifest changed")
    need(all(meta["binaries"][k]==v for k,v in ref["binaries"].items()),"changed build")
    _,_,dev=read(folder,True,ref["dev"]["routes"])
    chosen=winner(dev)
    alternatives=[winner(dev,(n,i)) for n in (1,8) for i in range(2)]
    _,_,raw=read(folder,False,ref["test"]["routes"],chosen)
    groups=defaultdict(list)
    by_id={}
    for r in raw:
        key=(r["scope"],r["arm"],r["agents"])
        groups[key].append(r)
        by_id[key+(r["repeat"],)]=r
    cells={}
    for key,runs in groups.items():
        need(len(runs)==4 and sorted(x["task"] for row in runs for x in row["samples"])==list(range(64)),
             "wrong partitions")
        c=pooled(runs)
        c["mode"]=key[1]
        c["matches"]=sum(r["matches"] for r in runs)
        c["successful_per_hour"]=3600*c["matches"]/c["seconds"]
        c["rank_outputs"]=sum(r["stats"]["rank_outputs"] for r in runs) if key[1] in CONFIG else None
        c["read_batches"]=sum(r["stats"]["read_batches"] for r in runs) if key[1] in CONFIG else None
        cells[key]=c

    comparisons=[]
    summaries=[]
    for scope,arms in ARMS.items():
        for a,b in [("single","interleaved"),("grouped","interleaved"),("grouped","single"),
                    *((candidate,c) for candidate in ("single","grouped") for c in arms[3:])]:
            entries=[]
            for n in range(1,17):
                x,y=cells[scope,a,n],cells[scope,b,n]
                def change(key):
                    if not y[key] or x[key] is None:return None
                    return x[key]/y[key]-1
                blocks=[(by_id[scope,a,n,i],by_id[scope,b,n,i]) for i in range(4)]
                wins=0
                for u,v in blocks:
                    need(u["order"]==v["order"],"unpaired inputs")
                    wins+=int(u["matches"]*v["stats"]["elapsed_ns"]>v["matches"]*u["stats"]["elapsed_ns"])
                low,high=omit_ranges(blocks)
                entries.append(dict(scope=scope,candidate=a,control=b,agents=n,faster_blocks=wins,
                                    omit_min=low,omit_max=high,
                                    success_change=change("successful_per_hour"),p95_change=change("p95_ms"),
                                    load_change=change("fetches"),batch_change=change("read_batches")))
            comparisons.extend(entries)
            high=entries[7:]
            def mid(key):return median(r[key] for r in high) if all(r[key] is not None for r in high) else None
            summaries.append(dict(scope=scope,candidate=a,control=b,
                                  wins=sum(bool(r["success_change"] and r["success_change"]>0) for r in entries),
                                  rate=mid("success_change"),latency=mid("p95_change"),loads=mid("load_change"),
                                  batches=mid("batch_change"),blocks=sum(r["faster_blocks"] for r in high)))
    matches=sum(r["matches"] for r in raw)
    pre=[r["idle"]["device_ops"]*1e9/r["idle"]["duration_ns"] for r in raw if r["idle"]["device_ops"] is not None]
    lines=["# Throughput on open-ended continuations","",
        f"**{matches:,} of 9,216 timed outputs matched independent greedy generation.** "
        "These are repeated observations on 64 held-out prompts with 96 input tokens and 32 generated tokens. "
        "Agreement with the actual held-out passage is a different question. See the [predictive score](../QUALITY.md).",
        "","[Protocol](../../../docs/language.md) · [Calibration](tuning.jsonl) · [Raw trials](trials.jsonl) · "
        "[Manifest](manifest.json) · [All paired changes](comparisons.csv) · [Sharing after divergence](CONSUMERS.md)","",
        f"Host was {meta['cpu']} {meta['system']} {meta['os_version']}, {meta['mem_bytes']/2**30:g} GiB. "
        "Each process loads the same small cacheable checkpoint. No MoE checkpoint download is required. "
        "The three offload policies use four slots, one thread per lane, synchronous compute and zero grace. "
        "Single uses only an exact matching key. Grouped adds adjacent reads up to four and service before eviction.",
        "","## Calibration","",
        "The eight reserved prompts ran twice at one agent and twice at eight. Select the largest product "
        "of successful rates. Frozen selections are shown with the number unchanged across four leave-one-out checks.",
        "","| Scope | Control | Selected | Stable |","| --- | --- | --- | ---: |"]
    for k,v in sorted(chosen.items()):
        lines.append(f"| {k[0]} | {k[1]} | {v} | {sum(x[k]==v for x in alternatives)}/4 |")
    lines.extend(["","## Paired results","",
        "Rate, latency, loads and batches are median relative changes at eight through 16 agents. "
        "Faster counts cover all 16 levels. Faster blocks compare the 36 pairs at eight through 16. "
        "Higher successful rates and lower p95 favor the candidate. A dash marks an unavailable ratio or counter.",
        "","| Scope | Candidate | Control | Faster counts | Rate | p95 | Loads | Batches | Faster blocks |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"])
    for row in summaries:
        values=[row["scope"],row["candidate"],row["control"],f"{row['wins']}/16"]
        values+=["—" if row[k] is None else f"{row[k]:+.1%}" for k in ("rate","latency","loads","batches")]
        lines.append("| "+" | ".join(values)+f" | {row['blocks']}/36 |")
    lines.extend(["","Rates pool complete elapsed time. Successful tasks reproduce the independent output bytes "
                  "and token count. All completed requests contribute to the nearest-rank latency and I/O denominators. "
                  "RSS is the largest recorded peak. Ollama uses a sampled sum of server and runner. "
                  "HTTP uses connected local sockets with streaming responses and allows upstream prompt reuse.",
                  "","**Drive reads include unrelated applications.** Median whole-drive operations per second "
                  f"immediately before timing were {display(median(pre) if len(pre)==len(raw) else None,0)}. "
                  "Logical expert loads and process disk bytes measure separate effects."])
    files={"comparisons.csv":csv_table(comparisons),"summary.csv":csv_table(summaries)}
    files.update(consumers(raw,ref))
    diagram=plot(comparisons)
    if diagram is not None:
        files["effects.svg"]=diagram
        lines.extend(["","![Exact rate change for grouping relative to interleaving](effects.svg)","",
                      "Each line spans the four changes after dropping the same block on both sides. "
                      "A block contains different prompts, so the ranges reflect sensitivity to input mix "
                      "as well as timing variation. They are not confidence intervals."])
    else:
        lines.extend(["","A grouped comparison had no successful interleaved control after pooling "
                      "or omitting a block. The rate change diagram is unavailable."])
    for scope,arms in ARMS.items():
        values=[cells[scope,a,n] for n in range(1,17) for a in arms]
        files[scope+".csv"]=csv_table(values)
        lines.extend(["",f"## {scope.title()}","",f"[All 16 agent counts]({scope}.csv)","",
            "| Agents | Arm | Completed/h | Exact/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Loads |",
            "| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"])
        for r in values:
            if r["agents"] not in (1,4,8,16):continue
            numbers=[str(r["agents"]),r["mode"],display(r["tasks_per_hour"],0),display(r["successful_per_hour"],0),
                     display(r["p95_ms"]),display(r["peak_mib"],1),display(r["device_read_ops_per_token"]),
                     display(r["process_disk_bytes_per_token"],1),display(r["fetches"],0)]
            lines.append("| "+" | ".join(numbers)+" |")
    files["REPORT.md"]="\n".join(lines)+"\n"
    return files


def generated(folder,part):
    if part=="quality":return quality(folder)
    if part=="branches":return speculation(folder)
    return timing(folder)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("part",choices=("quality","branches","timing"))
    p.add_argument("--check",action="store_true")
    a=p.parse_args()
    for name,doc in generated(a.folder,a.part).items():
        path=a.folder/name
        need(not path.is_symlink(),"linked result")
        if a.check or path.exists():need(doc==path.read_text(),"different output "+name)
        else:
            with path.open("x") as f:f.write(doc)
        print(name,len(doc))
