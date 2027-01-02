"""Read a local Convoy engine audit without retaining prompt or token content."""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import sys

from read_audit import check_routes, prefill_rows, require

CAPACITY = "ba00ddfeb74c09512736e803e2c6f4cb7104cfead1367c0c455c77629c262b0d"
MAX_BYTES = 8 << 20


def unique(fields):
    result = dict(fields)
    require(len(result) == len(fields), "duplicate field in engine audit")
    return result


def invalid(_):
    raise ValueError("invalid number in engine audit")


def packet(line):
    try:
        doc = json.loads(line.decode("utf-8"), object_pairs_hook=unique, parse_constant=invalid)
    except (RecursionError, ValueError):
        raise ValueError("invalid or duplicate fields in an engine audit record") from None
    require(isinstance(doc, dict) and type(doc.get("id")) is int and 1 <= doc["id"] <= 16
            and type(doc.get("status")) is int and doc["status"] == 200 and isinstance(doc.get("body"), dict),
            "expected successful engine records numbered 1 through 16")
    return doc["id"], doc["body"]


def extract(body, experts):
    """Check the shape of each chunk, including the last sparse prefill layer."""
    count, accepted = body.get("prompt_eval_count"), body.get("eval_count")
    ids, layers, routes = (body.get(k) for k in ("token_ids", "layers", "routes"))
    require(type(count) is int and 1 <= count <= 131072 and type(accepted) is int and
            0 <= accepted <= 131072-count and body.get("done_reason") in ("length", "stop"),
            "invalid prompt length, accepted length or end reason")
    require(isinstance(ids, list) and len(ids) == accepted and all(type(i) is int and i >= 0 for i in ids)
            and isinstance(layers, list) and isinstance(routes, list) and len(layers) == len(routes)
            and layers and all(type(x) is int and x >= 0 for x in layers)
            and all(isinstance(row, list) and 1 <= len(row) <= 1024 and all(type(x) is int for x in row)
                    for row in routes), "missing or malformed engine --audit data")
    depth, top = max(layers)+1, len(routes[-1])
    # The first non-final layer covers min(batch, prompt) tokens. A
    # one-layer model has no such rows, so its batch size is immaterial.
    size = len(routes[0])//top if depth > 1 else 1
    require(depth <= len(layers) and 1 <= size <= 64, "invalid layer or prefill size")
    row = dict(prompt_eval_count=count, token_ids=range(accepted), layers=layers, routes=routes)
    check_routes(row, size, depth, experts, top)
    first = prefill_rows(count, size, depth)
    if body["done_reason"] == "length":
        require(len(layers)-first == max(0, accepted-1)*depth, "wrong decoder length at token limit")
    return row, depth, top, size


def read(stream, experts, *, order=False):
    """Bound input, regroup interleaved stream replies by ID, and discard content."""
    require(type(experts) is int and 1 <= experts <= 2**32-1, "choose a valid number of experts per layer")
    records, seen = {}, set()
    model = shape = None
    total = batch = 0
    while True:
        data = stream.readline(MAX_BYTES+1-total)
        if not data:
            break
        total += len(data)
        require(total <= MAX_BYTES, "use an engine audit up to 8 MiB")
        i, body = packet(data)
        require(i not in records, "extra record after a completed request")
        seen.add(i)
        name = body.get("model")
        require(type(name) is str and 1 <= len(name) <= 135 and (model is None or name == model)
                and "error" not in body and type(body.get("done")) is bool, "inconsistent model or failed reply")
        model = name
        if not body["done"]:
            require(not ({"routes", "layers", "token_ids", "order_slots", "order_lanes", "order_lane",
                         "dispatch_order"} & body.keys()), "audit metadata before terminal reply")
            continue
        row, depth, top, size = extract(body, experts)
        if order:
            row["order_lanes"] = body.get("order_lanes")
            row["order_lane"] = body.get("order_lane")
            row["order_slots"] = body.get("order_slots")
            row["dispatch_order"] = body.get("dispatch_order")
        require(shape is None or shape == (depth, top), "decoder geometry changed")
        batch = max(size, batch)
        shape = depth, top
        records[i] = row
    require(seen and set(records) == seen == set(range(1,len(seen)+1)), "empty, missing or unfinished request")
    rows = [records[i] for i in range(1, len(seen)+1)]
    depth, top = shape
    for row in rows:
        check_routes(row, batch, depth, experts, top)
    return rows, dict(layers=depth, experts=experts, top_k=top), batch


def load(path, experts, *, order=False):
    if str(path) == "-":
        return read(sys.stdin.buffer, experts, order=order)
    try:
        p = Path(path)
        require(p.is_file(), "choose an engine audit file or - for standard input")
        with p.open("rb") as stream:
            return read(stream, experts, order=order)
    except OSError:
        raise ValueError("could not open or read the engine audit") from None


def capacity(root):
    # Public two-lane, 224-expert generated capacity fixture.
    with (root/"results/capacity/first.jsonl").open("rb") as f:
        raw = f.read(MAX_BYTES+1)
    require(hashlib.sha256(raw).hexdigest() == CAPACITY, "public capacity audit changed")
    return read(io.BytesIO(raw), 224)
