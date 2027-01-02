"""Independent, deterministic reference for the changing-price decoder host.

No weights, native code or system clock. Only capture() can expose new
router choices to the scheduler. Model synchronous issue with no failures
or oversleep and constant cost per rank. Each lane can finish independently.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import struct

from sweep_replay import deadline_owner, owner as sweep_owner


def policies(width, window, ordered=False, ready=False, progress=False):
    arms = {}
    for w in range(1, width+1):
        for g in sorted({0, window}):
            arms[f"fixed-{w}-{g}"] = dict(adaptive=False, width=w, window=g)
    if ordered:
        arms.update({name.replace("fixed-", "deadline-"): dict(arm, deadline=True)
                     for name, arm in arms.items()})
    if progress:
        if not ordered:
            raise ValueError("progress order is incompatible with a relaxed sweep")
        arms.update({name.replace("fixed-", "progress-"): dict(arm, progress=True)
                     for name, arm in arms.items() if name.startswith("fixed-")})
    if ready:
        arms["stall-only"] = dict(adaptive=True, width=width, window=window, ready=False)
    arms["adaptive"] = dict(adaptive=True, width=width, window=window, ready=ready)
    if progress:
        for name, arm in arms.items():
            arm.setdefault("progress", name == "adaptive")
    return arms


@dataclass
class Row:
    last: int
    layer: int
    since: int
    # Original rank for each unserved expert. Dict order is router order.
    mask: dict[int, int | tuple[int, ...]]
    started: bool = False


@dataclass
class PromptTrace:
    """Sequences of actual graph callbacks, including multi-token prompt chunks."""
    routes: list
    levels: list[int]
    top: int
    prefill: int

    def __len__(self):
        return len(self.routes)

    def __getitem__(self, i):
        return self.routes[i]


def group_ready(board, ready, owner, anchor, cache):
    """A repeated destination saves a wait, even within one prompt chunk."""
    layer = board[owner].layer
    for j in ready:
        row = board[j]
        if any((row.layer, k) in cache for k in row.mask):
            return True
        if row.layer == layer:
            if anchor-1 in row.mask or anchor+1 in row.mask:
                return True
            positions = row.mask.get(anchor)
            if positions is not None and (j != owner or
                    (isinstance(positions, tuple) and len(positions) > 1)):
                return True
    return False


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
    if profile != 'warm' and band in (1, 3):
        price = 1000*((8+300*count) if profile == "payload" else (300+8*count))
    else:
        price = 400*(1+count)
    if profile in ("one-stripe", "rotating"):
        part = batch%3 if profile == "rotating" else 2
        return tuple(price if i == part else 0 for i in range(3))
    q, rem = divmod(price, 3)
    return q, q, q+rem


def segment(keys, anchor, width):
    """Split a run starting at its lowest demanded ID, with no dense bitmap."""
    lo = anchor
    while lo-1 in keys:
        lo -= 1
    first = lo+(anchor-lo)//width*width
    count = 1
    while count < width and first+count in keys:
        count += 1
    return first, count


def predict(group, layers, profile, arm, slots=8):
    """Predict every event from the route file, without reading a Blood trace."""
    log, counters, _ = simulate(group, layers, profile, arm, slots, record=True)
    return log, counters


def simulate(group, layers, profile, arm, slots, *, record=False, sweep=0, intervention=None):
    """One cold, independent wave. Empty lanes keep their places in the ring."""
    n = len(group)
    rows = list(map(len, group))
    full = any(isinstance(seq, PromptTrace) for seq in group)
    if not (1 <= n <= 16 and layers >= 1 and any(rows) and (full or all(k%layers == 0 for k in rows))
            and 1 <= arm["width"] <= min(slots, 16) and 0 <= arm["window"] <= 10000
            and profile in ("warm", "startup", "payload", "one-stripe", "rotating")
            and 0 <= sweep <= 4096 and not (sweep and arm.get("deadline"))):
        raise ValueError("invalid decoder wave")
    first = next(seq for seq in group if seq)
    top = first.top if isinstance(first, PromptTrace) else len(first[0])
    if not 1 <= top <= 16:
        raise ValueError("invalid rank count")
    arrival = [(i*5 % layers)*(300_000+5_800*top) for i in range(n)]
    due = arrival.copy()
    finish = [0]*n
    if full:
        for seq in group:
            if not seq:
                continue
            if (not isinstance(seq, PromptTrace) or seq.top != top or len(seq.levels) != len(seq) or
                    not 1 <= seq.prefill <= len(seq) or (len(seq)-seq.prefill)%layers or
                    any(not 0 <= level < layers for level in seq.levels)):
                raise ValueError("invalid callback trace")
        total = sum(len(route) for seq in group for route in seq)
    else:
        total = sum(rows)*top
    prefill = [seq.prefill if seq else 0 for seq in group] if full else [0]*n
    first_output = [0]*n
    mixed = prompt_shared = all_shared = 0
    primary = arm
    bonus_groups = bonus_keys = 0
    feedback = Reference(arm["width"])
    cache = OrderedDict()
    pinned = None
    pos, sample = [0]*n, [not full]*n
    board = [Row(0, 0, 0, {}) for _ in group]
    turn = pivot = cursor = now = done = batches = gap = tight = nearby = 0
    log = bytearray()
    loads = hits = dispatches = groups = read_ns = urgent = shared = 0
    wait_calls = wait_ns = idle_ns = 0

    def emit(kind, count, row, a, b):
        if record:
            log.extend(struct.pack("<HHIII" if full else "<BBHBB", kind, count, row, a, b))

    def level(i):
        return group[i].levels[pos[i]] if full else pos[i]%layers

    def capture(i, age_base):
        route = group[i][pos[i]]
        if not full or len(route) == top:
            if len(route) != top or len(set(route)) != top or min(route) < 0:
                raise ValueError("invalid expert selection")
            pending = {k:r for r,k in enumerate(route)}
        else:
            if pos[i] >= prefill[i] or not 1 <= len(route) <= 64*top or len(route)%top or min(route) < 0:
                raise ValueError("invalid prompt selections")
            ranks = {}
            for start in range(0, len(route), top):
                if len(set(route[start:start+top])) != top:
                    raise ValueError("duplicate expert in a token")
                for r in range(start, start+top):
                    ranks.setdefault(route[r], []).append(r)
            pending = {k:tuple(items) for k,items in ranks.items()}
        board[i] = Row(age_base, level(i), now, pending)

    def wait(micros):
        nonlocal now, wait_calls, wait_ns, idle_ns
        target = min(due[i] for i in range(n) if pos[i] < rows[i] and not board[i].mask)
        elapsed = max(0, target-now)
        if micros:
            elapsed = min(micros*1000, elapsed)
            wait_calls += 1
            wait_ns += elapsed
        else:
            idle_ns += elapsed
        emit(0, elapsed >> 16, micros, elapsed & 255, elapsed >> 8 & 255)
        now += elapsed

    def dispatch(layer, key, fresh):
        nonlocal done, now, gap, hits, dispatches, shared, all_shared, prompt_shared, mixed
        size = readers = decoders = 0
        for j, row in enumerate(board):
            if row.layer != layer or key not in row.mask:
                continue
            readers += 1
            decoders += pos[j] >= prefill[j]
            ranks = row.mask.pop(key)
            if isinstance(ranks, int):
                size += 1
                emit(2, j, pos[j], ranks, key)
            else:
                size += len(ranks)
                for r in ranks:
                    emit(2, j, pos[j], r, key)
            gap = max(gap, turn-row.last)
            row.last = turn
            row.started = True
        if size:
            emit(3, size, layer, key, int(fresh))
            dispatches += 1
            hits += not fresh
            shared += fresh and decoders > 1
            all_shared += fresh and readers > 1
            prompt_shared += fresh and readers-decoders > 1
            mixed += fresh and 0 < decoders < readers
            done += size
            now += 5_000*size
        elif fresh:
            raise ValueError("predicted an unused expert")

    eof = False
    while done < total:
        # Advancing a token consumes one graph poll. A read can still
        # discover the new row later in the same turn.
        active = []
        for i in range(n):
            if pos[i] == rows[i]:
                continue
            active.append(i)
            if sample[i]:
                sample[i] = False
            elif not board[i].mask and due[i] <= now:
                capture(i, turn)
        # The finite inbox initially fills every lane. When a lane
        # retires, the engine checks for more input before its first
        # idle sleep. The next pass then observes EOF.
        check_inbox = not eof and len(active) < n
        eof |= check_inbox
        ready = [i for i in active if board[i].mask]
        if not ready:
            if not check_inbox:
                wait(0)
            continue
        # An intervention can switch rules only at a real opportunity to
        # wait or issue work. Empty polls never consume one of these choices.
        watching = False
        if intervention is not None:
            arm = intervention.choose(primary)
            watching = intervention.watching
            if watching:
                intervention.snapshot(now, done, turn, cursor, pivot, board, cache, feedback,
                                      pos, due, sample, finish, eof, batches, waits=wait_calls, pinned=pinned)
        adaptive = arm["adaptive"]
        immediate = arm.get("ready", False)
        window = 1_000*arm["window"]
        width = feedback.width if adaptive else arm["width"]
        near = (immediate or width > 1) if adaptive else arm.get("deadline", False)
        # After an arbitrary prefix a cyclic preference must still respect
        # the deadlines it inherits. Check even the all-fixed endpoint.
        progress = arm.get("progress", False)
        ordered = not sweep and (adaptive or near or progress or intervention is not None)
        forced = False
        if sweep:
            owner, forced = sweep_owner(board, cursor, pivot, layers, turn, sweep)
            constrained = False
        elif ordered:
            owner, constrained = deadline_owner(board, cursor, pivot, layers, turn, near=near,
                                                progress=pos if progress else None)
        else:
            owner, constrained = min(ready, key=lambda j: (j-cursor)%n), False
        row = board[owner]
        layer = row.layer
        anchor = next((k for k in row.mask if (layer, k) in cache), next(iter(row.mask)))
        hit = (layer, anchor) in cache
        if not hit and window and len(ready) != len(active) and all(not board[j].started for j in ready):
            grace = min(window, feedback.grace, feedback.latest) if adaptive and width > 1 else (0 if adaptive else window)
            left = grace - (now-min(board[j].since for j in ready))
            if adaptive and left > 0 and group_ready(board, ready, owner, anchor, cache):
                left = 0
            micros = (left+(0 if adaptive else 999))//1000
            if micros > 0:
                start = now
                wait(micros)
                if watching:
                    intervention.action = dict(kind="wait", limit_us=micros, elapsed_ns=now-start)
                continue
        turn += 1
        nearby += int(ordered and near and not progress)
        tight += int(constrained)
        urgent += int(forced)
        pivot, cursor = layer, (owner+1)%n
        start = now
        count, stripes = 1, (0, 0, 0)
        if hit:
            cache.move_to_end((layer, anchor))
            dispatch(layer, anchor, False)
            pinned = (layer, anchor)
        else:
            cold = {k for j in ready if board[j].layer == layer for k in board[j].mask if (layer, k) not in cache}
            limit = width
            if immediate and sum(board[j].layer == layer for j in ready) >= 2:
                limit = arm["width"]
            first, count = segment(cold, anchor, limit)
            if count > width:
                bonus_groups += 1
                bonus_keys += count-width
            wide_path = count > 1 or ((not adaptive or immediate) and arm["width"] > 1)
            while len(cache)+count > slots:
                # The scalar loader chooses a victim before joining the
                # preceding multiply. A range instead reserves ordinary
                # LRU slots and joins before overwriting any pinned one.
                victim = next(iter(cache))
                if not wide_path and victim == pinned and len(cache) > 1:
                    victim = next(v for v in cache if v != pinned)
                del cache[victim]
                if wide_path:
                    dispatch(*victim, False)
            band = min(4, done*5//total)
            stripes = matrix_times(profile, band, count, batches)
            read_ns += sum(stripes)
            now += sum(stripes)
            batches += 1
            loads += count
            groups += count > 1
            emit(1, count, layer, first, band)
            for k in range(first, first+count):
                cache[layer, k] = True
            for j in active:
                if (not board[j].mask and not board[j].started and due[j] <= now and level(j) == layer):
                    capture(j, turn if wide_path else turn-1)
            for offset in range(count):
                pinned = (layer, first+(anchor-first+offset)%count)
                dispatch(*pinned, True)
        if watching:
            intervention.action = dict(kind="hit" if hit else "read", lane=owner+1,
                                       layer=layer, width=0 if hit else count,
                                       anchor_offset=0 if hit else anchor-first,
                                       drain=False if hit else wide_path, elapsed_ns=now-start,
                                       ranks=done-intervention.before["ranks"])
            if full:
                intervention.action["stage"] = "prompt" if pos[owner] < prefill[owner] else "decode"
        for j in active:
            if board[j].mask or not board[j].started:
                continue
            # release_rows joins once before releasing any completed row.
            pinned = None
            board[j].started = False
            pos[j] += 1
            emit(4, j, pos[j], 0, 0)
            if pos[j] == prefill[j]:
                first_output[j] = now-arrival[j]
                if intervention is not None:
                    intervention.complete(j, now, arrival[j], done, loads, batches, read_ns, wait_ns, idle_ns, first=True)
            sample[j] = pos[j] >= prefill[j] and (pos[j]-prefill[j])%layers == 0
            if pos[j] == rows[j]:
                finish[j] = now-arrival[j]
                if intervention is not None:
                    intervention.complete(j, now, arrival[j], done, loads, batches, read_ns, wait_ns, idle_ns)
            extra = 300 if (pos[j]+11*j)%17 == 0 else 0
            due[j] = now+3_000*(50+(37*j+19*pos[j])%101+extra)
        if adaptive or intervention is not None:
            # The isolated one-choice test returns to the original policy
            # with the dwell time it actually observed on that choice.
            feedback.observe(stripes, now-start, count)
    if (pos != rows or done != total or gap > n+sweep or hits+loads != dispatches or
            any(bool(length) != bool(t) for length, t in zip(rows, finish, strict=True)) or
            now != 5_000*total+read_ns+wait_ns+idle_ns):
        raise ValueError("incomplete reference, unbalanced time or overdue row")
    adaptive = primary["adaptive"]
    counters = dict(owner_turns=turn, max_turn_gap=gap, tight_turns=tight, layer_turns=nearby,
                    urgent_turns=urgent, rank_outputs=done, decode_shared_reads=shared, dispatches=dispatches,
                    fetches=loads, hits=hits, read_ns=read_ns, read_batches=batches, elapsed_ns=now,
                    adaptive_wait_calls=wait_calls if adaptive else 0, adaptive_wait_ns=wait_ns if adaptive else 0,
                    adaptive_grouped_reads=groups if adaptive else 0, adaptive_filtered_ns=feedback.filtered,
                    adaptive_recovered_ns=feedback.recovered, adaptive_increases=feedback.increases,
                    adaptive_decreases=feedback.decreases, adaptive_slow_windows=feedback.slow,
                    adaptive_fast_windows=feedback.fast, adaptive_peak_span=feedback.peak if adaptive else 0,
                    adaptive_span=feedback.width if adaptive else 0)
    if primary.get("progress"):
        counters["progress_order"] = True
    if primary.get("ready"):
        counters.update(adaptive_ready_groups=bonus_groups, adaptive_ready_keys=bonus_keys)
    details = dict(completion=finish, wait_ns=wait_ns, idle_ns=idle_ns, groups=groups)
    if full:
        if any(not 0 < first_output[i] <= finish[i] for i in range(n) if rows[i]):
            raise ValueError("missing first graph completion")
        details.update(first_output=first_output, all_shared=all_shared, prompt_shared=prompt_shared, mixed=mixed)
    return log, counters, details
