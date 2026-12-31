"""Audit adaptive reads on two pinned small models, without copying weights.

The only inputs are the built-in public prompts. Reuse one independent
decoder trace per model, retaining per-read destinations so another machine
can reconstruct every divergence witness with no model or compiler.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"bench"))
from doctor import (Task, QUESTIONS, options, Cap, inspect, invoke, required_routes, compare_row,
                    common, live, validate)
from fixtures import F32, digest
from measure import guard
from read_audit import group, verify, check_routes
from readstudy import fingerprint
import checkpoint

MODELS = {"cues": F32.sha, "language": "0345eb478bc94ddf6848799b1d8b26682a12f676cad2e50a6b37ff3d0efdc9a4"}
TASKS = [Task(q, bool(i%2)) for i, q in enumerate(QUESTIONS)]
KEEP = ("completed", "accepted_tokens", "rank_outputs", "max_turn_gap", "turn_gap_limit",
        "fetches", "read_batches", "decode_shared_reads", "merged_fetches", "adaptive_wait_calls",
        "adaptive_grouped_reads", "adaptive_overlapped_groups", "adaptive_increases",
        "adaptive_decreases", "adaptive_peak_span", "adaptive_span")
EXTRA = ("pread_calls", "decode_misses", "dispatches", "hits", "additional_lanes",
         "decode_additional_lanes", "max_decoders_on_miss")
ORDER = ("owner_turns", "deadline_order", "tight_turns", "layer_turns", "adaptive_filtered_ns",
         "adaptive_recovered_ns", "adaptive_stall_ns", "adaptive_late_wakes")
READY = ("ready_groups", "adaptive_ready_groups", "adaptive_ready_keys")
FIELDS = ("prompt_eval_count", "layers", "routes", "token_ids")


def trial(o, model, ref, n):
    # Keep the original lane bound for every lane count. Vary layout
    # and overlap. Older receipts alternated sweep and cyclic control.
    args = ["--model", model, "--binary", o.binary, "--batch", 32, "--tokens", 8,
            "--ctx", 256, "--slots", 4, "--lanes", n, "--sweep-turns", 0,
            "--cache-layout", "planes" if n%4 < 2 else "slots"]
    if o.ready_groups:
        args.append("--ready-groups")
    if n%3 == 0:
        args.append("--sync")
    x = options(list(map(str, args)))
    cap = Cap(model)
    plan = inspect(x, cap)
    assert plan["within_limits"] and plan["effective_span"] == 4 and plan["slots"] == 4
    lines = [json.dumps(t.body(8, False)) for t in TASKS]
    rows, metrics = invoke([*common(x, "engine", model), "--audit"], lines, cap=cap)
    validate(metrics, x)
    for i, (expect, observed) in enumerate(zip(ref, rows, strict=True)):
        compare_row(expect, observed, i, 2)
    events = group(rows)
    proof = verify(ref, metrics, events, lanes=n, layers=3, experts=8, top=2,
                   batch=32, span=4, slack=x.sweep_turns)
    http = live(x, TASKS, rows, cap)
    assert http["streams"] == 16 and http["chat"] == 8
    fields = KEEP+ORDER+(READY if o.ready_groups else ())
    return dict(lanes=n, engine={k: metrics[k] for k in fields+EXTRA},
                http={k: http["metrics"][k] for k in fields}, proof=proof, events=events,
                actual=fingerprint([{k: row[k] for k in FIELDS} for row in rows]))


def check_case(item, ref, n, schema):
    assert item["lanes"] == n and item["actual"] == fingerprint(ref)
    turns = 32 if schema == 1 and n%2 else 0
    for key in ("engine", "http"):
        s = item[key]
        assert s["completed"] == 16 and s["accepted_tokens"] == sum(len(r["token_ids"]) for r in ref)
        assert s["rank_outputs"] == sum(len(p) for row in ref for p in row["routes"])
        assert 0 < s["max_turn_gap"] <= s["turn_gap_limit"] == n+turns
        assert 1 <= s["adaptive_span"] <= s["adaptive_peak_span"] <= 4
        assert 0 <= s["adaptive_overlapped_groups"] <= s["adaptive_grouped_reads"] <= s["merged_fetches"]
        assert s["read_batches"]+s["merged_fetches"] == s["fetches"] <= s["read_batches"]*4
        assert 0 <= s["decode_shared_reads"] <= s["fetches"]
        if schema == 3:
            assert s["ready_groups"] is True and s["layer_turns"] == s["owner_turns"]
            assert 0 <= s["adaptive_ready_groups"] <= s["adaptive_grouped_reads"]
            assert s["adaptive_ready_groups"] <= s["adaptive_ready_keys"] <= s["merged_fetches"]
            assert bool(s["adaptive_ready_groups"]) == bool(s["adaptive_ready_keys"])
            if n == 1:
                assert not s["adaptive_ready_groups"]
        if schema in (2, 3):
            assert s["deadline_order"] is True and s["turn_gap_limit"] == n
            assert 0 <= s["tight_turns"] <= s["owner_turns"] and 0 <= s["layer_turns"] <= s["owner_turns"]
            assert 0 <= s["adaptive_recovered_ns"] <= s["adaptive_stall_ns"]-s["adaptive_filtered_ns"]
            assert 0 <= s["adaptive_late_wakes"] <= s["adaptive_wait_calls"]
        if n == 1:
            assert s["decode_shared_reads"] == 0 and s["adaptive_wait_calls"] == 0
        if n%3 == 0:
            assert not s["adaptive_overlapped_groups"]
    witness = verify(ref, item["engine"], item["events"], lanes=n, layers=3,
                     experts=8, top=2, batch=32, span=4, slack=turns)
    assert item["proof"] == witness


def check(doc):
    assert doc["schema"] in (1, 2, 3) and doc["models"] == MODELS and doc["prompts"] == fingerprint(QUESTIONS)
    assert all(len(bytes.fromhex(doc[k])) == 32 for k in ("binary", "native", "oracle"))
    for name in MODELS:
        ref = doc["references"][name]
        assert len(ref) == 16
        for row, task in zip(ref, TASKS, strict=True):
            text = task.rendered().replace("<|im_start|>", "X").replace("<|im_end|>", "X").replace("zz", "X")
            assert row["prompt_eval_count"] == len(text.encode())
            assert all(0 <= x < 260 for x in row["token_ids"])
            check_routes(row, 32, 3, 8, 2)
            required_routes(row, 32, 8, dict(context=256, layers=3, experts=8, top_k=2), stock=False)
    for row, (model, n) in zip(doc["runs"], [(m, n) for m in MODELS for n in range(1, 17)], strict=True):
        assert row["model"] == model
        check_case(row, doc["references"][model], n, doc["schema"])


def produce(o):
    paths = dict(cues=o.cues, language=o.language)
    oracle = o.oracle
    suffix = "dylib" if sys.platform == "darwin" else "so"
    lib = o.binary.resolve().parent/"lib"/("libconvoy_native."+suffix)
    assert all(p.stat().st_size == F32.size and digest(p) == MODELS[k] for k, p in paths.items())
    doc = dict(schema=3 if o.ready_groups else 2, models=MODELS, prompts=fingerprint(QUESTIONS), binary=digest(o.binary),
               native=digest(lib), oracle=digest(oracle), references={})
    for model, path in paths.items():
        guard(ROOT, 0, o.min_free_percent)
        ref, _ = invoke([oracle, path, 1, 1, 32, 256, 8, 1, "--hex-prompts"],
                        [t.rendered().encode().hex() for t in TASKS], oracle=True)
        clean = [required_routes(r, 32, 8, dict(context=256, layers=3, top_k=2, experts=8), stock=True)
                 for r in ref]
        doc["references"][model] = [{k: r[k] for k in FIELDS} for r in clean]
    cases = [(name, n) for name in MODELS for n in range(1, 17)]
    def prior(i, row):
        name, n = cases[i]
        assert row["model"] == name
        check_case(row, doc["references"][name], n, doc["schema"])
    header = dict(inputs=doc.copy(), harness={name:digest(ROOT/"bench"/name) for name in
                  ("doctor.py", "readstudy.py", "pressure.py", "checkpoint.py", "read_audit.py")},
                  test=digest(Path(__file__)))
    with checkpoint.resume(o.out, header, prior) as (runs, append):
        for i in range(len(runs), len(cases)):
            name, n = cases[i]
            guard(ROOT, 0, o.min_free_percent)
            record = dict(model=name, **trial(o, paths[name], doc["references"][name], n))
            prior(i, record)
            append(record)
            runs.append(record)
            print(name, n, "lanes", record["engine"]["rank_outputs"], "ranks",
                  record["proof"]["diverged"], "post-divergence reads", flush=True)
    assert all(digest(p) == MODELS[k] for k, p in paths.items())
    assert (doc["binary"], doc["native"], doc["oracle"]) == (digest(o.binary), digest(lib), digest(oracle))
    doc["runs"] = runs
    check(doc)
    data = checkpoint.line(doc)
    assert len(data) < 1 << 20
    with o.out.open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    assert o.out.read_bytes() == data
    checkpoint.finish(o.out, header, runs)
    return doc


def summarize(doc):
    runs = doc["runs"]
    print("Verified", len(runs), "engine and HTTP pairs")
    print("Engine ranks", sum(r["engine"]["rank_outputs"] for r in runs),
          "accepted IDs", sum(r["engine"]["accepted_tokens"] for r in runs))
    print("Diverged", sum(r["proof"]["diverged"] for r in runs), "shared",
          sum(r["proof"]["shared"] for r in runs))
    for name in MODELS:
        rows = [r for r in runs if r["model"] == name]
        print(name, "16 streams per run, max gap", max(r["http"]["max_turn_gap"] for r in rows),
              "merged", sum(r["http"]["merged_fetches"] for r in rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=ROOT/"build/convoy")
    parser.add_argument("--language", type=Path)
    parser.add_argument("--cues", type=Path, default=ROOT/F32.label)
    parser.add_argument("--oracle", type=Path, default=ROOT/"build/llama-batch")
    parser.add_argument("--ready-groups", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--check", type=Path)
    parser.add_argument("--min-free-percent", type=int, default=16 if sys.platform == "darwin" else 0)
    args = parser.parse_args()
    if not __debug__ or not 0 <= args.min_free_percent <= 100 or (args.min_free_percent and sys.platform != "darwin"):
        parser.error("keep assertions enabled and choose valid guards")
    if args.check:
        doc = json.loads(args.check.read_text())
        check(doc)
    else:
        if not args.language or not args.out or not args.out.parent.is_dir() or args.out.exists() or args.out.is_symlink():
            parser.error("use --check or supply --language and a fresh --out file")
        doc = produce(args)
    summarize(doc)
