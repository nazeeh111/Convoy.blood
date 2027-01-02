"""Counterfactual online scheduling over measured, post-prompt MoE routes.

Only a lane's current layer is visible to the picker. Timings are dimensionless
sensitivity parameters. These are read counts and simulated service units,
never predictions of SSD operations or wall-clock speed.
"""
from __future__ import annotations

from collections import OrderedDict
import argparse
import csv
from dataclasses import dataclass
import io
from pathlib import Path
from typing import NamedTuple

from extents import anchored
from replay import selections


class Cost(NamedTuple):
    startup: int
    payload: int
    graph: int
    stagger: bool


# A rank costs one unit. Transfer cost = startup + payload * expert count.
COSTS = {
    "burst": Cost(8,16,40,False),
    "stagger": Cost(8,16,40,True),
    "cheap": Cost(1,0,40,True),
    "slow_graph": Cost(8,16,400,True),
}


@dataclass
class Lane:
    # ids are in original router rank order. A key is unique within a row.
    pos: int = 0
    layer: int = 0
    due: int = 0
    last: int = 0
    ids: tuple[int,...] = ()
    mask: int = 0


def owner(rows, cursor, layer, layers, turn, slack):
    """Cyclic tie break. Once any row ages out, serve the oldest first."""
    best = oldest = None
    distance = layers
    age = -1
    for delta in range(len(rows)):
        i = (cursor + delta) % len(rows)
        r = rows[i]
        if not r.mask:
            continue
        if not slack:
            return i,False
        gap = turn - r.last
        if gap >= slack and gap > age:
            oldest,age = i,gap
        d = (r.layer-layer) % layers
        if d < distance:
            best,distance = i,d
    return (oldest,True) if oldest is not None else (best,False)


def deadline_owner(rows, cursor, layer, layers, turn, *, near=True, progress=None):
    """Reserve unit slots by due time, breaking layer ties by cyclic order."""
    n = len(rows)
    deadlines = [(n - (turn-r.last), i) for i, r in enumerate(rows) if r.mask]
    if not deadlines:
        return None, False
    deadlines.sort()
    limit = n
    # The sorted deadlines must dominate slot numbers, including ties.
    for slot, (due, _) in enumerate(deadlines, 1):
        if not slot <= due <= n:
            raise ValueError("infeasible owner deadline")
        if due == slot:
            limit = min(limit, slot)
    def priority(i):
        if progress is not None:
            return progress[i], (i-cursor)%n
        return ((rows[i].layer-layer) % layers if near else 0, (i-cursor) % n)
    return min((i for due, i in deadlines if due <= limit), key=priority), limit < n


def pack(streams,experts,layers):
    """Validate once, flatten in original order and discard four early steps."""
    steps = min(32,min(map(len,streams.values()))-4)
    if steps <= 0:
        raise ValueError("no shared generated suffix")
    sequences = []
    for stream in streams.values():
        sequence = []
        for token in stream[4:4+steps]:
            if len(token)!=layers:
                raise ValueError("invalid layer count")
            for ids in token:
                if len(ids)!=8 or len(set(ids))!=8 or not (0<=min(ids)<=max(ids)<experts):
                    raise ValueError("invalid top-k")
                sequence.append(tuple(ids))
        sequences.append(sequence)
    return sequences


