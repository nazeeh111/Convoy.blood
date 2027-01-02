"""Probe one trusted MoE locally. Never install, upload or change serving defaults."""
from __future__ import annotations

import argparse
from collections import Counter
from copy import copy
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time

from pressure import Cap, MIB, delta, identity, require
from cache_bound import diagnose
from wire import Channel
from read_audit import group as consumers, prefill_rows, verify as verify_consumers

ROOT = Path(__file__).resolve().parents[1]
QUESTIONS = (
    "If music be the food of love,",
    "What makes ice float?",
    "def triangular(n):\n    return",
    "Traduis le mot 'soleil'.",
    "SELECT count(*) FROM books WHERE",
    "Why does a prism split white light?",
    "東京の春",
    "Name a pollinating insect.",
    "To check whether two sets intersect,",
    "What comes after 2, 3, 5, 7?",
    "The captain raised a lantern and",
    "What is a stable sort?",
    "In a proof by induction, the first step is",
    "Write a haiku about frost.",
    "Copper conducts electricity because",
    "كيف يعمل القمر الصناعي؟",
)
FIELDS = ("prompt_eval_count", "token_ids", "layers", "routes")
READ_COUNTERS = (
    "completed", "accepted_tokens", "fetches", "read_batches", "read_ns", "merged_fetches",
    "expert_bytes", "hits", "dispatches", "rank_outputs", "decode_shared_reads", "owner_turns",
    "joined_during_read", "adaptive_wait_calls", "adaptive_wait_ns", "adaptive_grouped_reads",
    "adaptive_active_ns", "adaptive_stall_ns", "overlapped_read_ns", "adaptive_overlapped_groups",
    "adaptive_increases", "adaptive_decreases", "adaptive_slow_windows", "adaptive_fast_windows",
)
FILTER_COUNTERS = ("adaptive_filtered_ns", "adaptive_late_wakes")
COOLDOWN = "adaptive_wait_cooldown"
ORDER_COUNTERS = ("tight_turns", "layer_turns", "adaptive_recovered_ns")
READY_COUNTERS = ("adaptive_ready_groups", "adaptive_ready_keys")
DEVICE = ("device_read_bytes", "device_read_ops", "process_disk_read_bytes")
GAUGES = ("peak_rss_bytes", "max_turn_gap", "turn_gap_limit", "adaptive_span",
          "adaptive_peak_span", "adaptive_grace_ns", "max_first_dispatch_ns")


@dataclass(frozen=True)
class Task:
    prompt: str
    chat: bool = False
    history: tuple[tuple[str, str], ...] = ()

    def turns(self):
        return self.history or (("user", self.prompt),)

    def rendered(self):
        if self.chat:
            return "".join("<|im_start|>"+role+"\n"+body+"<|im_end|>\n"
                           for role, body in self.turns()) + "<|im_start|>assistant\n"
        return self.prompt

    def body(self, limit, stream):
        data = dict(model="convoy", stream=stream, options=dict(temperature=0, num_predict=limit))
        if self.chat and stream:
            return dict(data, messages=[dict(role=role, content=body) for role, body in self.turns()])
        return dict(data, raw=True, prompt=self.rendered())


def local_task(item, index):
    reason = f"task {index} must be a raw string or a messages object with text-only ChatML turns"
    if isinstance(item, str):
        task = Task(item)
        require(bool(item.strip()), reason)
    else:
        require(isinstance(item, dict) and set(item) == {"messages"} and
                isinstance(item["messages"], list) and 1 <= len(item["messages"]) <= 512, reason)
        history = []
        for turn in item["messages"]:
            require(isinstance(turn, dict) and set(turn) == {"role", "content"} and
                    turn["role"] in ("user", "assistant", "system") and isinstance(turn["content"], str), reason)
            history.append((turn["role"], turn["content"]))
        task = Task("", True, tuple(history))
    rendered = task.rendered()
    require("\0" not in rendered and len(rendered.encode("utf-8")) <= 512,
            f"task {index} must fit 512 rendered UTF-8 bytes and contain no NUL")
    return task


def inputs(o):
    if o.prompts:
        def strict_object(pairs):
            obj = dict(pairs)
            require(len(obj) == len(pairs), "duplicate key in local workload")
            return obj
        require(o.prompts.is_file() and o.prompts.stat().st_size <= 65536,
                "expected a small UTF-8 JSON array of local prompts")
        try:
            with o.prompts.open("rb") as f:
                raw = f.read(65537)
            require(len(raw) <= 65536, "local workload exceeds 64 KiB")
            qs = json.loads(raw.decode("utf-8"), object_pairs_hook=strict_object)
            require(isinstance(qs, list) and 2 <= len(qs) <= 16, "provide 2–16 local tasks")
            return [local_task(item, i) for i, item in enumerate(qs, 1)]
        except (UnicodeError, json.JSONDecodeError, RecursionError):
            raise ValueError("expected valid UTF-8 JSON in the local workload") from None
    count = 16 if o.compare else max(2, o.lanes)
    return [Task(q, bool(i % 2)) for i, q in enumerate(QUESTIONS[:count])]


def common(o, mode, model, *, adaptive=True, width=None, window=None, lanes=None, deadline=False, ready=None, progress=None):
    result = [o.binary, mode, "--model", model, "--lanes", lanes or o.lanes, "--ctx", o.ctx,
              "--slots", o.slots, "--batch", o.batch, "--cache-mib", o.cache_mib,
              "--payload-mib", o.payload_mib, "--cache-layout", o.cache_layout,
              "--sweep-turns", o.sweep_turns, "--timeout-ms", 1800000,
              "--read-span", o.read_span if width is None else width,
              "--window-us", o.window_us if window is None else window]
    if adaptive:
        result.append("--adaptive-reads")
        if ready is None:
            ready = getattr(o, "ready_groups", False)
        if ready:
            result.append("--ready-groups")
    if progress is None:
        progress = getattr(o, "progress_order", False)
    if progress:
        result.append("--progress-order")
    if deadline:
        require(not adaptive and not o.sweep_turns, "fixed deadline order conflicts with the selected mode")
        result.append("--deadline-order")
    if o.sync:
        result.append("--sync")
    return list(map(str, result))


