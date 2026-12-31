"""Exercise model-independent routing, cap checks, measurement integrity and safe resumption."""
from __future__ import annotations

import argparse
import csv
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"bench"))
import doctor
import pressure
import readstudy as study


def reject(f, match=None):
    try:
        f()
    except (ValueError, FileExistsError, OSError) as err:
        assert match is None or match in str(err), err
        return
    raise AssertionError("missed invalid data")


def routes():
    # Two prompt chunks, two layers, then a single input to the decoder.
    plan = dict(context=64, top_k=2, layers=2, experts=8, effective_span=2, lanes=2)
    ref = dict(prompt_eval_count=3, token_ids=[8, 3], layers=[0, 1, 0, 1, 0, 1],
               routes=[[4, 6, 4, 7], [], [4, 6], [7, 3], [1, 3], [6, 5]])
    expected = doctor.required_routes(ref, 2, 2, plan, stock=True)
    assert expected["layers"] == [0, 0, 1, 0, 1] and expected["routes"][2] == [7, 3]
    assert doctor.required_routes(expected, 2, 2, plan, stock=False) == expected
    for i, bad in ((0, [4, 6, 7, 7]), (1, [1, 2]), (2, []), (4, [1, 8])):
        changed = deepcopy(ref)
        changed["routes"][i] = bad
        reject(lambda: doctor.required_routes(changed, 2, 2, plan, stock=True))
    changed = deepcopy(expected)
    changed["routes"][-2] = [3, 1]
    reject(lambda: doctor.compare_row(expected, dict(changed, eval_count=2), 0, 2), "layer 0, token 1, rank 1")
    for n in (1, 2):
        summary = doctor.locality([expected, changed], 2, dict(plan, lanes=n))
        assert summary == dict(decode_ranks=8, unique_keys=8//n, shared_keys=(n-1)*4, contiguous_batches=6//n)
    assert study.percentile(range(1, 101), 95) == 95
    assert study.percentile(range(1, 17), 95) == 16
    assert study.percentile(range(1, 101), 99) == 99
    for n in range(1, 17):
        groups = study.requests(n, 7)
        assert groups[:2] == groups[2:]
        assert all(len(set(row)) == len(row) == n for row in groups)
    print("Checked row shapes, empty chunks, ordering, first differing rank and 1–16-lane waves.")


def local_inputs():
    turns = [{"role": "system", "content": "Keep it short."},
             {"role": "user", "content": "東京?"}, {"role": "assistant", "content": "東京"},
             {"role": "user", "content": "λ: x \\ y\n"}]
    chat = doctor.local_task({"messages": turns}, 1)
    assert chat.body(3, True)["messages"] == turns
    assert chat.body(3, False)["prompt"] == (
        "<|im_start|>system\nKeep it short.<|im_end|>\n<|im_start|>user\n東京?<|im_end|>\n"
        "<|im_start|>assistant\n東京<|im_end|>\n<|im_start|>user\nλ: x \\ y\n<|im_end|>\n"
        "<|im_start|>assistant\n")
    for item in [None, "", " ", "\0", "π"*257, {}, {"messages": []},
                 {"messages": turns, "options": {}}, {"messages": [dict(turns[0], images=[])]},
                 {"messages": [dict(turns[0], role="function")]}, {"messages": [dict(turns[0], content=None)]},
                 {"messages": [dict(turns[0], content="x"*512)]}]:
        reject(lambda: doctor.local_task(item, 1))
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder)/"workload.json"
        args = argparse.Namespace(prompts=source)
        for payload in ('[]', '["X"]', '["X", "\\ud800"]',
                        '["X", {"messages": [], "messages": []}]', '["X", "Y"]'*2):
            source.write_text(payload)
            reject(lambda: doctor.inputs(args))
        source.write_text(json.dumps(["π"*256, {"messages": turns}]))
        assert doctor.inputs(args) == [doctor.Task("π"*256), chat]
    checked = 0
    for num in range(2, 17):
        for n in range(1, num+1):
            for rep in range(4):
                waves = study.requests(n, rep, num)
                passes = (num+n-1)//n
                assert len(waves) == 4*passes and waves == waves[:passes]*4
                assert sorted(sum(waves[:passes], [])) == list(range(num))
                assert all(len(w) == n for w in waves[:passes-1])
                assert len(waves[-1]) == (num%n or n)
                checked += 1
    print(checked, "local schedules and strict multi-turn rendering verified.")


