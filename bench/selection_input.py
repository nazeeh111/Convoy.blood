"""Read selected expert IDs without prompts, token IDs, probabilities or weights.

One line per independent request. Both input tensors are in the familiar
[position][routed layer][rank] order. Each prompt chunk is submitted to all
routed layers, including its last one. No missing position is invented.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys

from audit_log import MAX_BYTES, unique, invalid
from policy_model import PromptTrace
from read_audit import require


def parse(line, chunk):
    try:
        obj = json.loads(line.decode("utf-8"), object_pairs_hook=unique, parse_constant=invalid)
    except (RecursionError, ValueError):
        raise ValueError("invalid JSON or duplicate field in route input") from None
    require(type(obj) is dict and set(obj)=={"experts","prompt","decode"},
            "use exactly experts, prompt and decode in each record")
    experts, prompt, decode = (obj[k] for k in ("experts","prompt","decode"))
    require(type(experts) is int and 1 <= experts < 2**32, "invalid number of experts")
    require(type(prompt) is list and type(decode) is list and 1 <= len(prompt)+len(decode) <= 131072,
            "provide at least one prompt or decoder position")
    first = (prompt or decode)[0]
    require(type(first) is list and 1 <= len(first) <= 4096 and type(first[0]) is list,
            "use arrays indexed by position, routed layer and rank")
    layers, top = len(first), len(first[0])
    require(1 <= top <= min(experts,16), "invalid selected width")
    for phase in (prompt,decode):
        for token in phase:
            require(type(token) is list and len(token) == layers, "inconsistent layer count")
            for ids in token:
                require(type(ids) is list and len(ids)==top and
                        all(type(k) is int and 0<=k<experts for k in ids) and len(set(ids)) == top,
                        "missing, duplicate or out-of-range expert IDs within a layer")
    rows = []
    for i in range(0,len(prompt),chunk):
        batch = prompt[i:i+chunk]
        rows.extend(tuple(e for token in batch for e in token[j]) for j in range(layers))
    n = len(rows)
    rows.extend(ids for token in decode for ids in token)
    return PromptTrace(rows,list(range(layers))*(len(rows)//layers),top,n), dict(
        layers=layers,experts=experts,top_k=top)


def read(stream, chunk=64):
    require(type(chunk) is int and 1<=chunk<=64, "choose a prompt chunk of 1 to 64 positions")
    used, tasks, geometry = 0, [], None
    while True:
        line = stream.readline(MAX_BYTES+1-used)
        if not line:
            break
        used += len(line)
        require(used<=MAX_BYTES and len(tasks)<16, "use at most 16 requests and 8 MiB")
        trace, shape = parse(line,chunk)
        require(geometry is None or geometry==shape, "all requests must have the same router geometry")
        geometry = shape
        tasks.append(trace)
    require(tasks, "no selections to replay")
    return tasks, geometry


def load(path, chunk=64):
    if str(path) == "-":
        return read(sys.stdin.buffer, chunk)
    try:
        file = Path(path)
        require(file.is_file(), "use a regular selections file or - for stdin")
        with file.open("rb") as stream:
            return read(stream, chunk)
    except OSError:
        raise ValueError("unable to read local selections") from None


def archive(root, name, count):
    from trace_inputs import traces
    samples, depth, experts = traces(root, name, 4)
    require(1 <= count <= min(16,len(samples)), "use up to 16 OLMoE or 12 Granite requests")
    return samples[:count], dict(layers=depth,experts=experts,top_k=8)
