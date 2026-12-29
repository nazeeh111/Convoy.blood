"""A checkable lower bound on logical expert loads for a cold, shared S-slot cache.

Each request reveals one ordered sequence of sets. Different requests can
interleave arbitrarily. Within a set, ranks can run in any order. The fast
search proposes a partition of each request. The certificate checker only
counts appearances in the chosen segments, with no scheduling simulation.
"""
from __future__ import annotations

from collections import Counter, defaultdict


def require(condition, message):
    if not condition:
        raise ValueError(message)


def routes(records, experts):
    return [[tuple(layer*experts+e for e in dict.fromkeys(row))
             for layer, row in zip(r["layers"], r["routes"], strict=True)] for r in records]


class Frontier:
    """Maximum over possible starts of the current segment, with interval increments."""
    def __init__(self, length):
        self.base = 1 << (length-1).bit_length()
        self.best = [(-1 << 60, 0, 0)] * (self.base*2)
        self.lazy = [0] * (self.base*2)

    def pull(self, at):
        best, lazy = self.best, self.lazy
        while at > 1:
            at >>= 1
            score, cost, since = max(best[at*2], best[at*2+1])
            best[at] = score+lazy[at], cost, since

    def open(self, i, score, cuts):
        # Updates only cover starts that have already been opened.
        leaf = i+self.base
        self.best[leaf] = score, -cuts, i
        self.pull(leaf)

    def add(self, start, last, value):
        # Increment the score of each candidate in [start, last]. Child
        # scores exclude their ancestors' pending increments.
        a, b = self.base+start, self.base+last+1
        best, lazy = self.best, self.lazy
        while a < b:
            if a & 1:
                v, c, i = best[a]
                best[a] = v+value, c, i
                lazy[a] += value
                a += 1
            if b & 1:
                b -= 1
                v, c, i = best[b]
                best[b] = v+value, c, i
                lazy[b] += value
            a >>= 1
            b >>= 1
        self.pull(self.base+start)
        self.pull(self.base+last)


def partition(rows, slots):
    """Maximize distinct keys per segment minus S per cut on one request."""
    require(slots > 0 and rows, "empty partition input")
    seen, back = {}, []
    tree = Frontier(len(rows))
    score = cuts = 0
    for j, row in enumerate(rows):
        tree.open(j, score-(slots if j else 0), cuts+int(j > 0))
        # Appending a row adds one charge for each previously unseen key
        # of the last segment. Its previous position determines a suffix
        # of candidate starts. Combine keys with the same suffix.
        changes = Counter()
        for k in set(row):
            changes[seen.get(k, -1)+1] += 1
            seen[k] = j
        for start, amount in changes.items():
            tree.add(start, j, amount)
        score, negated, start = tree.best[1]
        cuts = -negated
        back.append(start)
    at = len(rows)
    starts = []
    while at:
        at = back[at-1]
        if at:
            starts.append(at)
    require(len(starts) == cuts, "broken partition trace")
    return score, starts[::-1]


def appearances(rows, cuts):
    """Number of segments demanding each key. No key counts twice per segment."""
    counts = Counter()
    start = 0
    for end in (*cuts, len(rows)):
        require(type(end) is int and start < end <= len(rows), "invalid row cut")
        counts.update({k for i in range(start, end) for k in rows[i]})
        start = end
    return counts


def combine(counts, costs):
    """Choose the best subset of these proposed per-request partitions.

    For each key and repetition threshold, count a single unit if any
    selected partition reaches it. Sum the support masks contained in the
    complement to evaluate all subsets in O(n 2^n) after building the masks.
    """
    n = len(counts)
    require(n == len(costs) and n <= 16, "invalid number of partitions")
    by_key = defaultdict(list)
    for i, table in enumerate(counts):
        for key, occurrences in table.items():
            if occurrences > 1:
                by_key[key].append((occurrences-1, 1 << i))
    if not by_key:
        return 0, 0
    full = (1 << n)-1
    missed = [0]*(1 << n)
    for entries in by_key.values():
        mask = sum(flag for _, flag in entries)
        previous = 0
        for value, flag in sorted(entries):
            missed[mask] += value-previous
            previous = value
            mask ^= flag
    for bit in range(n):
        step = 1 << bit
        for block in range(0, full+1, 2*step):
            for j in range(block+step, block+2*step):
                missed[j] += missed[j-step]
    fees = [0]*(1 << n)
    gain = chosen = 0
    for mask in range(1, full+1):
        bit = mask & -mask
        fees[mask] = fees[mask ^ bit]+costs[bit.bit_length()-1]
        value = missed[full]-missed[full ^ mask]-fees[mask]
        if value > gain:
            gain, chosen = value, mask
    return gain, chosen