def filters():
    old = dict(adaptive_stall_ns=60, adaptive_grace_ns=100, adaptive_wait_calls=2)
    doctor.check_filter(old, True)
    current = dict(old, adaptive_late_wakes=1, adaptive_filtered_ns=59, adaptive_wait_cooldown=0)
    doctor.check_filter(current, True)
    doctor.check_filter(dict(current, adaptive_grace_ns=0, adaptive_wait_cooldown=128), True)
    reject(lambda: doctor.check_filter(current, False))
    reject(lambda: doctor.check_filter(dict(old, adaptive_late_wakes=1), True))
    for k, value in (("adaptive_wait_cooldown", 1), ("adaptive_filtered_ns", 61),
                     ("adaptive_late_wakes", 3), ("adaptive_wait_cooldown", -1),
                     ("adaptive_filtered_ns", True)):
        reject(lambda: doctor.check_filter(dict(current, **{k:value}), True))
    # Counters accumulate, while the suspension length is a gauge that can fall.
    before = dict.fromkeys((*doctor.READ_COUNTERS, *doctor.GAUGES, *doctor.DEVICE), 0)
    before.update(current, adaptive_grace_ns=0, adaptive_wait_cooldown=120, adaptive_reads=True)
    after = dict(before, adaptive_stall_ns=150, adaptive_filtered_ns=79, adaptive_wait_cooldown=98)
    delta = doctor.difference(before, after)
    assert delta["adaptive_filtered_ns"] == 20 and delta["adaptive_wait_cooldown"] == 98
    reject(lambda: doctor.difference(before, dict(after, adaptive_filtered_ns=29)))


def budgets():
    # Neither payload nor cache ceilings are necessarily multiples of a slot.
    import random
    rng = random.Random(85113)
    for _ in range(2048):
        stride = rng.randint(10, 123456)
        fixed = rng.randint(0, 1048576)
        original = rng.randint(1, 64)
        keys = rng.randint(1, 128)
        payload = fixed + original*stride + rng.randint(0, 250*stride)
        cache = original*stride + rng.randint(0, 250*stride)
        plan = dict(slots=original, slot_bytes=stride, cache_bytes=original*stride,
                    estimated_payload_bytes=fixed+original*stride,
                    payload_limit_bytes=payload, cache_limit_bytes=cache)
        result = doctor.fit_plan(plan, keys)
        best = max(k for k in range(1,keys+1) if fixed+k*stride<=payload and k*stride<=cache)
        assert result["slots"] == best and result["fits_all"] == (best == keys)
        assert result["payload_bytes"] == fixed+best*stride
    print("2,048 partial cache budgets checked by enumerating every slot count.")


def cap_fixtures():
    # Parser fixtures only. These files never qualify as live cap evidence.
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        source = root/"placeholder"
        source.write_bytes(b"X"*1024)
        with patch.object(pressure, "cgroup_root", return_value=None):
            reject(lambda: pressure.Cap(source, required=True), "Linux cgroup")
        def put(k, data):
            (root/k).write_text(str(data)+"\n")
        put("memory.max", "max")
        put("memory.current", 380)
        put("memory.peak", 400)
        put("memory.events", "max 1\noom 0\noom_kill 0")
        put("memory.swap.max", 0)
        put("memory.swap.current", 0)
        put("cgroup.procs", os.getpid())
        put("io.stat", "9:0 rbytes=82 wbytes=30 rios=7\n9:1 rbytes=10 rios=1")
        assert pressure.device_io(root/"io.stat", "9:0") == dict(rbytes=82, rios=7)
        assert pressure.device_io(root/"io.stat", "9:2") is None
        with patch.object(pressure, "cgroup_root", return_value=root):
            reject(lambda: pressure.Cap(source, True))
            put("memory.max", 1024)
            reject(lambda: pressure.Cap(source, True), "exceed")
            put("memory.max", 512)
            put("memory.swap.max", 512)
            reject(lambda: pressure.Cap(source, True), "swap")
            put("memory.swap.max", 0)
            cap = pressure.Cap(source, True)
            assert cap.limit == 512 and cap.enforced
            reject(lambda: cap.sample(9876543), "left")
            put("memory.events", "max 4\noom 0\noom_kill 0")
            assert pressure.delta(cap.initial, cap.sample())["limit_events"] == 3
            put("memory.events", "max 4\noom 1\noom_kill 0")
            reject(lambda: pressure.delta(cap.initial, cap.sample()), "out-of-memory")
            put("memory.max", 600)
            reject(cap.sample, "limit changed")
            put("memory.max", 512)
            put("memory.swap.current", 1)
            reject(cap.sample, "swap")
    print("Rejected unlimited or drifting caps, swap, missing membership, small models and OOM.")


