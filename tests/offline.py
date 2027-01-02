"""Verify the public evidence without building, loading a model or fetching data.

Run with Python 3.11+. Each check has a clean interpreter. No site packages,
weight files, trace archives or native libraries are required.
"""
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
RESULTS=ROOT/"results"
sys.path.insert(0,str(ROOT/"bench"))


def require(value,message):
    if not value:
        raise ValueError(message)


def stored(folder,expected):
    for name,text in expected.items():
        path=folder/name
        require(path.read_text()==text,f"regenerated report differs at {path.relative_to(ROOT)}")
    return len(expected)


def reports():
    import calibration
    import capacity_report
    import wave_oracle
    import chart
    import explore
    import effect_plot
    import consumer_bounds
    import holdout_report
    import language_report
    import language_io
    import language_figure
    import path_bounds
    import joint_paths
    import meeting_report
    import neon
    import report
    import retention_report
    import runtime_report
    import sensitivity
    import shadow_report
    import shadow_figure
    import sweep_report
    import swatch_figure
    import swatch_report
    import witness
    count=0
    for name in ("cues","paired","guarded","q4","chat","uncached"):
        folder=RESULTS/name
        runs=folder/"main.jsonl"
        if name=="uncached":
            expected=report.files(runs,also=folder/"supplement.jsonl",partial=True)
        else:
            expected=report.files(runs,tuning=folder/"tuning.jsonl",partial=name=="cues")
        if name!="cues":
            expected["sharing.svg"]=chart.draw(folder)
        if name in ("paired","guarded","q4","chat"):
            expected.update(sensitivity.outputs(folder))
        if name in ("guarded","q4","chat"):expected.update(calibration.outputs(folder))
        count+=stored(folder,expected)
    folder=RESULTS/"capacity/calibrated"
    count+=stored(folder,capacity_report.outputs(folder,False))
    count+=stored(RESULTS,{"explore.html":explore.render()})
    count+=stored(RESULTS/"neon",neon.stored(RESULTS/"neon"))
    folder=RESULTS/"sharing"
    proof=json.loads((folder/"reads.json").read_text())
    count+=stored(folder,{"load75.svg":witness.draw(proof,75)})
    folder=RESULTS/"swatch"
    count+=stored(folder,{"load69.svg":swatch_figure.draw(json.loads((folder/"recall.json").read_text()))})
    count+=stored(folder/"performance",swatch_report.outputs(folder/"performance",folder/"recall.json"))
    count+=stored(folder/"performance",{"effects.svg":effect_plot.base(folder/"performance")})
    count+=stored(folder/"performance",consumer_bounds.outputs(folder/"performance",False))
    folder=RESULTS/"runtime"
    count+=stored(folder,runtime_report.outputs(folder))
    count+=stored(folder,consumer_bounds.outputs(folder,True))
    count+=stored(folder,{"effects.svg":effect_plot.kernel(folder)})
    folder=RESULTS/"language"
    count+=stored(folder,language_report.quality(folder))
    if (folder/"performance").is_dir():
        count+=stored(folder/"performance",language_report.timing(folder/"performance"))
        count+=stored(folder/"performance",language_io.outputs(folder/"performance"))
    count+=stored(folder,language_report.speculation(folder))
    count+=stored(folder,path_bounds.outputs(folder))
    count+=stored(folder,joint_paths.outputs(folder))
    count+=stored(folder,{"continuations.svg":language_figure.chart(folder)})
    folder=RESULTS/"trace"
    rows=wave_oracle.load(folder)
    count+=stored(folder,{wave_oracle.RAW:wave_oracle.csv_text(rows),wave_oracle.TABLE:wave_oracle.report(rows)})
    count+=stored(folder,{"SWEEP.md":sweep_report.report(folder/"sweep.csv"),
                          "SHADOW.md":shadow_report.report(folder/"shadow.csv"),
                          "shadow.svg":shadow_figure.draw(folder/"shadow.csv"),
                          "MEETINGS.md":meeting_report.report(folder),
                          "RETENTION.md":retention_report.report(folder),
                          "AGING.md":retention_report.aging(folder),
                          "HOLDOUT.md":holdout_report.report(folder/"holdout.csv")})
    print(count,"benchmark tables, reports and illustrations regenerated in memory",flush=True)