def separated(counts, experts, width):
    """Maximum-weight keys with at most one in any legal contiguous batch."""
    total = 0
    block = [0]
    prev = -2
    for k in sorted(counts):
        if k != prev+1 or k//experts != prev//experts:
            total += block[-1]
            block = [0]
        block.append(max(block[-1], block[max(0, len(block)-width)] + counts[k]))
        prev = k
    return total+block[-1]


def peak_live(rows):
    """Minimum slots for one chain with zero reloads and free rank order."""
    remaining = Counter(k for row in rows for k in set(row))
    live = set()
    peak = 0
    for row in rows:
        keys = set(row)
        peak = max(peak, len(live))
        # Complete dying keys, then all one-use keys, then keys whose
        # lifetime begins here. Through keys occupy a slot throughout.
        for k in keys:
            remaining[k] -= 1
            if not remaining[k]:
                live.discard(k)
        peak = max(peak, len(live)+int(any(k not in live for k in keys)))
        live.update(k for k in keys if remaining[k])
        peak = max(peak, len(live))
    return peak


def overlap_floor(floors, slots, lanes):
    """A load can pay for at most N overlapping request intervals.

    On any chosen subset, extend the first N request starts back to time
    zero. This still leaves at most N open intervals. Charge up to S carried
    keys at every later admission. The best subset of a given size uses
    the largest individual floors.
    """
    require(1 <= lanes <= 16, "invalid lane count")
    total = bound = 0
    for i, amount in enumerate(sorted(floors, reverse=True), 1):
        total += amount
        concurrency = min(i, lanes)
        paid = total - slots*(i-concurrency)
        bound = max(bound, (paid+concurrency-1)//concurrency)
    return bound


def check(sequences, slots, experts, width, proof, lanes=16):
    """Verify a feasible lower bound even if the search was suboptimal."""
    require(0 < len(sequences) == len(proof["cuts"]) <= 16 and 1 <= width <= min(slots, experts)
            and slots <= 65536, "invalid cache or request count")
    mask = proof["chosen"]
    require(type(mask) is int and 0 <= mask < (1 << len(sequences)), "invalid request subset")
    demand = Counter()
    boundaries = live = 0
    per_request = []
    for i, (rows, cuts) in enumerate(zip(sequences, proof["cuts"], strict=True)):
        require(rows and all(row and all(type(k) is int and k >= 0 for k in row) for row in rows),
                "invalid key sequence")
        visits = appearances(rows, cuts)
        per_request.append(max(len(visits), sum(visits.values()) - slots*len(cuts)))
        live = max(live, peak_live(rows))
        chosen = bool(mask & 1 << i)
        for k, n in visits.items():
            demand[k] = max(demand[k], n if chosen else 1)
        if chosen:
            boundaries += len(cuts)
    # Charge each key only to a request attaining its maximum. At the
    # first row of each later segment at most S keys can already be held.
    # The first segments start at the global empty-cache boundary.
    credit = slots*boundaries
    one = dict.fromkeys(demand, 1)
    cold = len(demand)
    distinct_segments = max(cold, sum(demand.values())-credit)
    overlap = overlap_floor(per_request, slots, lanes)
    loads = max(distinct_segments, overlap, cold+int(live > slots))
    batches = max(separated(one, experts, width), (loads+width-1)//width,
                  separated(demand, experts, width)-credit)
    return dict(distinct=cold, unavoidable_reloads=loads-cold, min_loads=loads,
                min_batches=batches, cuts=boundaries, key_floor=distinct_segments,
                concurrency_floor=overlap, min_slots_no_reload=max(live, (slots+1) if loads > cold else 1),
                sufficient_slots=cold, contributing_requests=mask.bit_count())


def solve(sequences, slots, experts, width, lanes=16):
    require(1 <= len(sequences) <= 16, "expected 1–16 independent chains")
    best = []
    counts = []
    for rows in sequences:
        score, cuts = partition(rows, slots)
        table = appearances(rows, cuts)
        require(score == sum(table.values())-slots*len(cuts), "incorrect cut score")
        best.append(cuts)
        counts.append(table)
    active = [i for i, cuts in enumerate(best) if cuts]
    gain, compressed = combine([counts[i] for i in active], [slots*len(best[i]) for i in active])
    mask = sum(1 << i for pos, i in enumerate(active) if compressed & 1 << pos)
    witness = dict(chosen=mask, cuts=best)
    summary = check(sequences, slots, experts, width, witness, lanes)
    require(gain + summary["distinct"] == summary["key_floor"], "incorrect joint certificate")
    return summary, witness


def diagnose(rows, plan, metrics):
    sequences = routes(rows, plan["experts"])
    bound, _ = solve(sequences, plan["slots"], plan["experts"], plan["effective_span"], plan["lanes"])
    loads, batches = metrics["fetches"], metrics["read_batches"]
    require(bound["min_loads"] <= loads and bound["min_batches"] <= batches,
            "observed fewer loads than the independent cache bound allows")
    return dict(bound, removable_loads_at_most=loads-bound["min_loads"],
                removable_batches_at_most=batches-bound["min_batches"])