def sensitivity():
    # Build measurements where the rate and slowest-request winners differ.
    def trial(name, rep, interval, slow):
        sample = dict(task=0, tokens=1, elapsed_ns=slow, first_ns=1)
        metrics = {k: 0 for k in (*doctor.READ_COUNTERS, *doctor.GAUGES, *doctor.DEVICE)}
        return dict(policy=name, repeat=rep, phases=[dict(elapsed_ns=interval, samples=[sample], metrics=metrics)])
    controls = ["base", "tail", "adaptive"]
    rows = [trial(name, rep, total, maximum) for rep in range(4)
            for name, total, maximum in (("base", 10, 9), ("tail", 12, 4), ("adaptive", 9, 5))]
    a, b, gain = study.scores(rows, controls)
    assert b["elapsed_ns"] == "base" and b["slowest_ns"] == "tail"
    assert 11 < gain["elapsed_ns"] < 12 and gain["p95_ns"] == gain["slowest_ns"] == -25
    assert study.matched_tail(rows, "tail")["worst_ratio"] == 1.25
    assert study.matched_tail(rows, "base")["slower"] == 0
    def phase(value):
        return dict(metrics=dict(process_disk_read_bytes=value))
    assert not study.distinguish([phase(0)]*4)
    assert not study.distinguish([phase(100), phase(100), phase(None), phase(5)])
    assert study.distinguish([phase(100), phase(100), phase(45), phase(55)])
    print("Reconstructed independent fixed winners and rejected throughput gains with a slower tail.")


def receipt(doc):
    study.check(doc)
    config = doc["comparison"]["settings"]
    cases = list(study.schedule(config))
    trials = doc["comparison"]["trials"]
    for field, value in (("completed", 0), ("peak_rss_bytes", -1), ("rank_outputs", 0),
                         ("max_turn_gap", 50000), ("read_batches", -1)):
        bad = deepcopy(doc)
        bad["comparison"]["trials"][0]["phases"][0]["metrics"][field] = value
        reject(lambda: study.check(bad))
    bad = deepcopy(doc)
    bad["comparison"]["trials"].pop()
    reject(lambda: study.check(bad))
    bad = deepcopy(doc)
    bad["cap"]["required"] = True
    bad["cap"]["enforced"] = False
    reject(lambda: study.check(bad))
    bad = deepcopy(doc)
    bad["comparison"]["summary"]["default"] = "adaptive"
    reject(lambda: study.check(bad))
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        path = folder/"receipt.json"
        def resume(c=config):
            return study.journal(path, c, doc["cap"], cases)
        with resume() as (existing, write):
            assert not existing
            write(trials[0])
        part, = folder.iterdir()
        before = part.read_bytes()
        def attempt(c):
            with resume(c):
                pass
        reject(lambda: attempt(dict(config, tokens=config["tokens"]+1)))
        assert part.read_bytes() == before
        part.write_bytes(before[:-1])
        reject(lambda: attempt(config))
        assert part.read_bytes() == before[:-1]
        part.write_bytes(before)
        with resume() as (prefix, write):
            assert prefix == trials[:1]
            for row in trials[1:]:
                write(row)
        with resume() as (saved, _):
            assert saved == trials
        unrelated = folder/"original"
        unrelated.write_text("private")
        part.unlink()
        part.symlink_to(unrelated)
        reject(lambda: attempt(config))
        assert unrelated.read_text() == "private"
    print("Rechecked receipt, immutable prefixes, truncation, wrong settings and link refusals.")


