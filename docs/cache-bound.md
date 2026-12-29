# How much more can scheduling save on this file?

Run `./convoy doctor --model "$MODEL"` after [building Convoy](../README.md#run-the-server). It measures the routes chosen for the probe, estimates the minimum number of expert slots needed to avoid all reloads, and bounds how many logical loads and read batches any change of scheduling could still remove. The [calculation](../bench/cache_bound.py) runs on the CPU using the already observed routes. It needs no second model pass.

Use `--fit` to check the sufficient slot count in practice. If the current slots hold every selected key, the diagnostic checks that each was fetched once. Otherwise it checks the proposed count against the existing byte limits and current headroom. When feasible it runs the engine and HTTP probe again on the original file, with the same prompts, context length, lane count and greedy settings. The previous processes have already exited. Only the number of slots changes. Every rank and generated ID has to match the first audit. Both new processes must load each selected expert exactly once. Nothing is installed or persisted as a serving preference.

```sh
./convoy doctor --model "$MODEL" --lanes 4 --slots 4 --fit --plan
./convoy doctor --model "$MODEL" --lanes 4 --slots 4 --fit
```

A slot stores one complete expert at one layer. Two equal numeric IDs at different layers are different keys. A logical load brings all three matrices into a slot. A batch can bring several consecutive keys from one layer in three file stripes. OS-level caching, short reads, request latency and physical SSD activity are separate measurements.

## A concrete example

The [published adaptive audit](../results/graphs/live-feedback.json) used four slots, a maximum read width of four, 16 built-in tasks, 32-token prefill chunks and up to eight generated tokens. Every entry below includes prefill. These are instrumented engine runs. The same tasks recur at each lane count.

| Model | Lanes | Minimum loads proved | Observed loads | Most removable | Minimum batches proved | Observed batches |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Cues | 1 | 414 | 613 | 199 | 104 | 613 |
| Cues | 4 | 107 | 392 | 285 | 27 | 390 |
| Cues | 16 | 54 | 141 | 87 | 14 | 141 |
| Shakespeare | 1 | 706 | 1,089 | 383 | 177 | 1,077 |
| Shakespeare | 4 | 180 | 730 | 550 | 45 | 723 |
| Shakespeare | 16 | 55 | 251 | 196 | 14 | 248 |

At 16 lanes the last row leaves a wide gap. The proof rules out eliminating more than 196 of 251 logical loads by scheduling alone with those four slots. It gives no schedule attaining 55. At one lane the bound is stronger because fewer requests can share a load. Giving each request the option to run first makes the guarantee valid even if a scheduler changes admission order.

The Cues routes require **at least 17 slots** to avoid all reloads. All 24 selected keys fit in 24 slots. For Shakespeare the bracket is **18 to 23**. A necessary capacity can still be insufficient in a real execution. Keeping every distinct key is sufficient for any order. Other prompts can have a different working set.

## What exactly is proved?

Start with an empty expert cache of S whole slots. At most N requests can be in service at once. Preserve the selected keys of every graph row and the order of rows in each request. Each key belongs to a single immutable model and layer. Ranks inside a row can run in any order. Keep the only reusable copies of expert weights in those S slots. Each logical read batch contains at most W consecutive keys from the same layer, without gaps or unselected padding. A slot stays occupied while the key is used. Cache replacement, grouping, queue order and arrival timing are otherwise free.

The proof is for this observed finite workload. It excludes hidden weight storage, persistent activations used to skip rows, weight compression changes, rerouting and a cache already populated by earlier traffic. It never consults future routes in the serving policy. The receipt contains aggregate counts. The public test fixtures additionally contain the known, non-private route rows used to check them.

### 1. Split one request into consecutive pieces

In a piece, charge once for each distinct key it uses. Its first piece can start at the global empty-cache boundary. At each later boundary, subtract S, since at most S of the next piece's keys can survive in cache. The sum is a lower bound even with arbitrary interleaving and perfect replacement.

For the best such partition, keep the best score ending at each previous row. Appending a key increases a candidate's score only if its final piece starts after the key's previous occurrence. This is a contiguous suffix of candidate starts. A range-maximum tree adds one to that suffix. Opening a new piece costs S. Backtracking produces just a list of row boundaries. Anyone can check a proposed list by counting distinct keys and subtracting the boundary costs.

### 2. Combine requests without double counting

For each key, count the number of pieces needing it in each request. Charge that key to **one** request attaining the largest count. Keep the cold first appearance for every other key too. Subtract S for each boundary of the requests used in this calculation. No load of one key can be charged to two requests. The same preserved slot cannot save two distinct keys at one boundary.

Taking every proposed partition can waste boundary charges. For each key, ask which requests need it in at least two pieces, at least three, and so on. An extra charge counts once if any chosen request reaches that level. Summing these membership masks over subsets evaluates all choices of which proposed partitions to keep. The search uses at most 65,536 subsets for 16 requests. The checker only needs the selected subset and its boundaries. It does not rely on the search having found an optimal multi-request partition.

### 3. Account for the lane limit

For any subset of requests, consider the interval from each admission through its last dispatch. Extend the first N starts in that subset back to the global empty-cache boundary. At most N intervals still overlap. Before those first N have all started there are at most N extended intervals. Afterwards the original lane bound applies.

Each later request may inherit at most S keys at admission in addition to its internal boundary credits. Add the individual bounds, subtract those extra credits and divide by the maximum number of overlapping requests, rounding up. One actual load can pay for at most that many simultaneous claims. The strongest subset of a given size uses the largest individual bounds. Check each size and take the maximum with the distinct-key and partition bounds.

### 4. Bound contiguous batches

Every batch carries at most W keys. Also, some keys cannot possibly share a batch. Split the union at missing keys and layer boundaries. In each contiguous run choose keys spaced at least W positions apart. Maximize their total charge by comparing skipping each key with taking it plus the best compatible earlier choices. At most one chosen key can occur in any legal batch. Subtract the same boundary credits for repeated charges. Use the strongest of this bound, the cold distinct-key spacing bound and the load bound divided by W, rounded up.

### 5. Check whether zero reloads are possible

In a request that never reloads, keys already used and still needed later must remain resident. At each row, count the incoming and outgoing live sets. Keys that span the row occupy slots throughout it. If any other key is used in the row, it needs a slot too. This peak is attainable for a single chain with perfect replacement and free within-row order. Serve keys at their last use first, reuse the freed slots for one-off keys, then load keys whose lifetime begins here. For concurrent requests the largest individual peak remains a lower bound. If the other bounds force a reload at S, at least S + 1 slots are necessary. The number of distinct keys gives a sufficient upper bound.

## Independent checks

```sh
python3 -B -E -S tests/cache_bound.py
```

The [tests](../tests/cache_bound.py) compare the fast partition and subset search against full enumeration, check 2,187 spacing problems, and solve 1,254 small scheduling problems with arbitrary admissions, legal extents, hits, broadcasts and cache contents. They also check the one-request capacity threshold and the bounds on all 64 engine and HTTP sessions in the public audit. Tests can catch implementation errors. The argument above supplies the general bound.