def sdk():
    answers=[a for q,a in json.loads((ROOT/"examples/cues.json").read_text())]
    records={
        "go-default":("ollama-go",16,18,[400,404],0),
        "go-ordered":("ollama-go",16,18,[400,404],32),
        "javascript":("ollama-js",4,6,[404],0),
        "python":("ollama-python",16,19,[400,404],0),
    }
    upstream=engine=None
    for file,(client,n,done,codes,slack) in records.items():
        r=json.loads((RESULTS/"clients"/(file+".json")).read_text())
        s=r["metrics"]
        require(r["transport"]=="inherited" and r["client"]==client and r["streams"]==n,
                "unexpected client or transport")
        require(r["answers"]==answers[:n] and r["error_codes"]==codes,"different SDK answers")
        require({k.lower() for k in r["api"]}>={"generate","chat","list"},"incomplete SDK record")
        require(s["completed"]==done and s["rejected"]==len(codes) and
                s["failures"]==s["cancelled"]==0,"SDK counters differ")
        require(s["sweep_turns"]==slack and 0<s["max_turn_gap"]<=s["turn_gap_limit"]==n+slack,
                "SDK service bound exceeded")
        require(0<s["decode_shared_reads"]<=s["decode_misses"],"missing shared decode")
        if client=="ollama-go":
            require(r["version"]=="0.40.22" and r["nonstreamed"]==2,"unexpected Go client")
            if upstream is None:
                upstream,engine=r["upstream"],r["engine"]
            require(r["upstream"]==upstream and r["engine"]==engine,"Go sources or runtime changed")
    print("checked recorded answers, errors, counters and service bounds for three SDKs",flush=True)


def inventory():
    # These counts include repeated experiments on the same small workload.
    # Restrict input names so an unrelated output file cannot inflate totals.
    expected={"cues":192,"paired":224,"guarded":448,"q4":448,"chat":448,"uncached":128,
              "ranges/disk":512,"ranges/cache":128,"layout/disk":256,"layout/cache":64,
              "layout/confirm":256,"orders/disk":256,"orders/cache":80,"q4-control":256}
    samples=Counter()
    targets=json.loads((ROOT/"examples/cues.json").read_text())
    for profile,count in expected.items():
        folder=RESULTS/profile
        names=["main.jsonl"] if profile in ("cues","paired","guarded","q4","chat","uncached") else ["trials.jsonl"]
        if profile=="uncached":names.append("supplement.jsonl")
        if profile in ("cues","paired","guarded","q4","chat"):names.append("tuning.jsonl")
        observed=0
        for name in names:
            calibration=name=="tuning.jsonl"
            keys=list(range(24,32)) if calibration else list(range(24))
            with (folder/name).open() as f:
                for line in f:
                    r=json.loads(line)
                    stats=r["stats"]
                    entries=sorted(r["samples"],key=lambda s:s["task"])
                    require([q["task"] for q in entries]==keys,"incorrect sample partition")
                    for q,k in zip(entries,keys,strict=True):
                        cue,answer=targets[k]
                        require(q["text"]==answer and q["tokens"]==len(answer.encode())
                                and q["prefill"]==len((cue+":").encode())+(19 if profile=="chat" else 0),
                                "incorrect response")
                    require(stats["completed"]==len(keys) and
                            stats["accepted_tokens"]==sum(q["tokens"] for q in entries),"token totals differ")
                    require(not any(stats.get(k,0) for k in ("cancelled","failures","rejected")),
                            "incomplete trial")
                    group="calibration" if calibration else "evaluation"
                    samples[group]+=len(entries)
                    samples[group+" trials"]+=1
                    if not calibration:observed+=1
        require(observed==count,"incomplete "+profile)
    require(samples["calibration trials"]==688,"calibration coverage changed")
    print(f"{samples['evaluation trials']:,} timed Cues trials with {samples['evaluation']:,} checked answers. "
          f"Separately checked {samples['calibration']:,} answers from {samples['calibration trials']} calibration trials.")