def inspect(o, cap):
    room = o.payload_mib if o.plan and o.payload_mib is not None else cap.budget()
    if o.payload_mib is None:
        o.payload_mib = room
    def probe():
        p = subprocess.run(common(o, "inspect", o.model), capture_output=True, text=True, timeout=120)
        if p.returncode not in (0, 3):
            reason = p.stderr.splitlines()[:1]
            raise ValueError("GGUF inspection failed. " + (reason[0][:180] if reason else "Check the model and options"))
        data = json.loads(p.stdout)
        require(data["within_limits"] == (p.returncode == 0) and data["adaptive_reads"],
                "inspection disagrees with runtime, rebuild Convoy")
        require(data.get("ready_groups", False) is o.ready_groups, "wrong immediate grouping setting")
        return data
    plan = probe()
    require(plan.get("progress_order", False) is getattr(o, "progress_order", False),
            "wrong progress policy, rebuild Convoy")
    if not plan["within_limits"] and o.automatic_lanes and 0 < plan["max_lanes_at_context"] < o.lanes:
        o.lanes = plan["max_lanes_at_context"]
        plan = probe()
    # A high optional ceiling is harmless when the actual allocation is
    # small. Limit what the probe can allocate, not the input number.
    if plan["within_limits"] and not o.plan:
        require(plan["estimated_payload_bytes"] <= room*MIB,
                f"planned payload exceeds diagnostic headroom ({room} MiB). Use --plan to inspect only")
    return plan


def invoke(cmd, lines, *, oracle=False, cap=None):
    env = dict(os.environ)
    if oracle:
        env["CONVOY_TRACE_ROUTES"] = "1"
    with subprocess.Popen(list(map(str, cmd)), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, encoding="utf8", env=env) as p:
        try:
            if cap:
                cap.sample(p.pid)
            stdout, stderr = p.communicate("\n".join(lines)+"\n", timeout=7200)
        except BaseException:
            p.kill()
            p.wait()
            raise
    require(p.returncode == 0, f"{'stock reference' if oracle else 'engine'} exited {p.returncode}. "
            "Check model support and context length")
    rows = sorted((json.loads(s) for s in stdout.splitlines()), key=lambda r: r["id"])
    require([r["id"] for r in rows] == list(range(1, len(lines)+1)), "lost or duplicated request")
    require(bool(stderr.strip()), "missing inference metrics")
    m = json.loads(stderr.splitlines()[-1])
    require(m["completed"] == len(rows), "incomplete engine jobs. Check --ctx and prompt lengths")
    if oracle:
        return rows, m
    for i, r in enumerate(rows):
        require(r["status"] == 200 and r["body"].get("done") is True, f"engine rejected request {i+1}")
    return [r["body"] for r in rows], m


def check_filter(m, adaptive):
    # Pre-filter receipts lack all three fields. Never silently mix versions.
    fields = (*FILTER_COUNTERS, COOLDOWN)
    if not any(k in m for k in fields):
        return
    require(all(type(m.get(k)) is int and m[k] >= 0 for k in fields), "missing feedback measurements")
    require(m["adaptive_filtered_ns"] <= m["adaptive_stall_ns"] and
            m["adaptive_late_wakes"] <= m["adaptive_wait_calls"] and m[COOLDOWN] <= 128 and
            (not m[COOLDOWN] or not m["adaptive_grace_ns"]), "invalid feedback filtering or cooldown")
    require(adaptive or not any(m[k] for k in fields), "feedback active in a fixed control")


def check_order(m, adaptive, expected):
    require(all(type(m.get(k)) is int and 0 <= m[k] for k in ORDER_COUNTERS) and
            m.get("deadline_order") is expected and COOLDOWN in m, "missing or different owner rule")
    turns = m["owner_turns"]
    progress = m.get("progress_order", False)
    require(type(progress) is bool and (not progress or (expected and not m["layer_turns"])) and
            max(m["tight_turns"], m["layer_turns"]) <= (turns if expected else 0) and
            (adaptive or m["layer_turns"] == (turns if expected and not progress else 0)), "impossible owner counts")
    require(m["adaptive_recovered_ns"]+m["adaptive_filtered_ns"] <= m["adaptive_stall_ns"],
            "recovered more than the measured stall")


def check_ready(m, expected):
    require(m.get("ready_groups") is expected and all(type(m.get(k)) is int and m[k] >= 0
            for k in READY_COUNTERS), "missing immediate read counters")
    batches, keys = (m[k] for k in READY_COUNTERS)
    require(batches <= m["adaptive_grouped_reads"] and batches <= keys <= m["merged_fetches"] and
            bool(batches) == bool(keys), "invalid immediate groups")
    if expected:
        require(not m["deadline_order"] or m.get("progress_order") or m["layer_turns"] == m["owner_turns"],
                "unexpected layer order")
    else:
        require(not batches, "unexpected immediate groups")


