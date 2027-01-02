"""Count rank searches on recorded rows. No clocks, weights or network.

For a completed row, each distinct selected expert has exactly one successful
gather on this lane, regardless of the order of service. Count only these
matches. Exclude probes with no destination, other lanes, choice, cache and
I/O. A position in a flat scan includes already consumed sentinels.

The work comparison counts one per loop iteration in registration (including
previous-rank duplicate checks) and gather, one per initialized vector element
for the two new tables and one head lookup per indexed dispatch. These units
have unequal machine costs. They measure neither CPU instructions nor time.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"bench"))
from trace_inputs import traces


def count(ids, top, experts):
    n = len(ids)
    assert 1 <= top <= min(16, experts) and n % top == 0 and 1 <= n//top <= 64
    assert all(len(set(ids[i:i+top])) == top for i in range(0, n, top))
    selected = list(dict.fromkeys(ids))
    assert min(selected) >= 0 and max(selected) < experts
    # The old pending vector never shrinks. Each matched call scans it all.
    dispatches = len(selected)
    build = n + n*(top-1)//2
    scans = n*dispatches
    old = build + scans
    if n < 32 or experts > 1024 or experts > 2*n:
        return Counter(rows=1, ranks=n, old=old, new=old, scans=scans, visits=scans)

    # Mirror index_ranks and take_ranks. Independently recover the original
    # destinations with flat scans. Consume out of first-occurrence order.
    heads, links = [0]*experts, [0]*n
    for pos in reversed(range(n)):
        key = ids[pos]
        links[pos] = heads[key]
        heads[key] = pos+1
    keys = [key for i, key in enumerate(ids) if heads[key] == i+1]
    assert keys == selected
    visits = 0
    for key in reversed(keys):
        link, heads[key] = heads[key], 0
        positions = []
        while link:
            positions.append(link-1)
            link = links[link-1]
        assert positions == [i for i, value in enumerate(ids) if value == key]
        visits += len(positions)
    assert visits == n and not any(heads)
    setup = experts + n + 2*n
    new = setup + dispatches + visits
    return Counter(rows=1, indexed=1, ranks=n, old=old, new=new, scans=scans,
                   visits=visits, heads=dispatches, worse=int(new > old), tied=int(new == old))


def fixtures():
    folder = ROOT/"results/graphs"
    archive = (folder/"cases.routes.jsonl").read_bytes()
    manifest = json.loads((folder/"cases.json").read_text())
    assert hashlib.sha256(archive).hexdigest() == manifest["routes"]
    for case, item in zip(manifest["cases"], map(json.loads, archive.splitlines()), strict=True):
        shape = case["shape"]
        assert item["model"] == case["sha256"]
        for request in item["rows"]:
            for row in request["routes"]:
                yield row, shape["top"], shape["experts"]


def report(label, rows, expected):
    total = Counter()
    for row, top, experts in rows:
        total.update(count(row, top, experts))
    assert total["ranks"] == expected
    print(f"{label} | {total['ranks']:,} ranks | {total['indexed']:,}/{total['rows']:,} rows indexed"
          f" | {total['scans']:,} → {total['visits']:,} positions + {total['heads']:,} head lookups"
          f" | {total['old']:,} → {total['new']:,} units including setup"
          f" | indexed rows costing more {total['worse']:,}, equal {total['tied']:,}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--trace-dir", type=Path, help="also check both local archives, prompts and four decoder inputs")
    args = p.parse_args()
    if not __debug__:
        p.error("run with assertions enabled")
    assert not count([0]*31, 1, 8)["indexed"]
    assert not count([0]*32, 1, 65)["indexed"]
    assert count([0]*32, 1, 64)["indexed"]
    assert count([0]*32, 1, 1)["worse"]
    report("Repeated single expert", [([0]*32, 1, 1)], 32)
    report("15 GGUF fixtures", fixtures(), 40_325)
    if args.trace_dir:
        for name, ranks in (("olmoe", (724+36*4)*16*8), ("granite", (162+12*4)*24*8)):
            samples, _, experts = traces(args.trace_dir, name, steps=4)
            report(name, ((row, task.top, experts) for task in samples for row in task), ranks)


if __name__ == "__main__":
    main()