def links():
    files=[ROOT/"README.md",ROOT/"NOTICE.md",*(ROOT/"docs").glob("*.md"),*RESULTS.rglob("*.md")]
    count=0
    for file in files:
        for target in re.findall(r"\]\(([^()]+)\)",file.read_text()):
            if target.startswith(("https://","http://","#")):continue
            rel=target.split("#")[0]
            dest=(file.parent/rel).resolve()
            require(dest.is_relative_to(ROOT) and dest.exists(),f"missing local link in {file.name}: {target}")
            count+=1
    print(count,"relative Markdown targets present",flush=True)


def main():
    if sys.version_info<(3,11):raise SystemExit("Use Python 3.11 or newer")
    if not __debug__:raise SystemExit("Run without -O so all evidence assertions are active")
    timed_text=(RESULTS/"language/performance").is_dir()
    for script in ("replay","lookahead","draft_replay","extents","sweep_replay","meetings","retention","holdout","shadow",
                   "controller","deadline","diagnostics","feedback_replay","feedback_decisions","ready_replay","route_lab","decision_examples","decision_graphs","audit_input","prompt_replay","trace_sources","selection_replay","recorded_routes","pair_proof","pair_receipts","lifetime_paths","load_limits","slot_page",
                   "rank_index","lead","dispatch","frontier_sources","order_study","progress","progress_live","live_feedback","cache_bound","wave_optimum","service_model","mixed_results","task_delays","storage","capacity","capacity_runner","benchmark","chat_benchmark","evidence",
                   "range_results","layout_results","order_results","control_results","graph_evidence","sharing","probe","churn","prefill","templates","explore","recall","swatch_plan","swatch_results","neon","effect_plot","consumer_bounds","runtime_plan","runtime_results",
                   "sampled_peak","language","language_runs","verification","branch_budget","decode_churn","language_figure",
                   "capacity_calibration","path_bounds","joint_paths","language_io","language_results"):
        args=[sys.executable,"-B","-E","-S","tests/"+script+".py"]
        if script=="live_feedback":args+=["--check","results/graphs/live-feedback.json"]
        if script=="sharing":args+=["--check","results/sharing/reads.json"]
        if script=="probe":args+=["results/sharing/probe.json"]
        if script=="churn":args+=["--check","results/sharing/churn.json"]
        if script=="prefill":args+=["--check","results/prefill"]
        if script=="templates":args+=["--check","results/prefill/templates.json"]
        if script=="effect_plot":args+=["results/runtime"]
        if script=="language_results" and not timed_text:continue
        if script in ("effect_plot","language_io","language_results") and timed_text:args+=["results/language/performance"]
        if script=="capacity_calibration":args+=["--stored","results/capacity/calibrated"]
        if script=="language":args+=["--folder","results/language","--neon"]
        if script in ("verification","branch_budget"):args+=["--stored","results/language"]
        if script in ("decode_churn","language_figure","joint_paths"):args+=["results/language"]
        if script=="recall":args+=["--check","results/swatch/recall.json"]
        subprocess.run(args,check=True,cwd=ROOT)
    subprocess.run([sys.executable,"-B","-E","-S","tests/live_feedback.py","--check",
                    "results/graphs/filtered-feedback.json"],check=True,cwd=ROOT)
    subprocess.run([sys.executable,"-B","-E","-S","tests/live_feedback.py","--check",
                    "results/graphs/deadline-feedback.json"],check=True,cwd=ROOT)
    subprocess.run([sys.executable,"-B","-E","-S","tests/live_feedback.py","--check",
                    "results/graphs/ready-feedback.json"],check=True,cwd=ROOT)
    for name in ("adaptive-churn", "uncached-churn", "ready-adaptive-churn", "ready-uncached-churn"):
        subprocess.run([sys.executable,"-B","-E","-S","tests/adaptive_churn.py","--check",
                        "results/graphs/"+name+".json"],check=True,cwd=ROOT)
    subprocess.run([sys.executable,"-B","-E","-S","tests/graph_evidence.py","results/neon/cases.json"],
                   check=True,cwd=ROOT)
    reports()
    sdk()
    links()
    inventory()


if __name__=="__main__":
    main()
