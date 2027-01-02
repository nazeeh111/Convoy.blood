"""Reconstruct the logical cache and order of an offline Blood engine run."""

from __future__ import annotations

from collections import Counter, defaultdict
from heapq import heapify, heappop, heappush

from cache_bound import require

MAX_RANKS = 1 << 18


def fixed_order(keys, slots, widths=None):
    """Farthest next use, with mandatory admission and optional simultaneous sets."""
    future = [0]*len(keys)
    next_use = {}
    for i in reversed(range(len(keys))):
        key = keys[i]
        future[i] = next_use.get(key, len(keys))
        next_use[key] = i
    held, heap = {}, []
    misses = pos = 0
    for width in (widths if widths is not None else [1]*len(keys)):
        current = set(keys[pos:pos+width])
        require(1 <= width <= slots and len(current) == width, "invalid simultaneous demand")
        new = sum(k not in held for k in current)
        misses += new
        while len(held)+new > slots:
            neg, victim = heappop(heap)
            if held.get(victim) == -neg and victim not in current:
                del held[victim]
        for i in range(pos, pos+width):
            key = keys[i]
            held[key] = future[i]
            heappush(heap, (-future[i], key))
        if len(heap) > 2*slots:
            heap = [(-t, k) for k, t in held.items()]
            heapify(heap)
        pos += width
    require(pos == len(keys), "incomplete order")
    return misses


def chains(records, experts):
    """Continue the previous request's ordinal on each physical lane."""
    from cache_bound import routes
    lanes = [[] for _ in range(records[0]["order_lanes"])]
    for row, seq in zip(records, routes(records, experts), strict=True):
        lanes[row["order_lane"]].extend(seq)
    return [seq for seq in lanes if seq]


def reconstruct(records, experts, batch=None):
    """One-based ordinal of the multiply, slot and freshness are packed together."""
    slots = records[0].get("order_slots")
    require(type(slots) is int and 1 <= slots <= 65536, "missing or invalid audit slot count")
    lanes = records[0].get("order_lanes")
    require(type(lanes) is int and 1 <= lanes <= 16, "invalid engine lane limit")
    previous = [0]*lanes
    offset_rows = [0]*lanes
    decoders = Counter()
    events = {}
    prerequisite = defaultdict(int)
    ranks = 0
    for row in records:
        order = row.get("dispatch_order")
        require(type(row.get("order_slots")) is int and row["order_slots"] == slots and
                type(order) is list and len(order) == len(row["routes"]), "incomplete dispatch audit")
        lane = row.get("order_lane")
        require(type(lane) is int and 0 <= lane < lanes and type(row.get("order_lanes")) is int
                and row["order_lanes"] == lanes, "invalid engine lane identity")
        prev = previous[lane]
        if batch is not None:
            from read_audit import prefill_rows
            prefill = prefill_rows(row["prompt_eval_count"], batch, max(row["layers"])+1)
        for r, (layer, ids, marks) in enumerate(zip(row["layers"], row["routes"], order, strict=True)):
            require(type(marks) is list and len(marks) == len(ids), "missing dispatch ranks")
            ranks += len(ids)
            require(ranks <= MAX_RANKS, "order audit exceeds 262,144 rank destinations")
            end = 0
            dispatched = {}
            for e, mark in zip(ids, marks, strict=True):
                require(type(mark) is int and 0 < mark < 1 << 64, "invalid dispatch mark")
                packed, tag = divmod(mark, 257)
                step, slot = divmod(packed, slots)
                require(prev < step <= MAX_RANKS and dispatched.setdefault(e, step) == step,
                        "invalid dependency or repeated rank dispatch")
                end = max(end, step)
                prerequisite[step] = max(prerequisite[step], prev)
                key = layer*experts + e
                info = key, slot, tag
                if step not in events:
                    events[step] = (info, set())
                actual, group = events[step]
                require(actual == info, "one multiply references inconsistent weights")
                group.add(r + offset_rows[lane])
            if batch is not None and r >= prefill:
                decoders.update(dispatched.values())
            prev = end
        previous[lane] = prev
        offset_rows[lane] += len(order)
    cache, live = {}, set()
    keys, widths = [], []
    batches = remaining = 0
    reserved = set()
    width = base = offset = 0
    # Ties between simultaneous consumers use increasing row order.
    # Count the latest job required by every prefix, including retired lanes.
    ends = defaultdict(int)
    highest = []
    misses = shared = 0
    for step in range(1, len(events)+1):
        require(step in events, "missing dispatch in the engine stream")
        (key, slot, tag), group = events.pop(step)
        if remaining == 0:
            width, offset = ((tag-1)//16+1, (tag-1)%16) if tag else (1, 0)
            base = key-offset
            require(width <= slots and offset < width and key//experts == base//experts ==
                    (base+width-1)//experts, "invalid span geometry")
            if tag:
                require(all(k not in live for k in range(base, base+width)), "span overlaps a resident key")
            widths.append(width)
            reserved.clear()
            first_dispatch = step
            remaining = width
            batches += int(bool(tag))
        require(prerequisite[step] < first_dispatch, "a rank was not ready before its group")
        if tag:
            require(key == base+offset and tag == 1+16*(width-1)+offset and slot not in reserved,
                    "invalid span order or duplicate victim")
            reserved.add(slot)
            offset = (offset+1)%width
            require(key not in live, "fresh load duplicates a resident key")
            if slot in cache:
                live.remove(cache[slot])
            cache[slot] = key
            live.add(key)
            misses += 1
            shared += decoders[step] > 1
        else:
            require(width == 1 and cache.get(slot) == key, "hit does not match the resident slot")
        remaining -= 1
        keys.append(key)
        for ordinal in sorted(group):
            ends[ordinal] = len(highest)
            highest.append(max(ordinal, highest[-1] if highest else 0))
    require(remaining == 0, "incomplete span")
    positions = []
    last = 0
    for r in range(len(ends)):
        last = max(last, ends[r])
        positions.append(highest[last]-r)
    best = fixed_order(keys, slots)
    grouped = fixed_order(keys, slots, widths)
    require(1 <= best <= grouped <= misses <= len(keys) <= ranks, "invalid cache projection")
    return dict(ranks=ranks, dispatches=len(keys), batches=batches, slots=slots,
                lanes=lanes, requests=len(records), decode_shared_reads=shared if batch is not None else None,
                loads=misses, same_groups=grouped, same_order=best,
                replacement_gap=misses-grouped, grouping_gap=grouped-best,
                max_lead=max(positions)), positions
