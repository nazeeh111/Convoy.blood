"""Independent, deterministic reference for the changing-price decoder host.

No weights, native code or system clock. Only capture() can expose new
router choices to the scheduler. Simulate the synchronous, eight-slot
comparison with no failures or oversleep and constant cost per rank.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import struct

from extents import anchored
from sweep_replay import deadline_owner


@dataclass
class Row:
    last: int
    layer: int
    since: int
    # Original rank for each unserved expert. Dict order is router order.
    mask: dict[int, int]
    started: bool = False


class Reference:
    """Independent arithmetic on synthetic samples of the three matrices."""
    def __init__(self, ceiling):
        self.ceiling = ceiling
        self.width = self.peak = 1
        self.previous = None
        self.window = []
        self.latest = self.grace = self.increases = self.decreases = self.filtered = self.recovered = 0
        self.slow = self.fast = 0

    def observe(self, stripes, elapsed, keys):
        price = sum(stripes)
        ordinary = min(price, sorted(stripes)[1]*3)
        prev, self.previous = self.previous, None
        vote = ordinary
        if price >= 16_000*keys and 2*price >= elapsed and 2*ordinary < price:
            part = stripes.index(max(stripes))
            self.previous = part, price
            if prev is not None and prev[0] == part:
                vote = max(ordinary, min(2*prev[1], price))
        self.filtered += price-vote
        self.recovered += vote-ordinary
        current = vote//keys if self.previous is None else 0
        self.latest = current//8 if current >= 16_000 else 0
        total = max(elapsed, keys*32_000)
        shift = 0
        while (total >> shift) > 4_000_000:
            shift += 1
        self.window.append((vote >> shift, total >> shift, self.previous is None))
        if len(self.window) < 4:
            return
        blocked, served = (sum(x[i] for x in self.window) for i in (0, 1))
        slow = [ordinary for read, duration, ordinary in self.window if 2*read >= duration]
        self.grace = 0
        new = self.width
        if len(slow) >= 3 and 2*blocked >= served:
            new = min(self.ceiling, 2*self.width)
            self.slow += 1
            if sum(slow) >= 3:
                self.grace = blocked//32
        elif 4*blocked <= served or sum(4*r <= t for r, t, _ in self.window) >= 3:
            new = (self.width+1)//2
            self.fast += 1
        self.increases += new > self.width
        self.decreases += new < self.width
        self.peak = max(new, self.peak)
        self.width = new
        self.window.clear()


def matrix_times(profile, band, count, batch):
    if band in (1, 3):
        price = 1000*((8+300*count) if profile == "payload" else (300+8*count))
    else:
        price = 400*(1+count)
    if profile in ("one-stripe", "rotating"):
        part = batch%3 if profile == "rotating" else 2
        return tuple(price if i == part else 0 for i in range(3))
    q, rem = divmod(price, 3)
    return q, q, q+rem


def predict(group, layers, profile, arm, slots=8):
    """Predict every event from the route file, without reading a Blood trace."""
    n = len(group)
    rows, top = len(group[0]), len(group[0][0])
    due = [(i*5 % layers)*(300_000+5_800*top) for i in range(n)]
    total = n*rows*top
    adaptive = arm["adaptive"]
    ordered = adaptive or arm.get("deadline", False)
    window = 1_000*arm["window"]
    feedback = Reference(arm["width"])
    cache = OrderedDict()
    pos, sample = [0]*n, [True]*n
    board = [Row(0, 0, 0, {}) for _ in group]
    turn = pivot = cursor = now = done = batches = gap = tight = nearby = 0
    log = bytearray()

    def emit(kind, count, row, a, b):
        log.extend(struct.pack("<BBHBB", kind, count, row, a, b))

    def capture(i, age_base):
        route = group[i][pos[i]]
        board[i] = Row(age_base, pos[i]%layers, now, {k: r for r, k in enumerate(route)})

    def wait(micros):
        nonlocal now
        target = min(due[i] for i in range(n) if pos[i] < rows and not board[i].mask)
        elapsed = max(0, target-now)
        if micros:
            elapsed = min(micros*1000, elapsed)
        emit(0, elapsed >> 16, micros, elapsed & 255, elapsed >> 8 & 255)
        now += elapsed

    def dispatch(layer, key, fresh):
        nonlocal done, now, gap
        size = 0
        for j, row in enumerate(board):
            if row.layer != layer or key not in row.mask:
                continue
            size += 1
            emit(2, j, pos[j], row.mask.pop(key), key)
            gap = max(gap, turn-row.last)
            row.last = turn
            row.started = True
        if size:
            emit(3, size, layer, key, int(fresh))
            done += size
            now += 5_000*size
        elif fresh:
            raise ValueError("predicted an unused expert")

    while done < total:
        # Advancing a token consumes one graph poll. A read can still
        # discover the new row later in the same turn.
        active = []
        for i in range(n):
            if pos[i] == rows:
                continue
            active.append(i)
            if sample[i]:
                sample[i] = False
            elif not board[i].mask and due[i] <= now:
                capture(i, turn)
        ready = [i for i in active if board[i].mask]
        if not ready:
            wait(0)
            continue
        width = feedback.width if adaptive else arm["width"]
        near = not adaptive or width > 1
        if ordered:
            owner, constrained = deadline_owner(board, cursor, pivot, layers, turn, near=near)
        else:
            owner, constrained = min(ready, key=lambda j: (j-cursor)%n), False
        row = board[owner]
        layer = row.layer
        anchor = next((k for k in row.mask if (layer, k) in cache), next(iter(row.mask)))
        hit = (layer, anchor) in cache
        if not hit and window and len(ready) != len(active) and all(not board[j].started for j in ready):
            grace = min(window, feedback.grace, feedback.latest) if adaptive and near else (0 if adaptive else window)
            left = grace - (now-min(board[j].since for j in ready))
            if adaptive and left > 0:
                for j in ready:
                    other = board[j]
                    if any((other.layer, k) in cache for k in other.mask) or (
                            other.layer == layer and any(abs(k-anchor) == 1 or
                            (k == anchor and j != owner) for k in other.mask)):
                        left = 0
                        break
            micros = (left+(0 if adaptive else 999))//1000
            if micros > 0:
                wait(micros)
                continue
        turn += 1
        nearby += int(ordered and near)
        tight += int(constrained)
        pivot, cursor = layer, (owner+1)%n
        start = now
        count, stripes = 1, (0, 0, 0)
        if hit:
            cache.move_to_end((layer, anchor))
            dispatch(layer, anchor, False)
        else:
            cold = {k for j in ready if board[j].layer == layer for k in board[j].mask if (layer, k) not in cache}
            part = anchored(sum(1 << k for k in cold), anchor, width)
            first = (part & -part).bit_length()-1
            count = part.bit_count()
            wide_path = count > 1 or (not adaptive and width > 1)
            while len(cache)+count > slots:
                (old, key), _ = cache.popitem(last=False)
                if wide_path:
                    dispatch(old, key, False)
            band = min(4, done*5//total)
            stripes = matrix_times(profile, band, count, batches)
            now += sum(stripes)
            batches += 1
            emit(1, count, layer, first, band)
            for k in range(first, first+count):
                cache[layer, k] = True
            for j in active:
                if (not board[j].mask and not board[j].started and due[j] <= now and pos[j]%layers == layer):
                    capture(j, turn if wide_path else turn-1)
            for offset in range(count):
                dispatch(layer, first+(anchor-first+offset)%count, True)
        for j in active:
            if board[j].mask or not board[j].started:
                continue
            board[j].started = False
            pos[j] += 1
            emit(4, j, pos[j], 0, 0)
            sample[j] = pos[j]%layers == 0
            extra = 300 if (pos[j]+11*j)%17 == 0 else 0
            due[j] = now+3_000*(50+(37*j+19*pos[j])%101+extra)
        if adaptive:
            feedback.observe(stripes, now-start, count)
    if pos != [rows]*n or done != total or gap > n:
        raise ValueError("incomplete reference or overdue row")
    return log, dict(owner_turns=turn, max_turn_gap=gap, tight_turns=tight, layer_turns=nearby,
                     read_batches=batches, elapsed_ns=now, adaptive_filtered_ns=feedback.filtered,
                     adaptive_recovered_ns=feedback.recovered, adaptive_increases=feedback.increases,
                     adaptive_decreases=feedback.decreases, adaptive_slow_windows=feedback.slow,
                     adaptive_fast_windows=feedback.fast, adaptive_peak_span=feedback.peak if adaptive else 0,
                     adaptive_span=feedback.width if adaptive else 0)
