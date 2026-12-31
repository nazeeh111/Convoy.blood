"""Validate and compare cold-wave replay of public prompt and decoder routes.

No network or model required. Pass --routes only to check against pinned
external input bytes. Arithmetic is exact until display.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import io
import json
from pathlib import Path
import sys

import routed_work as run
from pressure import require

ROOT = Path(__file__).resolve().parents[1]
SUITES = ("whole", "starts", "levels")
FIXED = [name for name, arm in run.ARMS.items() if not arm["adaptive"]]
TIMES = ("elapsed", "p95", "slowest", "last_prompt")
SHARES = ("all_shared", "prompt_shared", "decoder_shared", "mixed", "single_repeat", "largest")
COUNTS = ("ranks", "records", "loads", "batches", "hits", "waits", "immediate", "peak", "increases",
          "decreases", "gap", "tasks", "elapsed", "read_ns", "wait_ns", "idle_ns")
FIELDS = ("model", "lanes", "offset", "profile", "policy", "trace", "events",
          "positions", "prompt", "first", "finish", "shared", *COUNTS)
TOTALS = {"olmoe": (724, 4343), "granite": (162, 192)}


def validate_record(r, case):
    require(set(r) == set(FIELDS) and set(r["shared"]) == set(SHARES), "different receipt fields")
    numbers = [r[k] for k in (*COUNTS,"lanes","offset")] + list(r["shared"].values())
    for field in ("positions","prompt","first","finish"):
        require(isinstance(r[field], list), "missing lane data")
        numbers.extend(r[field])
    require(all(type(x) is int and x >= 0 for x in numbers), "invalid integer count")
    run.validate(r, case)
    arm = run.ARMS[r["policy"]]
    require(r["shared"]["largest"] > 0 and r["gap"] <= r["lanes"], "invalid batch or deadline")
    require(all(len(r[k]) == 64 for k in ("trace","events")), "invalid fingerprint")
    if r["profile"] == "warm":
        require(r["read_ns"] == 400*(r["batches"] + r["loads"]), "warm clock mismatch")
    if arm["adaptive"]:
        require(1 <= r["peak"] <= arm["width"] and
                1 <= 1+r["increases"]-r["decreases"] <= r["peak"], "impossible width history")
    else:
        require(not any(r[k] for k in ("increases","decreases","peak","immediate")), "fixed width changed")
    if not arm["window"] or (arm["adaptive"] and r["profile"] == "warm"):
        require(r["waits"] == r["wait_ns"] == 0, "unexpected grace period")


def load(folder, routes=None, *, current=False):
    docs = {}
    templates = {}
    starts = {}
    base = None
    for suite in SUITES:
        path = folder/(suite+".json")
        require(path.is_file() and path.stat().st_size <= 2<<20, "missing or oversize receipt")
        raw = path.read_bytes()
        doc = json.loads(raw)
        require(run.checkpoint.line(doc) == raw, "noncanonical or duplicate field")
        require(set(doc) == {"schema","controller","sources","inputs","suite","slots","window_us","trials"}
                and doc["schema"] == 1 and doc["suite"] == suite and doc["slots"] == 8
                and doc["window_us"] == 100, "unexpected replay configuration")
        identity = (doc["controller"], doc["sources"], doc["inputs"])
        if base is None:
            base = identity
            require(set(doc["sources"]) == set(run.DRIVERS) and
                    doc["inputs"] == {k:v[1] for k,v in run.INPUTS.items()}, "different drivers or traces")
            for h in [doc["controller"], *doc["sources"].values()]:
                require(len(h) == 64 and len(bytes.fromhex(h)) == 32, "missing source hash")
            if current:
                require(doc["sources"] == {k:run.digest(ROOT/k) for k in run.DRIVERS}, "driver bytes differ")
        require(identity == base, "suites use different drivers, inputs or binaries")
        cases = list(run.plan(suite))
        require(len(cases) == len(doc["trials"]), "incomplete receipt")
        for case, r in zip(cases, doc["trials"], strict=True):
            validate_record(r, case)
            m,n,offset,price,policy = case
            full = suite == "whole"
            key = full,m,n,offset
            fingerprint = {field:r[field] for field in ("trace","tasks","positions","prompt")}
            require(fingerprint == templates.setdefault(key,fingerprint), "unequal work across policies")
            if not full:
                require(all(s-p == 4 for s,p in zip(r["positions"][:r["tasks"]],r["prompt"])),
                        "incorrect decoder prefix")
                complete = templates[True,m,run.MODELS[m][1],offset]
                require(r["prompt"] == complete["prompt"][:n], "different prompt cohort")
            if suite == "starts":
                starts[case] = r
            if suite == "levels" and n == run.MODELS[m][1]:
                require(r == starts[case], "repeat at maximum concurrency differs")
        docs[suite] = doc
    for name,(count,_) in run.MODELS.items():
        group = [r for r in docs["whole"]["trials"] if r["model"] == name]
        prompt = sum(sum(r["prompt"]) for r in group)
        tokens = sum(sum(r["positions"]) for r in group)
        require(sum(r["tasks"] for r in group) == count and (prompt, tokens-prompt) == TOTALS[name],
                "incorrect model coverage")
        if routes is not None:
            for full in (True, False):
                data = run.traces(routes, name, None if full else 4)
                for (all_steps,m,n,j), meta in templates.items():
                    if all_steps == full and m == name:
                        require(meta == run.fingerprint(data,n,j), "unmatched input bytes")
    return docs


def aggregate(rows):
    """Waves execute in sequence. Completion times are relative to each lane's arrival."""
    first, finish = [], []
    for r in rows:
        first.extend(r["first"][:r["tasks"]])
        finish.extend(r["finish"][:r["tasks"]])
    finish.sort()
    metrics = {k:sum(r[k] for r in rows) for k in COUNTS if k not in ("gap","peak")}
    metrics.update({k:max(r[k] for r in rows) for k in ("gap","peak")})
    metrics.update({k:sum(r["shared"][k] for r in rows) for k in SHARES if k != "largest"})
    metrics.update(largest=max(r["shared"]["largest"] for r in rows),
                   p95=finish[(95*len(finish)-1)//100], slowest=finish[-1], last_prompt=max(first))
    return metrics


def summarize(docs):
    grid = defaultdict(list)
    for suite in SUITES:
        for r in docs[suite]["trials"]:
            k = (suite,r["model"],r["lanes"],r["profile"],r["policy"])
            grid[k].append(r)
    return [dict(suite=s, model=m, lanes=n, profile=p, policy=a, waves=len(rows), **aggregate(rows))
            for (s,m,n,p,a),rows in grid.items()]


def compare(summary):
    """Use a different fixed winner for each objective. Ties keep grid order."""
    groups = defaultdict(dict)
    for r in summary:
        if r["suite"] == "starts":
            groups[r["model"],r["lanes"],r["profile"]][r["policy"]] = r
    for (m,n,price), arms in groups.items():
        require(arms.keys() == run.ARMS.keys(), "incomplete policy grid")
        a = arms["adaptive"]
        item = dict(model=m, lanes=n, profile=price)
        for k in TIMES:
            best = min(FIXED, key=lambda name: arms[name][k])
            item[k+"_winner"] = best
            item[k+"_fixed"] = arms[best][k]
            item[k+"_stall"] = arms["stall-only"][k]
            item[k+"_adaptive"] = a[k]
        yield item


def wins(row, other="fixed"):
    return (row["elapsed_adaptive"] < row["elapsed_"+other] and
            all(row[k+"_adaptive"] <= row[k+"_"+other] for k in ("p95","slowest")))


def csv_file(rows):
    f = io.StringIO()
    w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return f.getvalue()


def difference(row, k, control):
    actual, base = row[k+"_adaptive"], row[k+"_"+control]
    if actual == base:
        return "tie"
    delta = 100*(actual-base)/base
    return f"{delta:+.2f}%" if abs(delta) >= 0.005 else f"{delta:+.3g}%"


def markdown(docs, summary, effects):
    trials = [q for d in docs.values() for q in d["trials"]]
    runs = len(trials)
    events = sum(r["records"] for r in trials)
    total = sum(r["ranks"] for r in trials)
    lines = [
        "# How does immediate grouping handle prompt work?",
        "",
        f"The compiled scheduler and independent replay matched **{events:,} events** in {runs} runs, "
        f"including {total:,} rank destinations across repeated workloads. "
        "Every scheduled request received service within one turn per lane. "
        "These are recorded expert selections and synthetic clocks. There is no token generation, "
        "hardware timing or physical read measurement here.",
        "",
        "## All recorded positions",
        "",
        "Each wave starts with eight empty slots. These four waves run the adaptive policy once "
        "under the cost-per-read clock. The last OLMoE wave has four requests and twelve vacant lanes.",
        "",
        "| Source | Requests | Positions | Ranks | Loads | Shared | Two prompts | Two decoders | Mixed | Single repeat |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for r in docs["whole"]["trials"]:
        measures = [r["tasks"], sum(r["positions"]), r["ranks"], r["loads"]]
        measures += [r["shared"][k] for k in SHARES[:-1]]
        lines.append("| " + r["model"] + " | " + " | ".join(f"{v:,}" for v in measures) + " |")
    lines.extend([
        "",
        "A shared load served at least two requests. Prompt, decoder and mixed columns can overlap. "
        "A single repeat served multiple positions of only one request. Two decoder consumers alone "
        "cannot establish distinct generated text.",
        "",
        "## Prompt and first four decoder inputs",
        "",
        "Use the entire prompt and exactly four recorded decoder inputs from each request. "
        "Compare cyclic and deadline order, widths one through four and grace of 0 or 100 μs. "
        "Each fixed column uses its own winner across the 16 settings. "
        "The other control uses stall feedback alone. All times start at the same simulated arrivals.",
        "",
        "Negative differences favor immediate grouping. A win means a strictly shorter total time "
        "and no increase at p95 or the slowest request. Last prompt reports the separate maximum "
        "time to finish prompt ranks. It excludes sampling and HTTP delivery.",
        "",
        "| Source | Price | Total vs fixed | p95 vs fixed | Slowest vs fixed | Last prompt vs fixed | Total vs feedback | Slowest vs feedback |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"])
    for row in effects:
        cells = [row["model"],row["profile"]] + [difference(row,k,"fixed") for k in TIMES]
        cells += [difference(row,k,"stall") for k in ("elapsed","slowest")]
        lines.append("| " + " | ".join(cells) + " |")
    lines.extend([
        "",
        f"Immediate grouping won **{sum(map(wins,effects))} of {len(effects)}** comparisons against the "
        f"fixed winners and **{sum(wins(row,'stall') for row in effects)} of {len(effects)}** against "
        "stall feedback alone. The times are unrounded for this count.",
        "",
        "## Concurrency",
        "",
        "These are prefixes of the first wave with the cost-per-read clock. The fixed control uses "
        "deadline order, width four and zero grace. It need not be the strongest setting at a given "
        "concurrency. Differences compare immediate grouping with this one control.",
        "",
        "| Source | Lanes | Ranks | Total | Slowest | Shared loads | Largest gap in turns |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"])
    indexed = {(r["model"],r["lanes"],r["policy"]):r for r in summary if r["suite"]=="levels"}
    for (m,n,policy),r in indexed.items():
        if policy != "adaptive":
            continue
        base = indexed[m,n,"deadline-4-0"]
        times = {k+"_"+p:s[k] for k in TIMES for p,s in (("adaptive",r),("fixed",base))}
        lines.append(f"| {m} | {n} | {r['ranks']:,} | {difference(times,'elapsed','fixed')} | "
                     f"{difference(times,'slowest','fixed')} | {r['all_shared']:,} | {r['gap']} |")
    lines.extend([
        "",
        "See [the method and limitations](../../../docs/prompt-traces.md), [totals by policy](summary.csv), "
        "[fixed winners and controls](effects.csv) and the runs for "
        "[whole requests](whole.json), [starts](starts.json) and [concurrency](levels.json)."])
    return "\n".join(lines)+"\n"


def outputs(docs):
    summary = summarize(docs)
    effects = list(compare(summary))
    return {"summary.csv":csv_file(summary), "effects.csv":csv_file(effects),
            "COMPARISON.md":markdown(docs,summary,effects)}


def write(folder, result, check):
    for name, data in result.items():
        path = folder/name
        if path.exists() or path.is_symlink():
            require(not path.is_symlink() and path.is_file() and path.read_bytes()==data.encode(),
                    "refusing to replace a different table")
        else:
            require(not check, "missing table")
    for name, data in result.items():
        path = folder/name
        if not check and not path.exists():
            with path.open("xb") as out:
                out.write(data.encode())
            require(path.read_bytes()==data.encode(), "different table on readback")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--routes",type=Path,help="check each cohort against these local archives")
    p.add_argument("--current",action="store_true",help="require identical source hashes")
    p.add_argument("--check",action="store_true",help="compare existing tables without writing")
    args = p.parse_args()
    try:
        docs = load(args.folder, args.routes, current=args.current)
        result = outputs(docs)
        write(args.folder, result, args.check)
    except (KeyError, TypeError, ValueError, OSError, IndexError) as e:
        p.error(str(e))
    print(result["COMPARISON.md"])