def simulate(sequences,layers,cost,*,slots=8,width=4,slack=0,share=True,audit=None,replacement=None,observer=None,
             deadline=False):
    """Synchronous issue, no grace. Discover the next route after graph work."""
    n = len(sequences)
    if not (1<=n<=16 and 1<=width<=min(16,slots) and slack>=0 and layers>0):
        raise ValueError("invalid scheduling dimensions")
    if deadline and (slack or not share):
        raise ValueError("deadlines use sharing and no extra turns")
    if not share and (width!=1 or slack):
        raise ValueError("interleaving issues single keys in cyclic order")
    if any(not seq or len(seq)%layers for seq in sequences):
        raise ValueError("incomplete sequence")
    top = len(sequences[0][0])
    solo = top*(1+cost.startup+cost.payload)+cost.graph
    arrivals = [(i*5%layers)*solo if cost.stagger else 0 for i in range(n)]
    rows = [Lane(due=t) for t in arrivals]
    finished = [None]*n
    cache = OrderedDict()
    tokens = sum(len(s)//layers for s in sequences)
    ranks = tokens*layers*top
    seen = reads = batches = hits = assists = shared = 0
    turn = cursor = layer = now = overrides = max_gap = 0
    max_wait = 0
    remaining = n

    def collect(only_layer=None,held=()):
        for i,r in enumerate(rows):
            if r.mask or i in held or finished[i] is not None or r.due>now:
                continue
            if only_layer is not None and r.pos%layers!=only_layer:
                continue
            r.last = turn
            r.layer = r.pos%layers
            r.ids = sequences[i][r.pos]
            r.mask = sum(1<<e for e in r.ids)
            if len(r.ids)!=top or r.mask.bit_count()!=top:
                raise ValueError("malformed row")

    def apply(key,miss):
        nonlocal now,seen,max_gap,max_wait,remaining,shared
        level,e = key
        bit = 1<<e
        lanes = []
        for j,q in enumerate(rows):
            if (not share and j!=pick) or q.layer!=level or not (q.mask&bit):
                continue
            if audit is not None:
                audit.append((j,q.pos,q.ids.index(e),level,e))
            if q.mask.bit_count()==top:
                max_wait = max(max_wait,now-q.due)
            max_gap = max(max_gap,turn-q.last)
            q.last = turn
            q.mask ^= bit
            lanes.append(j)
        if not lanes:
            raise ValueError("no real demand")
        if observer is not None:observer.dispatched(level,e,len(lanes),miss)
        if replacement is not None:
            replacement.observe(key)
        shared += int(miss and len(lanes)>1)
        seen += len(lanes)
        now += len(lanes)
        # Graph release happens after *all* dispatches of the current turn.
        return [j for j in lanes if not rows[j].mask]

    while remaining:
        collect()
        if deadline:
            pick,forced = deadline_owner(rows,cursor,layer,layers,turn)
        else:
            pick,forced = owner(rows,cursor,layer,layers,turn,slack)
        if pick is None:
            now = min(r.due for i,r in enumerate(rows) if finished[i] is None)
            continue
        overrides += forced
        chosen = rows[pick]
        layer = chosen.layer
        cursor = (pick+1)%n
        choices = [(layer,e) for e in chosen.ids if chosen.mask & (1<<e)]
        key = next((k for k in choices if k in cache),choices[0])
        turn += 1
        done = []
        if key in cache:
            hits += 1
            cache.move_to_end(key)
            done.extend(apply(key,False))
        else:
            # Width one, sharing enabled, includes the same eviction assistance.
            mask = 0
            for q in rows:
                if q.layer==layer:
                    mask |= q.mask
            for level,e in cache:
                if level==layer:
                    mask &= ~(1<<e)
            group = anchored(mask,key[1],width)
            lo = (group & -group).bit_length()-1
            keys = [(layer,e) for e in range(lo,lo+group.bit_count())]
            count = max(0,len(cache)+len(keys)-slots)
            # Reserve every victim before an assist can change its score.
            if replacement is not None and count:
                victims = replacement.reserve(cache,count)
                if len(set(victims))!=count or len(victims)!=count:
                    raise ValueError("invalid victim list")
            for v in range(count):
                if replacement is None:
                    old,_ = cache.popitem(last=False)
                else:
                    old = victims[v]
                    del cache[old]
                if share and any(q.layer==old[0] and q.mask & (1<<old[1]) for q in rows):
                    assists += 1
                    hits += 1
                    done.extend(apply(old,False))
            reads += len(keys)
            batches += 1
            if observer is not None:observer.read(layer,lo,len(keys))
            now += cost.startup + cost.payload*len(keys)
            cache.update((k,None) for k in keys)
            if share:
                collect(layer,done)
            offset = key[1]-lo
            for k in keys[offset:]+keys[:offset]:
                done.extend(apply(k,True))
        for j in done:
            row = rows[j]
            row.pos += 1
            if row.pos == len(sequences[j]):
                finished[j] = now-arrivals[j]
                remaining -= 1
            else:
                # The delay depends only on the lane and its own progress.
                # It never depends on future routing, policy or execution time.
                delay = cost.graph
                if cost.stagger:
                    delay = delay*(50+(j*37+row.pos*19)%101)//100
                    if (row.pos+j*11)%17==0:
                        delay += 3*cost.graph
                row.due = now+delay
    if seen!=ranks or now<ranks or max_gap>n+slack or any(r.mask for r in rows):
        raise ValueError("service, time or work invariant failed")
    if not all(0<v<=now for v in finished):
        raise ValueError("unserved request")
    return dict(tokens=tokens,ranks=ranks,fetches=reads,ranges=batches,hits=hits,
                assists=assists,shared_misses=shared,turns=turn,forced=overrides,
                max_turn_gap=max_gap,max_first_wait=max_wait,elapsed_units=now,
                slowest_units=max(finished),sum_completion_units=sum(finished))


def experiment(name,experts,layers,streams):
    seqs = pack(streams,experts,layers)
    for n in (1,4,8,12,16):
        if n>len(seqs):
            continue
        groups = [seqs[i:i+n] for i in range(0,len(seqs)-n+1,n)]
        for profile,cost in COSTS.items():
            # The primary matched comparison differs only in owner selection.
            variants = [("interleaved",8,1,0), ("convoy",8,4,0), ("convoy",8,4,32)]
            if profile=="stagger":
                variants += [("convoy",8,4,d) for d in (8,128)]
                variants += [("convoy",c,w,d) for c,w in ((8,1),(64,4)) for d in (0,32)]
            for mode,slots,width,slack in variants:
                scores = [simulate(group,layers,cost,slots=slots,width=width,slack=slack,
                                   share=mode=="convoy") for group in groups]
                data = {}
                for field in scores[0]:
                    reduce = max if field.startswith(("max_","slowest")) else sum
                    data[field] = reduce(s[field] for s in scores)
                yield dict(model=name,agents=n,groups=len(groups),profile=profile,mode=mode,
                           slots=slots,width=width,sweep_turns=slack,**data)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cache",type=Path,default=Path(".local/traces"))
    p.add_argument("--out",type=Path,default=Path("results/trace/sweep.csv"))
    a = p.parse_args()
    buf = io.StringIO()
    writer = None
    for source in selections(a.cache):
        for row in experiment(*source):
            if writer is None:
                writer = csv.DictWriter(buf,list(row),lineterminator="\n")
                writer.writeheader()
            writer.writerow(row)
            if row["profile"]=="stagger" and row["width"]==4 and row["slots"]==8:
                print(*(row[k] for k in ("model","agents","sweep_turns","fetches","ranges",
                                         "max_turn_gap","elapsed_units")),flush=True)
    if a.out.exists():
        if a.out.read_text()!=buf.getvalue():
            raise ValueError("different replay, please choose a fresh output")
    else:
        a.out.parent.mkdir(parents=True,exist_ok=True)
        with a.out.open("x") as f:
            f.write(buf.getvalue())


if __name__=="__main__":
    main()
