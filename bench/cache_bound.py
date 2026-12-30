"""A checkable lower bound on logical expert loads for a cold, shared S-slot cache.

Each request reveals one ordered sequence of sets. Different requests can
interleave arbitrarily. Within a set, ranks can run in any order. The search
selects cuts between rows or inside other rows during a reuse gap. The
checker only counts covered gaps and slot credits, with no simulation.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from heapq import heapify, heappop, heappush
from itertools import zip_longest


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


def gap_partition(rows, slots):
    """Cover reuse gaps with cuts before or inside a row, less slot credits.

    Number rows from zero. Gap (i, j) covers [2*i+1, 2*j-1]. A cut at
    2*r occurs during row r and can carry only S-1 keys with open gaps.
    A cut at 2*r+1, between rows r and r+1, can carry S. The sentinel
    at zero selects no cuts. No key can cover that point.
    """
    require(slots > 0 and rows and all(rows), "empty row in gap search")
    last = {key: i for i, row in enumerate(rows) for key in row}
    previous = {}
    tree = Frontier(2*len(rows))
    tree.open(0, 0, 0)
    back = [0]
    best = (0, 0, 0)
    for t in range(1, 2*len(rows)-2):
        i = t // 2
        if t % 2:
            # New gaps open strictly after this row.
            count = 0
            for key in set(rows[i]):
                previous[key] = t
                count += last[key] > i
            if count:
                tree.add(0, t-1, count)
        else:
            # Ended gaps no longer cover the next cut. Advancing a cut
            # counts a gap only when its preceding cut missed that gap.
            ends = Counter(previous[k] for k in set(rows[i]) if k in previous)
            for start, count in ends.items():
                tree.add(0, start-1, -count)
        score, negative, prev = tree.best[1]
        back.append(prev)
        score -= slots-1+t%2
        tree.open(t, score, 1-negative)
        best = max(best, (score, negative-1, t))
    value, negative, at = best
    cuts = []
    while at:
        cuts.append(at)
        at = back[at]
    require(len(cuts) == -negative, "broken gap trace")
    return value, cuts[::-1]


def gap_charges(rows, points, slots):
    """Independent linear scan. Only the latest point before a use matters."""
    end = 2*len(rows)-2
    cost = previous = 0
    for t in points:
        require(type(t) is int and previous < t < end, "invalid gap cut")
        cost += slots-1+t%2
        previous = t
    index = 0
    charges, last = Counter(), {}
    for i, row in enumerate(rows):
        while index < len(points) and points[index] < 2*i:
            index += 1
        for key in set(row):
            if key not in last or (index and points[index-1] > last[key]):
                charges[key] += 1
            last[key] = 2*i
    return charges, cost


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
    n = len(sequences)
    require(0 < n == len(proof["cuts"]) <= 16 and 1 <= width <= min(slots, experts)
            and slots <= 65536, "invalid cache or request count")
    # Plain boundary certificates remain valid without the second family.
    points = proof.get("points", [[] for _ in sequences])
    mask, point_mask = proof["chosen"], proof.get("point_subset", 0)
    require(len(points) == n and all(type(m) is int and 0 <= m < (1 << n) for m in (mask, point_mask)),
            "invalid request subset")
    demand, gap_demand = Counter(), Counter()
    boundaries = gap_credit = live = 0
    per_request = []
    for i, rows in enumerate(sequences):
        require(rows and all(row and all(type(k) is int and k >= 0 for k in row) for row in rows),
                "invalid key sequence")
        cuts = proof["cuts"][i]
        visits = appearances(rows, cuts)
        charges, cost = gap_charges(rows, points[i], slots)
        per_request.append(max(len(visits), sum(visits.values()) - slots*len(cuts),
                               sum(charges.values()) - cost))
        live = max(live, peak_live(rows))
        for k, count in visits.items():
            demand[k] = max(demand[k], count if mask & 1 << i else 1)
            gap_demand[k] = max(gap_demand[k], charges[k] if point_mask & 1 << i else 1)
        if mask & 1 << i:
            boundaries += len(cuts)
        if point_mask & 1 << i:
            gap_credit += cost
    # Each key belongs to one request attaining its maximum. The two
    # certificates may charge the same load, so combine by maximum only.
    credit = slots*boundaries
    one = dict.fromkeys(demand, 1)
    cold = len(demand)
    distinct_segments = max(cold, sum(demand.values())-credit)
    gap_floor = max(cold, sum(gap_demand.values())-gap_credit)
    overlap = overlap_floor(per_request, slots, lanes)
    loads = max(distinct_segments, gap_floor, overlap, cold+int(live > slots))
    batches = max(separated(one, experts, width), (loads+width-1)//width,
                  separated(demand, experts, width)-credit, separated(gap_demand, experts, width)-gap_credit)
    return dict(distinct=cold, unavoidable_reloads=loads-cold, min_loads=loads,
                min_batches=batches, cuts=boundaries, key_floor=distinct_segments, gap_floor=gap_floor,
                concurrency_floor=overlap, min_slots_no_reload=max(live, (slots+1) if loads > cold else 1),
                sufficient_slots=cold, contributing_requests=mask.bit_count())


def subset(counts, fees):
    # Ignore requests whose repeated charges cannot pay for their cuts.
    active = [i for i, tab in enumerate(counts) if sum(tab.values())-len(tab) > fees[i]]
    gain, compressed = combine([counts[i] for i in active], [fees[i] for i in active])
    return gain, sum(1 << i for pos, i in enumerate(active) if compressed & 1 << pos)


def solve(sequences, slots, experts, width, lanes=16):
    require(1 <= len(sequences) <= 16, "expected 1–16 independent chains")
    best, counts, points, charges, fees = [], [], [], [], []
    for rows in sequences:
        score, cuts = partition(rows, slots)
        table = appearances(rows, cuts)
        require(score == sum(table.values())-slots*len(cuts), "incorrect cut score")
        best.append(cuts)
        counts.append(table)
        extra, locations = gap_partition(rows, slots)
        tab, fee = gap_charges(rows, locations, slots)
        require(extra + len(tab) == sum(tab.values())-fee >= score, "incorrect gap score")
        points.append(locations)
        charges.append(tab)
        fees.append(fee)
    gain, mask = subset(counts, [slots*len(cuts) for cuts in best])
    improvement, point_mask = subset(charges, fees)
    witness = dict(chosen=mask, cuts=best, point_subset=point_mask, points=points)
    summary = check(sequences, slots, experts, width, witness, lanes)
    require(gain + summary["distinct"] == summary["key_floor"] and
            improvement + summary["distinct"] == summary["gap_floor"], "incorrect joint certificate")
    return summary, witness


def aligned(sequences, lanes):
    """One legal admission and traversal order, with later rows held back."""
    require(1 <= lanes <= 16 and 1 <= len(sequences) <= 16, "bad wave dimensions")
    waves = []
    for i in range(0, len(sequences), lanes):
        active = sequences[i:i+lanes]
        for group in zip_longest(*active, fillvalue=()):
            waves.append(tuple(sorted(set().union(*group))))
    return waves


def preferences(waves):
    """Sort farthest first, reversing future preferences within each next wave.

    One backwards pass assigns integer priorities for arbitrary-length
    ties. The resulting list is reusable across slot budgets.
    """
    end = sum(len(row) for row in waves)
    start = end
    future, priorities = {}, []
    for wave in reversed(waves):
        require(wave and len(wave) == len(set(wave)), "expected nonempty demand sets")
        order = sorted(((future.get(k, end), k) for k in wave), reverse=True)
        priorities.append(order)
        start -= len(order)
        for rank, (_, k) in enumerate(order):
            future[k] = start+rank
    return priorities[::-1]


def allocation(priorities, slots):
    """Place hits first, then mandatory fills, in actual cache slots."""
    require(slots >= 1, "no cache")
    held, heap, schedule = {}, [], []
    for order in priorities:
        # Serving resident keys first makes their slots available. Put
        # the most valuable miss last so it survives the compulsory fill.
        hits, misses = [], []
        for pair in order:
            (hits if pair[1] in held else misses).append(pair)
        step = []
        for due, k in (*hits, *misses):
            if k in held:
                slot = held[k][0]
            elif len(held) < slots:
                slot = len(held)
            else:
                # Entries predating a more recent hit are stale.
                while True:
                    expiry, victim = heappop(heap)
                    if victim in held and held[victim][1] == -expiry:
                        slot, _ = held.pop(victim)
                        break
            held[k] = slot, due
            heappush(heap, (-due, k))
            step.append((k, slot))
        if len(heap) > 2*slots:
            heap = [(-due, k) for k, (_, due) in held.items()]
            heapify(heap)
        schedule.append(step)
    return schedule


def replay_slots(waves, slots, schedule):
    """Use only current row demand and a table of physical slot occupants."""
    require(slots > 0, "no cache")
    cache, resident = {}, {}
    loads = 0
    for wave, step in zip(waves, schedule, strict=True):
        demand = set(wave)
        require(len(step) == len(demand), "wrong number of accesses")
        for k, slot in step:
            require(type(slot) is int and 0 <= slot < slots and k in demand, "bad slot or missing demand")
            demand.remove(k)
            if cache.get(slot) == k:
                continue
            require(k not in resident, "unnecessary move while resident")
            if slot in cache:
                del resident[cache[slot]]
            cache[slot] = k
            resident[k] = slot
            loads += 1
        require(not demand, "incomplete wave")
    return loads


def optimum(waves, slots):
    """Exact for the supplied order of sets. Other orders may need fewer loads."""
    require(bool(waves), "missing waves")
    schedule = allocation(preferences(waves), slots)
    cost = replay_slots(waves, slots, schedule)
    # The separate cut argument is sometimes tight. Its verifier never
    # consults the slot trace or next-use order.
    extra, cuts = gap_partition(waves, slots)
    counts, fee = gap_charges(waves, cuts, slots)
    floor = sum(counts.values())-fee
    require(len(counts)+extra == floor <= cost, "wave schedule beats gap bound")
    peak = peak_live(waves)
    require((cost == len(counts)) == (slots >= peak), "cache threshold disagrees")
    return dict(min_loads=cost, gap_floor=floor, min_slots_no_reload=peak)


def diagnose(rows, plan, metrics):
    sequences = routes(rows, plan["experts"])
    bound, _ = solve(sequences, plan["slots"], plan["experts"], plan["effective_span"], plan["lanes"])
    loads, batches = metrics["fetches"], metrics["read_batches"]
    require(bound["min_loads"] <= loads and bound["min_batches"] <= batches,
            "observed fewer loads than the independent cache bound allows")
    ordered = optimum(aligned(sequences, plan["lanes"]), plan["slots"])
    require(bound["min_loads"] <= ordered["min_loads"], "constructed schedule beats joint bound")
    return dict(bound, aligned_cache=ordered, removable_loads_at_most=loads-bound["min_loads"],
                removable_batches_at_most=batches-bound["min_batches"])