def validate(m, o, *, adaptive=True, lanes=None, deadline=False, ready=None, progress=None):
    if progress is None:
        progress = getattr(o, "progress_order", False)
    require(m.get("progress_order", False) is progress, "wrong progress policy")
    check_filter(m, adaptive)
    if deadline or "deadline_order" in m or any(k in m for k in ORDER_COUNTERS):
        check_order(m, adaptive, deadline or progress or (adaptive and not o.sweep_turns))
    if ready is None:
        ready = adaptive and getattr(o, "ready_groups", False)
    if ready or "ready_groups" in m or any(k in m for k in READY_COUNTERS):
        check_ready(m, ready)
    require(m["turn_gap_limit"] == (lanes or o.lanes) + o.sweep_turns and
            0 <= m["max_turn_gap"] <= m["turn_gap_limit"], "owner service bound exceeded")
    require(all(m[k] == 0 for k in ("failures", "rejected", "cancelled", "active_requests",
                                     "parked_requests", "pending_ranks")), "unserved work")
    require(m["admitted"] == m["completed"] and m["adaptive_reads"] == adaptive,
            "wrong admissions or policy")
    require(m["read_batches"]+m["merged_fetches"] == m["fetches"] and
            m["fetches"]+m["hits"] == m["dispatches"] <= m["rank_outputs"], "lost work")
    if adaptive:
        require(1 <= m["adaptive_span"] <= m["adaptive_peak_span"] <= o.read_span and
                m["adaptive_grace_ns"] <= 1000*o.window_us, "adaptive limits exceeded")
        require(m["adaptive_stall_ns"] + m["overlapped_read_ns"] == m["read_ns"] and
                m["adaptive_stall_ns"] <= m["adaptive_active_ns"], "unreconciled read stall")
        require(m["adaptive_overlapped_groups"] <= m["adaptive_grouped_reads"] <= m["merged_fetches"]
                and m["adaptive_slow_windows"] + m["adaptive_fast_windows"] <= m["owner_turns"]//4,
                "incorrect adaptive accounting")


def difference(before, after):
    counters = READ_COUNTERS
    if COOLDOWN in after:
        counters += FILTER_COUNTERS
    if "deadline_order" in after:
        counters += ORDER_COUNTERS
    if "ready_groups" in after:
        counters += READY_COUNTERS
    d = {k: after[k] - (before[k] if before else 0) for k in counters}
    require(min(d.values()) >= 0, "metrics rolled back")
    for k in DEVICE:
        x = before[k] if before else 0
        d[k] = after[k]-x if after[k] >= x >= 0 else None
    d.update({k: after[k] for k in GAUGES})
    if COOLDOWN in after:
        d[COOLDOWN] = after[COOLDOWN]
        check_filter(d, after["adaptive_reads"])
    if after.get("progress_order"):
        d["progress_order"] = True
    if "deadline_order" in after:
        d["deadline_order"] = after["deadline_order"]
        check_order(d, after["adaptive_reads"], after["deadline_order"])
    if "ready_groups" in after:
        d["ready_groups"] = after["ready_groups"]
        check_ready(d, after["ready_groups"])
    return d


def required_routes(row, batch, limit, plan, *, stock):
    """Check the graph shape before dropping any zero-position callback."""
    size, top, depth = row["prompt_eval_count"], plan["top_k"], plan["layers"]
    accepted = len(row["token_ids"])
    require(0 < size <= plan["context"]-limit and 0 <= accepted <= limit,
            "prompt and generation do not fit the context")
    chunks = [min(batch, size-j) for j in range(0, size, batch)]
    decode = accepted-int(accepted == limit)
    shapes = [(n, j == len(chunks)-1) for j, n in enumerate(chunks)] + [(1, True)]*decode
    layers, routes = [], []
    index = 0
    require(len(row["layers"]) == len(row["routes"]), "incomplete graph trace")
    for n, output in shapes:
        for layer in range(depth):
            # The final MoE in an intermediate prompt chunk has no logits.
            # Stock reports a zero-row callback. Convoy dispatches no ranks.
            positions = n if layer < depth-1 else int(output)
            if not positions and not stock:
                continue
            require(index < len(row["layers"]) and row["layers"][index] == layer,
                    f"invalid layer order at graph row {index+1}")
            ids = row["routes"][index]
            require(len(ids) == positions*top, f"invalid rank count at graph row {index+1}")
            if positions:
                require(min(ids) >= 0 and max(ids) < plan["experts"] and
                        all(len(set(ids[j:j+top])) == top for j in range(0, len(ids), top)),
                        f"invalid expert choice at graph row {index+1}")
                layers.append(layer)
                routes.append(ids)
            index += 1
    require(index == len(row["routes"]), "extra graph row")
    return dict(row, layers=layers, routes=routes)


