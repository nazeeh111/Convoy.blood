"""Cross-check the mixed controller trials from first principles, without a model.

The published runner validates text on the wire. These checks reconstruct
which tasks ran and which answers and route counts were required, plus
pairing, tail statistics, omissions, cache direction and report cells.
"""
from __future__ import annotations

from collections import defaultdict
from fractions import Fraction
import csv
import hashlib
import json
import math
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"bench"))

FIXED = [f"fixed-{width}-{pause}" for width in range(1, 5) for pause in (0, 100)]
ORDERED = [f"deadline-{width}-{pause}" for width in range(1, 5) for pause in (0, 100)]


def fingerprint(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def read(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def percentile(values, pct):
    return sorted(values)[math.ceil(len(values)*pct/100)-1]


def score(blocks):
    phases = [q for trial in blocks for q in trial]
    samples = [p for phase in phases for p in phase["samples"]]
    latencies = [p["elapsed_ns"] for p in samples]
    elapsed = sum(phase["elapsed_ns"] for phase in phases)
    summary = dict(elapsed_ns=elapsed, p95_ns=percentile(latencies, 95),
                   p99_ns=percentile(latencies, 99), slowest_ns=max(latencies))
    return summary, latencies


def effects(groups, controls, omitted=None):
    summaries = {arm:score([v for i, v in enumerate(group) if i!=omitted])[0] for arm, group in groups.items()}
    changes = {}
    for key, actual in summaries["adaptive"].items():
        best = min(controls, key=lambda arm: summaries[arm][key])
        other = summaries[best][key]
        improvement = Fraction(100*(other-actual), actual if key=="elapsed_ns" else other)
        changes[key] = best, float(improvement)
    return changes


def check_feedback(groups, scope, n, report):
    """Independently recover the displayed changes relative to ordinary feedback."""
    heading = "Streaming HTTP" if scope == "http" else "Direct engine"
    part = report.split(f"## {heading} at {n} lanes\n", 1)[1].split("\n## ", 1)[0]
    keys = ("elapsed_ns", "p95_ns", "p99_ns", "slowest_ns")
    pooled, *omissions = [effects(groups, ["stall-only"], drop) for drop in (None, *range(4))]
    labels = ("Throughput", "p95 improvement", "p99 improvement", "slowest improvement")
    for i, key in enumerate(keys):
        if i != 2:
            assert f"{labels[i]} {pooled[key][1]:+.1f}%" in part
        values = [record[key][1] for record in omissions]
        label = "throughput change" if i == 0 else labels[i]
        assert f"{label} at {min(values):+.1f}% to {max(values):+.1f}%" in part
    if scope == "http":
        for arm, name in (("adaptive", "Adaptive"), ("stall-only", "Feedback only")):
            phases = [p for block in groups[arm] for p in block[2:]]
            metrics = ("fetches", "read_batches", "layer_turns", "adaptive_ready_groups",
                       "adaptive_ready_keys", "adaptive_wait_calls")
            total = [sum(p["metrics"][k] for p in phases) for k in metrics]
            time = sum(p["elapsed_ns"] for p in phases)/1e6
            assert f"| Second half | {name} | {time:,.1f} | " + " | ".join(f"{v:,}" for v in total) + " |" in part
            if arm == "adaptive":
                assert total[-1] == 0


def check_file(path, oracle):
    doc = json.loads(path.read_text())
    assert doc["cap"] == dict(enforced=False, required=False, memory_max=None, swap_off=False)
    ref = oracle["references"]["language"]
    assert len(ref) == 16 and all(len(r["token_ids"]) == 8 for r in ref)
    # The cap is six here. Two fewer emitted inputs means two fewer
    # complete sets of three decoder layers. Prefill stays intact.
    six = [dict(token_ids=q["token_ids"][:6], layers=q["layers"][:-6], routes=q["routes"][:-6]) for q in ref]
    ranks = [sum(map(len, q["routes"])) for q in six]
    data = doc["comparison"]
    cfg, summary = data["settings"], data["summary"]
    assert cfg["model"] == oracle["models"]["language"] and cfg["model_bytes"] == 1525408
    assert cfg["oracle"] == oracle["oracle"] and cfg["native"] == oracle["native"]
    assert cfg["controller"] == oracle["binary"] and cfg["route_digest"] == fingerprint(six)
    assert cfg["tasks_digest"] == oracle["prompts"] and cfg["accepted"] == [6]*16 and cfg["ranks"] == ranks
    assert cfg["cache_method"] == "F_NOCACHE" and cfg["system"] == "Darwin" and cfg["arch"] == "arm64"
    assert cfg["sync"] and cfg["layout"] == "planes" and cfg["width"] == cfg["slots"] == 4
    assert cfg["ctx"] == 256 and cfg["batch"] == 32 and cfg["sweep_turns"] == 0 and cfg["window_us"] == 100
    assert cfg["repeats"] == 4 and cfg["tokens"] == 6
    assert doc["audit"]["checked_ranks"] == sum(ranks) and doc["audit"]["token_ids"] == 96
    assert not summary["passes_numeric_checks"] and summary["default"] == "fixed"
    ordered = oracle["schema"] in (2, 3)
    immediate = oracle["schema"] == 3
    assert cfg.get("ready_groups", False) is doc["plan"].get("ready_groups", False) is immediate
    assert cfg.get("deadline_grid", False) is doc["plan"].get("deadline_order", False) is ordered
    controls = FIXED+ORDERED if ordered else FIXED
    arms = controls+(["stall-only"] if immediate else [])+["adaptive"]
    n = cfg["lanes"]
    assert n in (8, 16)
    by = {s:defaultdict(list) for s in ("engine", "http")}
    mixed = switches = responsive = count = 0
    trials = iter(data["trials"])
    for block in range(4):
        tasks = list(range(16))
        random.Random(82107+block).shuffle(tasks)
        a, b = tasks[:n], tasks[n:] or tasks
        sequence = [a, b, a, b]
        plan = [(s, k) for s in by for k in arms]
        random.Random(32191+block).shuffle(plan)
        for scope, policy in plan:
            row = next(trials)
            assert (row["repeat"], row["scope"], row["policy"]) == (block, scope, policy)
            phases = row["phases"]
            by[scope][policy].append(phases)
            expected = sequence if scope=="http" else [a+b+a+b]
            for phase, order in zip(phases, expected, strict=True):
                m, samples = phase["metrics"], phase["samples"]
                assert phase["cgroup"] is None and len(samples)==m["completed"]==len(order)
                assert all(p["tokens"]==6 and 0 < p["first_ns"] <= p["elapsed_ns"] for p in samples)
                assert m["accepted_tokens"] == 6*len(order) and m["rank_outputs"] == sum(ranks[i] for i in order)
                assert [p["task"] for p in samples] == order
                assert 0 < m["max_turn_gap"] <= m["turn_gap_limit"] == n
                assert m["fetches"]*49152 == m["expert_bytes"]
                assert m["fetches"]+m["hits"] == m["dispatches"] <= m["rank_outputs"]
                assert m["read_batches"]+m["merged_fetches"] == m["fetches"]
                assert m["overlapped_read_ns"] == 0
                if ordered:
                    assert m["deadline_order"] is (policy not in FIXED)
                    assert m["adaptive_recovered_ns"]+m["adaptive_filtered_ns"] <= m["adaptive_stall_ns"]
                    assert 0 <= m["tight_turns"] <= (m["owner_turns"] if policy not in FIXED else 0)
                    if policy in controls:
                        assert m["layer_turns"] == (m["owner_turns"] if policy in ORDERED else 0)
                if immediate:
                    assert m["ready_groups"] is (policy == "adaptive")
                    assert 0 <= m["adaptive_ready_groups"] <= m["adaptive_grouped_reads"]
                    assert m["adaptive_ready_groups"] <= m["adaptive_ready_keys"] <= m["merged_fetches"]
                    if policy == "adaptive":
                        assert m["layer_turns"] == m["owner_turns"]
                    else:
                        assert not m["adaptive_ready_keys"]
                if policy not in controls:
                    assert 1 <= m["adaptive_span"] <= m["adaptive_peak_span"] <= 4
                    assert m["adaptive_stall_ns"] == m["read_ns"] <= m["adaptive_active_ns"]
                else:
                    assert m["fetches"] <= int(policy.split("-")[1])*m["read_batches"]
                    assert m["adaptive_wait_calls"] == m["adaptive_span"] == 0
                count += len(order)
                if scope=="http":
                    assert phase["elapsed_ns"]==max(s["elapsed_ns"] for s in samples)
            if scope=="http":
                met = [p["metrics"] for p in phases]
                disk = [m["process_disk_read_bytes"] for m in met]
                mixed += sum(disk[:2]) >= 2*sum(disk[2:]) and sum(disk[:2]) > 0
                if policy=="adaptive":
                    switches += all(any(r[k] for r in met) for k in ("adaptive_increases", "adaptive_decreases"))
                    responsive += (any(r["adaptive_slow_windows"] and r["adaptive_grouped_reads"] for r in met[:2])
                                   and met[-1]["adaptive_wait_calls"]==0 and met[-1]["adaptive_span"]==1 and
                                   met[-1]["adaptive_fast_windows"]>0)
    assert next(trials, None) is None and count == 8*len(arms)*4*n
    assert summary["servers"] == 4*len(arms) and mixed == summary["observed_io_contrast"]
    assert summary["reversed_width"]==switches and summary["cold_groups_warm_no_wait"]==responsive
    for scope, groups in by.items():
        item = summary["results"][scope]
        if immediate:
            check_feedback(groups, scope, n, (path.parent/"REPORT.md").read_text())
        assert set(groups) == set(item["arms"]) == set(arms)
        for arm, blocks in groups.items():
            scores, _ = score(blocks)
            values = item["arms"][arm]
            assert all(values[k]==v for k, v in scores.items())
            assert values["tasks"] == 16*n and values["accepted_tokens"] == 96*n
            assert math.isclose(values["tasks_per_hour"], 16*n*3.6e12/scores["elapsed_ns"])
            metrics = [q["metrics"] for trial in blocks for q in trial]
            assert values["peak_rss_bytes"] == max(m["peak_rss_bytes"] for m in metrics)
            for field, key in (("drive_reads_per_token", "device_read_ops"),
                               ("process_read_bytes_per_token", "process_disk_read_bytes"),
                               ("expert_loads_per_token", "fetches"), ("read_batches_per_token", "read_batches")):
                assert values[field] == sum(m[key] for m in metrics)/(96*n)
        for key, (winner, change) in effects(groups, controls).items():
            assert item["best_fixed"][key] == winner and math.isclose(item["advantage_pct"][key], change)
        for drop, record in enumerate(item["omit_each_block_pct"]):
            assert drop < 4
            for key, (_, change) in effects(groups, controls, drop).items():
                assert math.isclose(record[key], change)
        assert len(item["omit_each_block_pct"])==4
        latency = score(groups["adaptive"])[1]
        control = score(groups[item["best_fixed"]["elapsed_ns"]])[1]
        rel = [x/y for x, y in zip(latency, control, strict=True)]
        assert item["matched_to_rate_winner"] == dict(pairs=len(rel), slower=sum(r>1 for r in rel),
                                                      p95_ratio=percentile(rel, 95), worst_ratio=max(rel))
    print(n, "lanes,", count, "timed replies, all fixed winners and omissions recomputed")
    return doc


def matched_rows(doc, scope):
    data = doc["comparison"]
    name = data["summary"]["results"][scope]["best_fixed"]["elapsed_ns"]
    n = data["settings"]["lanes"]
    for rep in range(4):
        blocks = {r["policy"]:r for r in data["trials"] if r["scope"]==scope and r["repeat"]==rep}
        def flatten(arm):
            return [s for phase in blocks[arm]["phases"] for s in phase["samples"]]
        for j, (target, fixed) in enumerate(zip(flatten("adaptive"), flatten(name), strict=True)):
            assert target["task"] == fixed["task"]
            task = target["task"]
            yield [scope,n,rep+1,j//n+1,j%n+1,task+1,"chat" if task%2 else "generate",
                   scope=="http" and j<2*n,name,6,target["first_ns"],fixed["first_ns"],
                   target["elapsed_ns"],fixed["elapsed_ns"],target["elapsed_ns"]-fixed["elapsed_ns"]]


def check(folder, receipts, oracle):
    import mixed_report
    docs = [check_file(path, oracle) for path in receipts]
    for key, text in mixed_report.outputs(docs).items():
        assert (folder/key).read_text() == text
    expected = [list(map(str,row)) for doc in docs for scope in ("http","engine")
                for row in matched_rows(doc, scope)]
    with (folder/"pairs.csv").open() as f:
        assert list(csv.reader(f))[1:] == expected
    arms = {1:9, 2:17, 3:18}[oracle["schema"]]
    assert len(read(folder/"waves.csv")) == 16*arms*len(docs)
    assert len(read(folder/"effects.csv")) == 8*len(docs)
    for scope in ("engine", "server"):
        assert len(read(folder/(scope+".csv"))) == arms*len(docs)
    print("All mixed-workload reports and raw per-request counters agree.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Keep assertions enabled")
    root = ROOT/"results"
    audits = {name:json.loads((root/"graphs"/filename).read_text()) for name,filename in (
        ("first", "live-feedback.json"), ("filtered", "filtered-feedback.json"),
        ("deadline", "deadline-feedback.json"), ("ready", "ready-feedback.json"))}
    for k in ("models", "references", "native", "oracle", "prompts"):
        assert all(a[k] == audits["first"][k] for a in audits.values())
    assert len({a["binary"] for a in audits.values()}) == len(audits)
    if len(sys.argv)>1:
        inputs = [Path(p) for p in sys.argv[2:]]
        binary = json.loads(inputs[0].read_text())["comparison"]["settings"]["controller"]
        audit, = (d for d in audits.values() if d["binary"] == binary)
        check(Path(sys.argv[1]), inputs, audit)
    else:
        common = None
        harness = {}
        for name, audit in audits.items():
            folder = root/"adaptive"/name
            paths = [folder/f"mixed-{n}.json" for n in (8,16)]
            check(folder, paths, audit)
            for n, path in zip((8,16),paths,strict=True):
                cfg = json.loads(path.read_text())["comparison"]["settings"]
                assert cfg.pop("lanes") == n and cfg.pop("controller") == audit["binary"]
                if common is None:
                    common = cfg
                if name in ("deadline", "ready"):
                    settings = dict(common, deadline_grid=True, harness=harness.setdefault(name, cfg["harness"]))
                    if name == "ready":
                        settings["ready_groups"] = True
                    assert cfg == settings
                else:
                    assert cfg == common
