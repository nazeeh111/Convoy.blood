"""Proof of a load floor under a bound on out-of-order expert work.

Only the verifier and the observed execution need to agree on semantics.
No optimality of the search is needed for the lower bound.
"""
from __future__ import annotations

from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass
from heapq import heappop, heappush

from cache_bound import Frontier, aligned, allocation, preferences, replay_slots, require


@dataclass(frozen=True)
class Demand:
    waves: list | range
    shortest: int
    distinct: int
    gaps: Counter

    @classmethod
    def collect(cls, lanes):
        require(1 <= len(lanes) <= 16 and all(lanes) and all(row for seq in lanes for row in seq),
                "use one to sixteen nonempty requests with nonempty rows")
        waves = aligned(lanes, len(lanes))
        last, gaps = {}, Counter()
        for i, wave in enumerate(waves):
            for k in wave:
                if k in last:
                    gaps[last[k], i] += 1
                last[k] = i
        return cls(waves, min(map(len, lanes)), len(last), gaps)

    def cost(self, slots):
        # Replay real slot numbers, irrespective of how we choose the cuts.
        require(not isinstance(self.waves, range), "explicit routes required for slot replay")
        schedule = allocation(preferences(self.waves), slots)
        return replay_slots(self.waves, slots, schedule)


def toll(point, shortest, slots):
    # Even marks exclude gaps starting here. With a short retired lane
    # the last use in this prefix may be earlier, so drop the discount.
    return slots - int(point % 2 == 0 and point // 2 < shortest)


def search(demand, slots, lead):
    """Maximize covered consecutive gaps minus cut costs by range updates."""
    require(type(slots) is int and slots > 0 and type(lead) is int and lead >= 0,
            "invalid slot or lead limit")
    length = 2 * (len(demand.waves) - lead - 1)
    if length <= 0:
        return []
    starts = Counter()
    ends = [[] for _ in range(length)]
    for (i, j), amount in demand.gaps.items():
        if j-i <= lead:
            continue
        a, b = 2*i+1, 2*(j-lead)
        starts[a] += amount
        if b < length:
            ends[b].append((a, amount))
    # For a potential previous point, keep its earned score plus all
    # currently coverable gaps which the previous point did not hit.
    tree = Frontier(length)
    tree.open(0, 0, 0)
    best = (0, 0, 0)
    path = [0]
    for point in range(1, length):
        if starts[point]:
            tree.add(0, point-1, starts[point])
        for a, amount in ends[point]:
            tree.add(0, a-1, -amount)
        score, neg, prev = tree.best[1]
        path.append(prev)
        score -= toll(point, demand.shortest, slots)
        tree.open(point, score, 1-neg)
        best = max(best, (score, neg-1, point))
    _, _, point = best
    cuts = []
    while point:
        cuts.append(point)
        point = path[point]
    return cuts[::-1]


def verify(waves, shortest, slots, lead, cuts):
    """Count forced separations directly from the demands and chosen marks.

    Assign a separated gap to the first eligible cut only. A whole
    certificate can be checked even without trusting the optimizer.
    """
    require(type(slots) is int and slots > 0 and type(lead) is int and lead >= 0 and
            type(shortest) is int and 1 <= shortest <= len(waves), "invalid verification limits")
    previous = 0
    credits = {}
    for point in cuts:
        require(type(point) is int and previous < point < 2*(len(waves)-lead-1), "invalid proof mark")
        credits[point] = -(slots-1 if point % 2 == 0 and point < 2*shortest else slots)
        previous = point
    seen = {}
    for j, wave in enumerate(waves):
        for key in wave:
            if key in seen:
                idx = bisect_left(cuts, 2*seen[key]+1)
                if idx < len(cuts) and cuts[idx]//2 + lead < j:
                    credits[cuts[idx]] += 1
            seen[key] = j
    return credit(len(seen), credits)


def credit(distinct, credits):
    # If a prefix is late, discard every charge assigned to it. Negative
    # contributions can always be ignored, as no gap is counted twice.
    gains = Counter()
    for point, value in credits.items():
        if value > 0:
            gains[point//2] += value
    return distinct + sum(gains.values()), gains


def packing(demand, slots, lead):
    """Independent interval relaxation. Keep the earliest ending gaps.

    A saved gap occupies every mark in its interval. On overflow discard
    the survivor with the latest end. Empty intervals cost nothing.
    """
    opening = [[] for _ in demand.waves]
    for (i, j), count in demand.gaps.items():
        if i + lead < j:
            opening[i].append((j-lead, count))
    closing = Counter()
    heap = []
    active = rejected = 0
    for i, events in enumerate(opening):
        active -= closing.pop(i, 0)
        for phase in (0, 1):
            cap = slots - int(not phase and i < demand.shortest)
            if phase:
                for end, count in events:
                    heappush(heap, -end)
                    closing[end] += count
                    active += count
            while active > cap:
                end = -heap[0]
                take = min(active-cap, closing[end])
                active -= take
                rejected += take
                closing[end] -= take
                if not closing[end]:
                    heappop(heap)
    return demand.distinct + rejected


def certificate(demand, slots, lead):
    cuts = search(demand, slots, lead)
    if isinstance(demand.waves, range):
        # Public aggregate inputs carry only counts of gaps, no expert IDs.
        credits = {p: -toll(p, demand.shortest, slots) for p in cuts}
        for (i, j), count in demand.gaps.items():
            at = bisect_left(cuts, 2*i+1)
            if at < len(cuts) and cuts[at]//2+lead < j:
                credits[cuts[at]] += count
        floor, gains = credit(demand.distinct, credits)
    else:
        floor, gains = verify(demand.waves, demand.shortest, slots, lead, cuts)
    require(floor == packing(demand, slots, lead), "packing and cut proof disagree")
    return dict(lead=lead, floor=floor, cuts=cuts, charges=sorted(gains.values(), reverse=True))


def exceptions(proof, target):
    """Minimum number of different prefix indices violating the stated lead."""
    shortfall = proof["floor"] - target
    if shortfall <= 0:
        return 0
    for i, amount in enumerate(proof["charges"], 1):
        shortfall -= amount
        if shortfall <= 0:
            return i
    return None


def inverse(demand, slots, target):
    """Smallest lead not ruled out by the interval relaxation for this budget."""
    if demand.distinct > target:
        return None
    low, high = -1, len(demand.waves)-1
    while high-low > 1:
        mid = (low+high)//2
        if packing(demand, slots, mid) > target:
            low = mid
        else:
            high = mid
    if low >= 0:
        require(certificate(demand, slots, low)["floor"] > target, "failed to certify necessary lead")
    return high


def exposure(demand, slots, lead, target, period):
    """Disjoint proof marks give additive *prefix counts*, never additive loads.

    For each parity separately, partition all marks into residue classes.
    A late prefix can erase credits in only one member of that family.
    """
    require(type(period) is int and 1 <= period <= len(demand.waves), "invalid period")
    length = len(demand.waves) - lead - 1
    if target < demand.distinct:
        return None
    if length <= 0:
        return 0
    totals = []
    for phase in (0, 1):
        # A gap with a choice of more than one mark in a class takes
        # just the first. Difference array updates keep this linear.
        delta = [0]*(length+1)
        for (i, j), amount in demand.gaps.items():
            start = i + 1 - phase
            end = min(start + period, j-lead)
            if start < end:
                delta[start] += amount
                delta[end] -= amount
        running = 0
        by_class = [[] for _ in range(period)]
        for k in range(length):
            running += delta[k]
            gain = running-toll(2*k+phase, demand.shortest, slots)
            if gain > 0:
                by_class[k%period].append(gain)
        late = 0
        for values in by_class:
            margin = demand.distinct+sum(values)-target
            for value in sorted(values, reverse=True):
                if margin <= 0:
                    break
                margin -= value
                late += 1
        totals.append(late)
    return max(totals)


def required_slots(demand, lead, target):
    """First capacity the cut proof cannot exclude. Success is not guaranteed."""
    if demand.distinct > target:
        return None
    low, high = 0, demand.distinct
    while high-low > 1:
        mid = (low+high)//2
        if packing(demand, mid, lead) > target:
            low = mid
        else:
            high = mid
    if low:
        require(certificate(demand, low, lead)["floor"] > target, "failed to certify slot requirement")
    return high


def pressure(demand, slots, lead, target):
    proof = certificate(demand, slots, lead)
    forced = exceptions(proof, target)
    if forced:
        # Different periods give alternative proofs, never cumulative counts.
        # Test short periods densely and longer ones geometrically.
        n = len(demand.waves)
        periods = set(range(1, min(32, n)+1))
        period = 48
        while period <= n:
            periods.add(period)
            period += period//2
        forced = max(forced, max(exposure(demand, slots, lead, target, p) for p in periods))
    return dict(lead=lead, minimum_loads=proof["floor"], late_prefixes=forced,
                necessary_slots=required_slots(demand, lead, target))