def compare_row(ref, row, i, top):
    """Locate the first differing row and rank without printing private IDs."""
    expect = len(ref["token_ids"])
    require(row["eval_count"] == expect, f"request {i+1} changed the accepted length")
    for key in FIELDS:
        if key not in ref or ref[key] == row[key]:
            continue
        reason = f"request {i+1} differs at {key}"
        if key != "prompt_eval_count":
            a, b = ref[key], row[key]
            pos = next((j for j, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
            reason += f" position {pos+1}"
            if key == "routes" and pos < min(len(a), len(b)):
                slot = next((k for k, (x, y) in enumerate(zip(a[pos], b[pos])) if x != y),
                            min(len(a[pos]), len(b[pos])))
                reason += f", layer {ref['layers'][pos]}, token {slot//top+1}, rank {slot%top+1}"
        raise ValueError(reason)


def locality(rows, batch, plan):
    """Count cold contiguous intervals *only* within aligned decode layers."""
    groups = {}
    top, layers, width = (plan[k] for k in ("top_k", "layers", "effective_span"))
    for i, r in enumerate(rows):
        start = prefill_rows(r["prompt_eval_count"], batch, layers)
        require((len(r["routes"])-start) % layers == 0, "partial decode graph")
        # Respect the actual HTTP wave size, even when multiple waves
        # reuse the same lane. A one-lane plan cannot share across tasks.
        for j, route in enumerate(r["routes"][start:]):
            require(len(set(route)) == len(route) == top and min(route) >= 0 and max(route) < plan["experts"],
                    "malformed decode ranks")
            groups.setdefault((i//plan["lanes"], j), []).append(route)
    ranks = keys = batches = shared = 0
    for seq in groups.values():
        counts = Counter(x for route in seq for x in route)
        ranks += sum(counts.values())
        keys += len(counts)
        shared += sum(v > 1 for v in counts.values())
        left, prev = 0, -2
        for k in sorted(counts):
            if not left or k != prev+1:
                batches += 1
                left = width
            prev = k
            left -= 1
    return dict(decode_ranks=ranks, unique_keys=keys, shared_keys=shared, contiguous_batches=batches)


def audit(o, tasks, plan, cap):
    # Run the oracle and adaptive process sequentially. Never keep two
    # copies of the graph live. Both consume exactly the same rendered bytes.
    lines = [json.dumps(t.body(o.tokens, False)) for t in tasks]
    stock = o.oracle.is_file()
    require(stock or not o.compare, "build the stock reference first with make baseline")
    if stock:
        ref, _ = invoke([o.oracle, o.model, 1, 1, o.batch, o.ctx, o.tokens, 1, "--hex-prompts"],
                        [t.rendered().encode().hex() for t in tasks], oracle=True, cap=cap)
    else:
        ref, _ = invoke([o.binary, "engine", "--model", o.model, "--mode", "llama", "--lanes", 1,
                         "--ctx", o.ctx, "--batch", o.batch, "--audit", "--timeout-ms", 1800000], lines, cap=cap)
        ref = [{k: row[k] for k in FIELDS[:2]} for row in ref]
    flag = "--audit-order" if o.frontier else "--audit"
    rows, m = invoke([*common(o, "engine", o.model), flag], lines, cap=cap)
    checked = []
    validate(m, o)
    for i, (r, actual) in enumerate(zip(ref, rows, strict=True)):
        if stock:
            r = required_routes(r, o.batch, o.tokens, plan, stock=True)
        actual = required_routes(actual, o.batch, o.tokens, plan, stock=False)
        compare_row(r, actual, i, plan["top_k"])
        checked.append(r if stock else actual)
        require(actual["done_reason"] == ("length" if actual["eval_count"] == o.tokens else "stop"),
                f"request {i+1} changed terminal reason")
    ranks = sum(len(ids) for row in rows for ids in row["routes"])
    tokens = sum(len(row["token_ids"]) for row in rows)
    require(ranks == m["rank_outputs"] and tokens == m["accepted_tokens"], "audit counters disagree")
    require(tokens, "every task stopped immediately, choose longer or different prompts")
    delta(cap.initial, cap.sample())
    events = consumers(rows)
    shared = verify_consumers(checked, m, events, lanes=o.lanes, layers=plan["layers"],
                              experts=plan["experts"], top=plan["top_k"], batch=o.batch,
                              span=plan["effective_span"], slack=o.sweep_turns)
    shared["largest_group"] = max((len(e["readers"]) for e in events), default=0)
    result = dict(oracle="stock llama.cpp" if stock else "unhooked single-lane graph",
                  tasks=len(tasks), token_ids=tokens, checked_ranks=ranks if stock else None,
                  observed_ranks=ranks, sharing=shared, aligned=locality(rows, o.batch, plan),
                  cache_bound=diagnose(checked, plan, m),
                  metrics=difference(None, m))
    if o.frontier:
        from frontier import from_engine
        result["frontier"] = from_engine(rows, plan, m, o.batch)
    return rows, result


@contextmanager
def service(cmd, n, stream=None):
    """Keep the same server and control channel alive across every wave."""
    with ExitStack() as stack:
        pairs = []
        for _ in range(n+1):
            a, b = socket.socketpair()
            pairs.append((stack.enter_context(a), stack.enter_context(b)))
        fds = tuple(b.fileno() for a, b in pairs)
        channels = [Channel(a, 1800) for a, b in pairs]
        argv = [*cmd, "--socket", "fd:"+",".join(map(str, fds))]
        p = subprocess.Popen(argv, pass_fds=fds, stdin=stream or subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        for _, b in pairs:
            b.close()
        try:
            require("version" in channels[-1].json("/api/version"), "server did not become ready")
            yield channels[:-1], channels[-1], p
        finally:
            for c in channels:
                c.close()
            try:
                status = p.wait(timeout=30)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
                raise ValueError("server did not stop after disconnect")
            if sys.exc_info()[0] is None:
                require(status == 0, f"server exited {status}")


def wave(pool, channels, tasks, ref, order, limit):
    """Release all clients together. Include the slowest complete HTTP body."""
    start = []
    barrier = threading.Barrier(len(order)+1, action=lambda: start.append(time.perf_counter_ns()), timeout=60)

    def receive(index, task):
        t = tasks[task]
        expected = ref[task]
        payload = t.body(limit, True)
        barrier.wait()
        response = channels[index].start("/api/chat" if t.chat else "/api/generate", payload)
        require(response.status == 200, f"request {task+1} failed with HTTP {response.status}")
        fragments, first, final = [], None, None
        for line in response:
            if not line.strip():
                continue
            event = json.loads(line)
            require(final is None and "error" not in event, "invalid or incomplete stream")
            text = event["message"]["content"] if t.chat else event["response"]
            if text and first is None:
                first = time.perf_counter_ns()
            fragments.append(text)
            if event["done"]:
                final = event
        end = time.perf_counter_ns()
        require(final is not None and "".join(fragments) == expected["response"] and
                all(final[k] == expected[k] for k in ("prompt_eval_count", "eval_count", "done_reason")),
                f"stream {task+1} differs from the audited output")
        return dict(task=task, tokens=final["eval_count"], first_ns=(first or end)-start[0],
                    elapsed_ns=end-start[0])

    futures = [pool.submit(receive, i, task) for i, task in enumerate(order)]
    barrier.wait()
    return [f.result() for f in futures]


def live(o, tasks, rows, cap):
    cmd = common(o, "serve", o.model)
    with service(cmd, o.lanes) as (channels, control, child), ThreadPoolExecutor(o.lanes) as pool:
        before = control.json("/metrics")
        samples = []
        cap.sample(child.pid)
        for start in range(0, len(tasks), o.lanes):
            order = list(range(start, min(start+o.lanes, len(tasks))))
            samples.extend(wave(pool, channels, tasks, rows, order, o.tokens))
        after = control.json("/metrics")
        validate(after, o)
        require(after["completed"] == len(tasks) and after["accepted_tokens"] == sum(r["tokens"] for r in samples),
                "stream totals disagree")
        delta(cap.initial, cap.sample(child.pid))
    return dict(streams=len(tasks), chat=sum(t.chat for t in tasks),
                slowest_ns=max(s["elapsed_ns"] for s in samples), metrics=difference(before, after))


def fit_plan(plan, needed):
    """Largest useful cache that both explicit byte limits admit."""
    base = plan["estimated_payload_bytes"] - plan["cache_bytes"]
    stride = plan["slot_bytes"]
    available = min(plan["payload_limit_bytes"]-base, plan["cache_limit_bytes"])
    slots = min(needed, 65536, available//stride)
    require(slots >= min(needed, plan["slots"]), "inconsistent cache budget")
    return dict(slots=slots, payload_bytes=base+slots*stride, verified=False, fits_all=slots == needed)


def confirm(o, tasks, rows, audit_result, http_result, plan, cap):
    """Try one additional feasible cache size on the same work and verify parity."""
    count = audit_result["cache_bound"]["sufficient_slots"]
    result = fit_plan(plan, count)
    slots = result["slots"]
    if count <= plan["slots"]:
        require(audit_result["metrics"]["fetches"] == http_result["metrics"]["fetches"] == count,
                "the full working set fits but a key was fetched twice")
        return dict(result, status="already_resident", verified=True)
    if slots <= plan["slots"]:
        return dict(result, status="over_budget")
    if result["payload_bytes"] > cap.budget()*MIB:
        return dict(result, status="low_headroom")
    if o.min_free_percent:
        from measure import guard
        guard(ROOT, 0, o.min_free_percent)
    candidate = copy(o)
    candidate.slots = slots
    candidate.automatic_lanes = False
    probe = inspect(candidate, cap)
    require(probe["within_limits"] and probe["slots"] == slots and probe["lanes"] == plan["lanes"]
            and probe["estimated_payload_bytes"] == result["payload_bytes"], "cache confirmation plan changed")
    cmd = [*common(candidate, "engine", o.model), "--audit"]
    observed, metrics = invoke(cmd, [json.dumps(t.body(o.tokens, False)) for t in tasks], cap=cap)
    validate(metrics, candidate)
    for i, (ref, actual) in enumerate(zip(rows, observed, strict=True)):
        compare_row(ref, actual, i, plan["top_k"])
        require(actual["done_reason"] == ref["done_reason"] and actual["response"] == ref["response"],
                f"cache confirmation changed reply {i+1}")
    require(metrics["rank_outputs"] == audit_result["observed_ranks"] and
            metrics["accepted_tokens"] == audit_result["token_ids"], "cache confirmation changed work")
    bound = diagnose(rows, probe, metrics)
    second = live(candidate, tasks, rows, cap)
    engine, http = metrics["fetches"], second["metrics"]["fetches"]
    require(second["metrics"]["rank_outputs"] == metrics["rank_outputs"], "HTTP cache check changed work")
    if result["fits_all"]:
        require(engine == http == count, "full-cache check did not reach the compulsory load count")
    return dict(result, status="confirmed" if result["fits_all"] else "partial", verified=True,
                engine_loads=engine, http_loads=http, cache_bound=bound, effective_span=probe["effective_span"],
                engine_saved=audit_result["metrics"]["fetches"]-engine,
                http_saved=http_result["metrics"]["fetches"]-http,
                extra_slot_bytes=result["payload_bytes"]-plan["estimated_payload_bytes"])


def options(argv):
    p = argparse.ArgumentParser(prog="./convoy doctor", description=__doc__)
    p.add_argument("--model", required=True, type=Path, help="local single-file GGUF")
    p.add_argument("--plan", action="store_true", help="only inspect metadata, never load contexts")
    p.add_argument("--json", action="store_true", help="print sanitized machine-readable results")
    p.add_argument("--progress-order", action="store_true",
                   help="prefer fewer revealed rows inside deadlines and include matching fixed controls")
    p.add_argument("--ready-groups", action="store_true",
                   help="allow immediate groups across ready lanes, add the original feedback control in --compare")
    p.add_argument("--frontier", action="store_true",
                   help="separate dispatch order from replacement on the real engine and bound a 5%% load reduction")
    p.add_argument("--replay", action="store_true",
                   help="compare schedules on this probe's decoder routes with no additional weight reads")
    p.add_argument("--explain", action="store_true",
                   help="replay decoder routes and retest a decision behind each simulated loss")
    p.add_argument("--include-prefill", action="store_true", help="replay all prompt selections as well as decoder rows")
    p.add_argument("--bounds", nargs="?", const="python", choices=("python","native"),
                   help="also bound logical loads in replay. Native compiles a temporary C++ checker")
    p.add_argument("--fit", action="store_true",
                   help="test the observed working set or the largest partial cache within both byte limits")
    p.add_argument("--lanes", type=int, help="1–16, fit up to four when omitted")
    p.add_argument("--tokens", type=int, default=4, help="greedy output limit, 1–32")
    p.add_argument("--ctx", type=int, default=256)
    p.add_argument("--batch", type=int, default=32)
    p.add_argument("--slots", type=int, default=8)
    p.add_argument("--payload-mib", type=int, help="non-expert file, F16 KV and expert slots")
    p.add_argument("--cache-mib", type=int, default=512)
    p.add_argument("--cache-layout", choices=["slots", "planes"], default="slots")
    p.add_argument("--sync", action="store_true")
    p.add_argument("--sweep-turns", type=int, default=0)
    p.add_argument("--read-span", type=int, default=4)
    p.add_argument("--window-us", type=int, default=100)
    p.add_argument("--prompts", type=Path, help="local JSON array of strings and text-only messages objects")
    p.add_argument("--max-audit-ranks", type=int, default=1 << 22, help="cap the in-memory route comparison")
    p.add_argument("--binary", type=Path, default=ROOT/"build/convoy", help=argparse.SUPPRESS)
    p.add_argument("--oracle", type=Path, default=ROOT/"build/llama-batch", help=argparse.SUPPRESS)
    g = p.add_argument_group("optional mixed-workload benchmark")
    g.add_argument("--compare", action="store_true", help="compare fixed controls and feedback on matched streams")
    g.add_argument("--repeats", type=int, default=1, help="1–16 paired blocks, use at least 4 for repeatability checks")
    g.add_argument("--require-hard-cap", action="store_true", help="require finite Linux cgroup memory, swap off, GGUF larger than cap")
    g.add_argument("--scratch", type=Path, help="same-volume directory for a private reflink")
    g.add_argument("--cache-control", choices=("auto", "private", "natural"), default="auto",
                   help="use a private reflink if supported, or observe natural cache behavior")
    g.add_argument("--reserve-gib", type=int, default=40, help="free space to retain during comparisons")
    g.add_argument("--min-free-percent", type=int, default=16 if sys.platform == "darwin" else 0)
    g.add_argument("--out", type=Path, help="write an aggregate JSON receipt to a new file")
    o = p.parse_args(argv)
    o.replay |= o.explain or o.include_prefill or o.bounds is not None
    o.automatic_lanes = o.lanes is None
    if o.automatic_lanes:
        o.lanes = 4
    if (not 1 <= o.lanes <= 16 or not 1 <= o.tokens <= 32 or not 1 <= o.batch <= 64 or
            not 64 <= o.ctx <= 65536 or not 1 <= o.repeats <= 16 or not 1 <= o.read_span <= 16 or
            not 0 <= o.window_us <= 10000 or not 1 <= o.slots <= 65536 or not 1 <= o.cache_mib <= 32768 or
            not 0 <= o.sweep_turns <= 4096 or (o.payload_mib is not None and not 1 <= o.payload_mib <= 1048576)):
        p.error("invalid resource, context or trial limits")
    if o.reserve_gib < 1 or not 0 <= o.min_free_percent <= 100 or (o.min_free_percent and sys.platform != "darwin"):
        p.error("invalid disk or memory reserve")
    if o.frontier:
        o.max_audit_ranks = min(o.max_audit_ranks, 1 << 18)
    if o.max_audit_ranks <= 0:
        p.error("use a positive --max-audit-ranks")
    if o.progress_order and o.sweep_turns:
        p.error("progress order is incompatible with a relaxed sweep")
    if o.compare and o.fit:
        p.error("choose --fit for a capacity check or --compare for a matched policy study")
    if o.repeats != 1 and not o.compare:
        p.error("--repeats requires --compare")
    if o.out and (o.out.exists() or o.out.is_symlink() or not o.out.parent.is_dir()):
        p.error("use a fresh result file in an existing directory")
    return o


def describe(doc):
    p = doc["plan"]
    lines = [f"{p['architecture']}  ·  {p['layers']} layers  ·  {p['top_k']} of {p['experts']} experts",
             f"{p['lanes']} lanes × {p['context']} tokens  ·  {p['slots']} slots  ·  "
             f"{p['estimated_payload_bytes']/MIB:.2f} MiB estimated payload"]
    if not p["within_limits"]:
        lines.append("Cannot start. " + p["problem"])
        if p["max_lanes_at_context"]:
            lines.append(f"At this context, try --lanes {p['max_lanes_at_context']}.")
        if p["max_context_at_lanes"]:
            lines.append(f"At this lane count, try --ctx {p['max_context_at_lanes']}.")
        if p["minimum_payload_bytes"]:
            lines.append(f"Minimum payload at these settings is {(p['minimum_payload_bytes']+MIB-1)//MIB} MiB.")
        return "\n".join(lines)
    if doc["cap"]["enforced"]:
        lines.append(f"Linux cgroup limit {doc['cap']['memory_max']/MIB:.1f} MiB with swap off.")
    else:
        lines.append("No verified swap-free RAM limit. Leave memory for graph scratch and the OS.")
    if "audit" not in doc:
        work = doc["work"]
        lines.append(f"Planned up to {work['reference_tasks']} reference, {work['pilot_tasks']} pilot and "
                     f"{work['comparison_tasks']} timed requests in {work['trials']} comparison trials.")
        lines.append(f"Audit upper bound {work['max_ranks']:,} ranks. Logical expert reads at most "
                     f"{work['max_expert_bytes']/(1<<30):,.2f} GiB at full context with no reuse between rows.")
        if "frontier_rows" in work:
            lines.append(f"Dispatch audit up to {work['frontier_rows']:,} rows on one lane. "
                         "Limits are 8,192 rows per lane and 262,144 ranks overall.")
            if work["frontier_rows"] > 8192:
                lines.append("Order audit exceeds the row limit. Reduce --ctx or increase --batch.")
        if "replay" in work:
            replay = work["replay"]
            lines.append(f"CPU replay adds up to {replay['comparisons']} simulated comparisons "
                         "with no additional model loads.")
            if replay.get("include_prefill"):
                lines.append("Replay includes all prompt and decoder ranks.")
            if replay.get("explain"):
                lines.append("Extra CPU replays will isolate one decision per losing objective.")
            if replay.get("bounds"):
                lines.append(f"Offline load bounds will use {replay['bounds']} on these replay waves.")
        if not work["fits_audit"]:
            lines.append("The audit would exceed --max-audit-ranks. Reduce --ctx or probe fewer tasks.")
        lines.append("Metadata only. No inference ran.")
        return "\n".join(lines)
    a, s = doc["audit"], doc["http"]
    ranks = f"{a['checked_ranks']:,} ordered ranks" if a["checked_ranks"] is not None else "token check only"
    lines.append(f"Matched {a['oracle']} on {a['token_ids']:,} token IDs ({ranks}).")
    if a["checked_ranks"] is None:
        lines.append("Run make baseline to add an independent routing check.")
    lines.append(f"Matched {s['streams']} HTTP streams ({s['chat']} chat, {s['streams']-s['chat']} generation).")
    w = a["sharing"]
    lines.append(f"On the engine, {w['diverged']} of {w['shared']} shared decoder reads served requests "
                 f"whose generated token IDs had already diverged.")
    bound = a["cache_bound"]
    lines.append(f"At least {bound['min_loads']:,} of {a['metrics']['fetches']:,} engine loads were unavoidable "
                 f"at this capacity. At most {bound['removable_loads_at_most']:,} could be removed by scheduling.")
    lines.append(f"At least {bound['min_batches']:,} read batches were necessary "
                 f"at width {p['effective_span']} or less.")
    ordered = bound["aligned_cache"]
    lines.append(f"With each cohort aligned by row, the exact offline minimum was "
                 f"{ordered['min_loads']:,} loads. Avoiding reloads in that order needs "
                 f"{ordered['min_slots_no_reload']} slots.")
    lo, hi = bound["min_slots_no_reload"], bound["sufficient_slots"]
    if hi <= p["slots"]:
        lines.append("Every expert used in the sample fits. A larger cache cannot reduce these loads.")
    else:
        lines.append(f"Eliminating reloads needs at least {lo} slots. {hi} slots hold the complete working set "
                     f"({hi*p['slot_bytes']/MIB:.2f} MiB for experts).")
    fit = doc.get("fit")
    if fit and fit["status"] == "confirmed":
        lines.append(f"Verified --slots {hi} on fresh runs. An extra {fit['extra_slot_bytes']/MIB:.2f} MiB "
                     f"eliminated {fit['engine_saved']} engine and {fit['http_saved']} HTTP reloads.")
    elif fit and fit["status"] == "partial":
        lines.append(f"The byte limits allowed --slots {fit['slots']} of {hi} distinct keys. "
                     f"With {fit['extra_slot_bytes']/MIB:.2f} MiB more, loads changed from "
                     f"{a['metrics']['fetches']} to {fit['engine_loads']} on the engine and from "
                     f"{s['metrics']['fetches']} to {fit['http_loads']} on HTTP.")
        lines.append(f"At least {fit['cache_bound']['min_loads']} engine loads remained necessary. "
                     f"The new width ceiling was {fit['effective_span']}.")
    elif fit and not fit["verified"]:
        lines.append("Skipped the larger run. It would exceed the cache, payload or available-memory limit.")
    elif not fit and hi > p["slots"] and "comparison" not in doc:
        lines.append("Use --fit to test the largest useful cache within your byte limits.")
    c = a["aligned"]
    if c["decode_ranks"]:
        lines.append(f"With aligned, cold decode layers, {c['decode_ranks']} rank requests would need "
                     f"{c['unique_keys']} distinct loads in {c['contiguous_batches']} contiguous batches.")
    m = s["metrics"]
    fraction = 100*m["adaptive_stall_ns"]/max(1, m["adaptive_active_ns"])
    lines.append(f"Live HTTP had {m['decode_shared_reads']} shared decode misses and "
                 f"{m['merged_fetches']} merged loads. Exposed reads took {fraction:.1f}% of dispatch time.")
    lines.append(f"Width reached {m['adaptive_peak_span']}, ended at {m['adaptive_span']}. "
                 f"Longest service gap was {m['max_turn_gap']} of {m['turn_gap_limit']} turns.")
    if COOLDOWN in m:
        lines.append(f"The controller set aside {m['adaptive_filtered_ns']/1e6:,.2f} ms of isolated read delay "
                     f"when voting. {m['adaptive_late_wakes']} of {m['adaptive_wait_calls']} waits woke late.")
    if "frontier" in a:
        from frontier import describe as explain_order
        lines.extend(["", "Engine dispatch audit including prompt rows", *explain_order(a["frontier"]), ""])
    if "replay" in doc:
        from route_lab import describe as explain
        lines.extend(explain(doc["replay"]))
    if "comparison" in doc:
        from readstudy import describe_comparison
        lines.extend(describe_comparison(doc["comparison"]))
    elif p["effective_span"] <= 1:
        lines.append("This configuration permits only single reads. Check the span, slot and payload limits.")
    elif not m["adaptive_increases"] and not m.get("adaptive_ready_groups"):
        lines.append("No sustained read stalls in this sample. Keep the fixed setting.")
    elif not m["merged_fetches"]:
        lines.append("The controller widened but found no usable adjacent misses. Keep the fixed setting.")
    else:
        lines.append("The server found adjacent work. Use --compare to measure speed and tail latency.")
    if m.get("progress_order"):
        lines.append(f"Progress order was active. Deadlines constrained {m['tight_turns']:,} owner choices.")
    elif m.get("deadline_order"):
        lines.append(f"Layer order was active on {m['layer_turns']:,} of {m['owner_turns']:,} turns. "
                     f"Deadlines constrained {m['tight_turns']:,} of those owner choices.")
        if m["adaptive_recovered_ns"]:
            lines.append(f"Repeated delays on one matrix restored {m['adaptive_recovered_ns']/1e6:,.2f} ms "
                         "of stall evidence for grouping.")
    if m.get("ready_groups"):
        lines.append(f"{m['adaptive_ready_groups']:,} transfers exceeded the stall-based width "
                     f"by {m['adaptive_ready_keys']:,} keys with work already waiting on that layer.")
    lines.append("Serving defaults are unchanged.")
    return "\n".join(lines)


def workload(o, plan, count):
    arms = 0
    if o.compare:
        from readstudy import policies
        arms = len(policies(plan["effective_span"], o.window_us, plan.get("deadline_order", False),
                            plan.get("ready_groups", False), plan.get("progress_order", False)))
    trials = 2*arms*o.repeats
    timed = trials*4*(count if o.prompts else o.lanes)
    # Each expert is served at most once per parked lane and layer, even
    # if all 64 prompt positions selected it. Intermediate prompt chunks
    # have no final-layer work. Maximize over all allowed decode lengths.
    layers, k, experts = (plan[key] for key in ("layers", "top_k", "experts"))
    positions = loads = 0
    for d in range(min(o.tokens, o.ctx)):
        prompt = o.ctx-d
        whole, tail = divmod(prompt, o.batch)
        keys = whole*min(experts, o.batch*k) + min(experts, tail*k)
        positions = max(positions, ((layers-1)*prompt+1+d*layers)*k)
        loads = max(loads, (layers-1)*keys+k+d*layers*k)
    pilot = (4 if o.fit else 2)*count
    return dict(reference_tasks=count, pilot_tasks=pilot, comparison_tasks=timed,
                trials=trials, max_ranks=count*positions, fits_audit=count*positions <= o.max_audit_ranks,
                max_expert_bytes=(timed+pilot)*loads*plan["slot_bytes"])


def examine(o):
    require(o.binary.is_file(), "build the executable with make setup && make")
    src = identity(o.model)
    cap = Cap(o.model, o.require_hard_cap)
    tasks = inputs(o) if o.prompts else None
    if tasks and o.automatic_lanes:
        o.lanes = min(o.lanes, len(tasks))
    plan = inspect(o, cap)
    doc = dict(schema=1, plan=plan, cap=cap.summary())
    if plan["within_limits"]:
        tasks = tasks or inputs(o)
        require(len(tasks) >= o.lanes, "provide at least one prompt per lane or reduce --lanes")
        doc["work"] = workload(o, plan, len(tasks))
        if o.frontier:
            depth = plan["layers"]
            # Allow a lane to receive every request if the rest never overlap.
            doc["work"]["frontier_rows"] = len(tasks)*max(
                ((o.ctx-d+o.batch-1)//o.batch)*(depth-1)+1+d*depth for d in range(o.tokens))
        if o.replay:
            from route_lab import workload as replay_work
            doc["work"]["replay"] = replay_work(plan, o.window_us, o.sweep_turns)
            if o.explain:
                doc["work"]["replay"]["explain"] = True
            if o.include_prefill:
                doc["work"]["replay"]["include_prefill"] = True
            if o.bounds:
                doc["work"]["replay"]["bounds"] = o.bounds
    if plan["within_limits"] and not o.plan:
        require(doc["work"].get("frontier_rows", 0) <= 8192,
                "order audit could exceed 8,192 rows per lane. Reduce --ctx or increase --batch")
        require(doc["work"]["fits_audit"],
                "route audit exceeds --max-audit-ranks, reduce --ctx or probe fewer tasks")
        if o.compare:
            from readstudy import prepare
            if o.scratch is None:
                o.scratch = Path(tempfile.gettempdir())
            prepare(o, plan)
        if o.min_free_percent:
            from measure import guard
            guard(ROOT, 0, o.min_free_percent)
        rows, doc["audit"] = audit(o, tasks, plan, cap)
        doc["http"] = live(o, tasks, rows, cap)
        if o.replay:
            from route_lab import analyze
            doc["replay"] = analyze(rows, plan, o.batch, o.window_us, o.sweep_turns,
                                    explain=o.explain, include_prefill=o.include_prefill, bounds=o.bounds)
            if o.include_prefill:
                require(doc["replay"]["ranks"] == doc["audit"]["observed_ranks"] and
                        doc["replay"]["decode_ranks"] == doc["audit"]["aligned"]["decode_ranks"],
                        "prompt or decoder work changed during replay")
            delta(cap.initial, cap.sample())
        if o.fit:
            require(identity(o.model) == src, "model changed before cache confirmation")
            doc["fit"] = confirm(o, tasks, rows, doc["audit"], doc["http"], plan, cap)
        if o.compare:
            from readstudy import check, study
            doc["comparison"] = study(o, tasks, rows, plan, cap)
            check(doc)
    require(identity(o.model) == src, "the model changed during the diagnostic")
    return doc


def main(argv=None):
    o = options(argv)
    try:
        doc = examine(o)
        data = json.dumps(doc, allow_nan=False, separators=(",", ":"))
        if o.out:
            # Publish only complete files, with exclusive creation. An interrupted
            # write leaves a resumable comparison journal beside the destination.
            with tempfile.NamedTemporaryFile(dir=o.out.parent) as f:
                f.write((data+"\n").encode())
                f.flush()
                os.fsync(f.fileno())
                os.link(f.name, o.out)
            require(o.out.read_bytes() == (data+"\n").encode(), "receipt readback failed")
            if "comparison" in doc:
                from readstudy import finish_journal
                finish_journal(o.out, doc)
        print(data if o.json else describe(doc))
        return 0 if doc["plan"]["within_limits"] and doc["work"]["fits_audit"] else 3
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired, EOFError, threading.BrokenBarrierError) as exc:
        print("Convoy diagnostic failed. " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