def live(o):
    with tempfile.TemporaryDirectory() as temp:
        d = Path(temp)
        command = [ROOT/"convoy", "doctor", "--model", ROOT/"examples/cues.gguf",
                   "--binary", o.binary, "--json"]
        def run(*flags, status=0):
            p = subprocess.run([*command, *map(str, flags)], text=True, capture_output=True, timeout=3600)
            assert p.returncode == status, (status, p.returncode, p.stderr[-350:])
            return p
        plan = json.loads(run("--plan", "--payload-mib", 1).stdout)["plan"]
        assert plan["lanes"] == 3 and plan["slots"] == 2
        detailed = json.loads(run("--plan", "--compare", "--lanes", 8, "--repeats", 4).stdout)
        assert detailed["work"]["trials"] == 136 and detailed["work"]["comparison_tasks"] == 4352
        assert "audit" not in detailed and "http" not in detailed
        sweep = json.loads(run("--plan", "--compare", "--lanes", 8, "--repeats", 4, "--sweep-turns", 7).stdout)
        assert sweep["work"]["trials"] == 72 and not sweep["plan"]["deadline_order"]
        assert sweep["plan"]["turn_gap_limit"] == 15 and detailed["plan"]["deadline_order"]
        extra = json.loads(run("--plan", "--compare", "--lanes", 8, "--ready-groups", "--repeats", 4).stdout)
        assert extra["work"]["trials"] == 144 and extra["work"]["comparison_tasks"] == 4608
        assert extra["plan"]["ready_groups"] and not detailed["plan"]["ready_groups"]
        oversized = json.loads(run("--plan", "--max-audit-ranks", 20, status=3).stdout)
        assert not oversized["work"]["fits_audit"]
        rejected = json.loads(run("--plan", "--lanes", 4, "--payload-mib", 1, status=3).stdout)
        assert not rejected["plan"]["within_limits"] and "audit" not in rejected
        private = d/"inputs.json"
        marker = "private-nonpublication-canary"
        private.write_text(json.dumps([marker, "France:", "λ: x \\ y\n", "read(7)"]))
        raw = run("--lanes", 4, "--tokens", 4, "--prompts", private, "--batch", 8)
        assert marker not in raw.stdout+raw.stderr and str(d) not in raw.stdout
        result = json.loads(raw.stdout)
        assert result["http"]["streams"] == 4 and result["audit"]["checked_ranks"] > 0
        fit = json.loads(run("--fit", "--slots", 4, "--lanes", 16, "--tokens", 8).stdout)
        assert fit["fit"]["verified"] and fit["fit"]["status"] == "confirmed"
        assert fit["fit"]["slots"] == fit["fit"]["engine_loads"] == fit["fit"]["http_loads"] == 24
        assert fit["fit"]["extra_slot_bytes"] == 20*49152
        assert fit["audit"]["cache_bound"]["min_slots_no_reload"] == 17
        too_small = json.loads(run("--fit", "--payload-mib", 1, "--lanes", 2).stdout)
        assert too_small["fit"]["status"] == "over_budget" and not too_small["fit"]["verified"]
        partial = json.loads(run("--fit", "--payload-mib", 1, "--lanes", 2, "--slots", 2).stdout)
        attempt = partial["fit"]
        assert attempt["status"] == "partial" and attempt["verified"] and not attempt["fits_all"]
        assert attempt["slots"] == 6 and attempt["extra_slot_bytes"] == 4*49152
        assert attempt["engine_loads"] >= attempt["cache_bound"]["min_loads"]
        for mode, start in (("engine", "audit"), ("http", "http")):
            assert attempt[mode+"_saved"]+attempt[mode+"_loads"] == partial[start]["metrics"]["fetches"]
        limited = json.loads(run("--fit", "--cache-mib", 1, "--lanes", 16, "--slots", 4).stdout)["fit"]
        assert limited["status"] == "partial" and limited["slots"] == 21
        enough = json.loads(run("--fit", "--slots", 24, "--lanes", 4).stdout)
        assert enough["fit"]["status"] == "already_resident" and enough["fit"]["verified"]
        fallback = json.loads(run("--oracle", d/"none", "--lanes", 1, "--tokens", 4).stdout)
        assert fallback["audit"]["checked_ranks"] is None and fallback["audit"]["sharing"]["shared"] == 0
        if sys.platform == "darwin":
            refused = run("--require-hard-cap", "--out", d/"invalid", status=2)
            assert "memory.max" in refused.stderr and not (d/"invalid").exists()
        target = d/"result.json"
        p = run("--compare", "--out", target, "--scratch", d, "--read-span", 2, "--window-us", 0,
                "--reserve-gib", o.reserve_gib, "--min-free-percent", o.min_free_percent,
                "--tokens", 4, "--lanes", 2, "--slots", 3)
        assert p.stdout == target.read_text() and not target.stat().st_mode & 0o077
        assert not list(d.glob("*.parts")) and str(d) not in p.stdout
        data = json.loads(p.stdout)
        assert len(data["comparison"]["trials"]) == 10
        assert {r["policy"] for r in data["comparison"]["trials"]} == {
            "fixed-1-0", "fixed-2-0", "deadline-1-0", "deadline-2-0", "adaptive"}
        assert not data["comparison"]["summary"]["passes_numeric_checks"]
        for field, value in (("deadline_order", False), ("tight_turns", 10**9), ("layer_turns", 0),
                             ("adaptive_recovered_ns", 10**9)):
            wrong = deepcopy(data)
            arm = next(row for row in wrong["comparison"]["trials"] if row["policy"] == "deadline-1-0")
            arm["phases"][0]["metrics"][field] = value
            reject(lambda:study.check(wrong))
        wrong = deepcopy(data)
        wrong["comparison"]["settings"]["deadline_grid"] = False
        reject(lambda:study.check(wrong))
        receipt(data)
        run("--out", target, status=2)
        assert target.read_text() == p.stdout
        # Five tasks on two lanes must include the last, shorter wave in
        # each pass. Keep conversation and file contents out of all reports.
        private.write_text(json.dumps(["France:", {"messages": [
            {"role": "system", "content": marker}, {"role": "user", "content": "Name the city."},
            {"role": "assistant", "content": "東京"}, {"role": "user", "content": "Capital?"}
        ]}, "λ: x \\ y\n", {"messages": [{"role": "user", "content": "Read 7."}]}, "2 + 3 = "]))
        flags = ("--compare", "--prompts", private, "--scratch", d, "--read-span", 2,
                 "--window-us", 0, "--reserve-gib", o.reserve_gib, "--min-free-percent", o.min_free_percent,
                 "--tokens", 3, "--lanes", 2, "--slots", 4)
        plan = json.loads(run(*flags, "--plan").stdout)["work"]
        assert plan["comparison_tasks"] == 200 and plan["reference_tasks"] == 5
        local = d/"local.json"
        result = run(*flags, "--out", local)
        assert marker not in result.stdout+result.stderr and str(d) not in result.stdout
        private_doc = json.loads(local.read_text())
        assert private_doc["work"] == plan and private_doc["http"]["chat"] == 2
        receipt(private_doc)
        for r in private_doc["comparison"]["trials"]:
            expected = [2,2,1]*4 if r["scope"]=="http" else [20]
            assert [len(p["samples"]) for p in r["phases"]] == expected
        report = d/"summary"
        cmd = [ROOT/"convoy", "report", local, "--out", report]
        subprocess.run(cmd, check=True, timeout=60)
        subprocess.run([*cmd, "--check"], check=True, timeout=60)
        assert not report.stat().st_mode & 0o077 and (report/"index.html").is_file()
        assert all(marker not in p.read_text() and str(d) not in p.read_text() for p in report.iterdir())
        with (report/"pairs.csv").open() as f:
            pairs = list(csv.DictReader(f))
        assert len(pairs) == 40 and sum(p["source"]=="chat" for p in pairs) == 16
        assert all(int(p["extra_ns"])==int(p["adaptive_ns"])-int(p["fixed_ns"]) for p in pairs)
        assert len((report/"waves.csv").read_text().splitlines()) == 61
        wrong = deepcopy(private_doc)
        wrong["comparison"]["settings"]["local_chats"][0] = True
        reject(lambda: study.check(wrong), "planned work")
        wrong = deepcopy(private_doc)
        wrong["work"]["comparison_tasks"] -= 1
        reject(lambda: study.check(wrong), "planned work")
        new = json.loads(run(*flags, "--ready-groups", "--replay").stdout)
        assert new["work"]["comparison_tasks"] == 240 and new["replay"]["ready_groups"]
        receipt(new)
        for result in new["comparison"]["summary"]["results"].values():
            assert "stall-only" in result["arms"]
            assert all(k not in ("stall-only", "adaptive") for k in result["best_fixed"].values())
        for field, value in (("ready_groups", False), ("adaptive_ready_groups", 10**6),
                             ("adaptive_ready_keys", 10**6)):
            wrong = deepcopy(new)
            candidate = next(t for t in wrong["comparison"]["trials"] if t["policy"] == "adaptive")
            candidate["phases"][0]["metrics"][field] = value
            reject(lambda:study.check(wrong))
        private.write_text(json.dumps(["France:", "capital:"]))
        assert json.loads(run("--prompts", private, "--plan").stdout)["plan"]["lanes"] == 2
        run("--prompts", private, "--plan", "--lanes", 3, status=2)
    print("Verified a live plan, rejected budget, private inputs, fallback, both endpoints and a paired run.")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--live", action="store_true")
    p.add_argument("--receipt", type=Path)
    p.add_argument("--binary", type=Path, default=ROOT/"build/convoy")
    p.add_argument("--reserve-gib", type=int, default=40)
    p.add_argument("--min-free-percent", type=int, default=16 if sys.platform == "darwin" else 0)
    a = p.parse_args()
    if not __debug__:
        p.error("run without -O")
    routes()
    local_inputs()
    filters()
    budgets()
    cap_fixtures()
    sensitivity()
    if a.receipt:
        receipt(json.loads(a.receipt.read_text()))
    if a.live:
        live(a)
