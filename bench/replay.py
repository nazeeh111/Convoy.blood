"""Cold CPU trace replay. No model code, GPU, generated routes or timing assumptions."""
from __future__ import annotations
import argparse
import csv
import hashlib
import io
import json
import tarfile
import urllib.request
from collections import OrderedDict, defaultdict, deque
from pathlib import Path

# Fixed upstream bytes. Do not unpickle downloaded traces or extract a tarball to disk.
INPUTS = {
    "olmoe.npz": (
        "https://raw.githubusercontent.com/yodablocks/moe-expert-locality/"
        "f5e051748a6c5d60f72d6ebc33695b3ce88e8e53/data/olmoe_colab_t4_5067tok.npz",
        "c51593e2a1de887dd6d344e77737c5c70151bd47f46b243b40ef2dc92a8d9c73"),
    "cache.tar.gz": (
        "https://codeload.github.com/dutch1710/moe-cache-lab/tar.gz/"
        "33c4a17374c381b271c17f7f1ad92eaeb50708cc",
        "3dec5590103ee7e28e81673a9536bb6f6c4006b3cf3ca8d23e3ac508c88e7305"),
}


def fetch(root, name):
    url, sha = INPUTS[name]
    path = root / name
    if not path.exists():
        with urllib.request.urlopen(url, timeout=90) as r:
            data = r.read(32 << 20)
        if hashlib.sha256(data).hexdigest() != sha:
            raise ValueError(f"Unexpected download for {name}")
        root.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as out:
            out.write(data)
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        raise ValueError(f"Unexpected bytes in {path}")
    return io.BytesIO(data)


def selections(root):
    import numpy as np
    with np.load(fetch(root, "olmoe.npz"), allow_pickle=False) as z:
        phase = z["phase"]
        requests, trace = z["request"], z["trace"]
        # Cycle code, maths, chat, code. The two 16-request cohorts are disjoint.
        order = [q for i in range(9) for q in (i, 18+i, 27+i, 9+i)]
        streams = {i: trace[(requests == i) & (phase == 1)].tolist() for i in order}
        assert len(streams) == 36 and all(len(s) >= 36 for s in streams.values())
        yield "olmoe", 64, 16, streams
    streams = {}
    with tarfile.open(fileobj=fetch(root, "cache.tar.gz"), mode="r:gz") as tar:
        for entry in sorted(tar.getmembers(), key=lambda e: e.name):
            if "/repetition-1/traces/" not in entry.name or not entry.name.endswith(".jsonl"):
                continue
            records = map(json.loads, tar.extractfile(entry))
            meta = next(records)
            assert meta["model_id"] == "ibm-granite/granite-3.1-1b-a400m-instruct"
            positions = defaultdict(dict)
            for row in records:
                if row["phase"] == "generated":
                    layer, pos = row["layer"], row["token_position"]
                    assert layer not in positions[pos]
                    positions[pos][layer] = row["selected_experts"]
            streams[Path(entry.name).stem] = [[row[l] for l in range(24)]
                                              for _, row in sorted(positions.items())]
        assert len(streams) == 12
        yield "granite", 32, 24, streams


def lru(waves, capacity, merge):
    """One global fully associative cache. Deduplicate only within a ready frontier."""
    cache = OrderedDict()
    reads = 0
    for wave in waves:
        for key in (dict.fromkeys(wave) if merge else wave):
            if key in cache:
                cache.move_to_end(key)
            else:
                reads += 1
                if capacity:
                    cache[key] = None
                    if len(cache) > capacity:
                        cache.popitem(last=False)
    return reads


def floor(waves, capacity):
    """Offline optimum for the fixed waves and equal-size keys, allowing bypass.

    At wave boundaries retain the C keys with earliest next use among resident
    and newly used keys. Current-wave hits can all be consumed before any miss.
    """
    unique = [set(w) for w in waves]
    future = defaultdict(deque)
    for t, keys in enumerate(unique):
        for key in keys:
            future[key].append(t)
    resident = set()
    reads = 0
    for t, keys in enumerate(unique):
        reads += len(keys - resident)
        for key in keys:
            assert future[key].popleft() == t
        candidates = [k for k in resident | keys if future[k]]
        resident = set(sorted(candidates, key=lambda k: future[k][0])[:capacity])
    return reads


def trials(name, experts, layers, streams):
    # Discard early decode steps as well as all prompt steps. No repeated request.
    window = min(32, min(map(len, streams.values())) - 4)
    if window < 1:
        raise ValueError("No common generated suffix")
    rows = []
    for stream in streams.values():
        for step in stream:
            assert len(step) == layers
            assert all(len(ids) == len(set(ids)) == 8 and min(ids) >= 0
                       and max(ids) < experts for ids in step)
        rows.append([[l*experts+e for e in ids]
                     for step in stream[4:4+window] for l, ids in enumerate(step)])
    for n in range(1, min(len(rows), 16)+1):
        for start in range(0, len(rows)-n+1, n):
            group = rows[start:start+n]
            # No agent sees a future route. The aligned case has the best chance
            # of co-service. In the skew control each stream starts on a later
            # layer, then drains fully. Same multiset, different order.
            for skew in (False, True):
                offsets = [(i*5) % layers if skew else 0 for i in range(n)]
                waves = [[key for seq, d in zip(group, offsets)
                          if 0 <= t-d < len(seq) for key in seq[t-d]]
                         for t in range(window*layers + max(offsets))]
                demand = sum(map(len, waves))
                union = sum(len(set(wave)) for wave in waves)
                assert demand == n*window*layers*8
                for cap in (0, 8, 64, layers*experts//4):
                    rr = lru(waves, cap, False)
                    merged = lru(waves, cap, True)
                    best = floor(waves, cap) if cap else union
                    assert best <= min(merged, rr) <= demand
                    yield dict(model=name, agents=n, first=start, skew=int(skew),
                               tokens=n*window, slots=cap, demand=demand, union=union,
                               interleaved=rr, fanout=merged, offline=best)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", type=Path, default=Path(".local/traces"))
    ap.add_argument("--out", type=Path, default=Path("results/trace"))
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    manifest = {}
    rows = []
    for name, e, l, streams in selections(args.cache):
        manifest[name] = {"order": list(streams), "decode_steps": [len(s) for s in streams.values()],
                          "layers": l, "experts": e}
        rows.extend(trials(name, e, l, streams))
    sources=json.dumps(dict(inputs=INPUTS, traces=manifest), indent=2)+"\n"
    f=io.StringIO()
    out=csv.DictWriter(f,list(rows[0]),lineterminator="\n")
    out.writeheader()
    out.writerows(rows)
    for name,data in [("sources.json",sources),("waves.csv",f.getvalue())]:
        path=args.out/name
        if path.exists():
            if path.read_text()!=data:raise ValueError(f"{path} differs, pass a fresh --out directory")
        else:
            with path.open("x") as dest:dest.write(data)
    print("Model / agents / slots / cold union reduction / incremental over LRU / offline ceiling vs LRU")
    for name in manifest:
        for n in (1, 2, 4, 8, 12, 16):
            for cap in (8, 64):
                data = [r for r in rows if r["agents"] == n and r["model"] == name
                        and r["slots"] == cap and not r["skew"]]
                if data:
                    def reduction(v, ref="interleaved"):
                        return 1-sum(r[v] for r in data)/sum(r[ref] for r in data)
                    print(f"{name:8} {n:2} {cap:2} {reduction('union','demand'):7.2%} "
                          f"{reduction('fanout'):7.2%} {reduction('offline'):7.2%}")


if __name__ == "__main__":
    main()
