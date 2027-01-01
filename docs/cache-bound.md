# How much more can scheduling save on this file?

Run `./convoy doctor --model "$MODEL"` after [building Convoy](../README.md#run-the-server). It measures the routes chosen for the probe, estimates the minimum number of expert slots needed to avoid all reloads, and bounds how many logical loads and read batches any change of scheduling could still remove. The [calculation](../bench/cache_bound.py) runs on the CPU using the already observed routes. It needs no second model pass.

For a tighter offline analysis of the replay waves, add [`--include-prefill --bounds`](load-limits.md). It also estimates the [least memory to avoid all reloads](residency.md) when requests can advance independently. A separate `./convoy map` command checks two requests exactly within its analysis budget.

Use `--fit` to check the result in practice. If the current cache can hold every selected key, the diagnostic checks that each was fetched once. Otherwise it chooses the smaller of the working set and the maximum slot count admitted by both the cache and payload limits. If the count increases and current headroom permits it, the diagnostic starts fresh engine and HTTP processes. The previous processes have already exited. It uses the same file, prompts, context, lane count, requested read width and greedy settings. Every engine rank and generated ID has to match the first audit. Every stream must match the first answer and counts.

A full fit requires exactly one load per selected key in both processes. A partial fit reports the actual changes, including any increases, and recomputes the load and batch bounds. Extra slots can change the feasible read width and execution order. A single check gives no latency guarantee. Nothing is installed or persisted as a serving preference.

```sh
./convoy doctor --model "$MODEL" --lanes 4 --slots 4 --fit --plan
./convoy doctor --model "$MODEL" --lanes 4 --slots 4 --fit
```

For a small partial fit, use `./convoy doctor --model examples/cues.gguf --slots 2 --lanes 2 --payload-mib 1 --fit`. Two padded contexts leave room for six slots. The second run uses four extra slots, or 196,608 bytes. With six slots already requested the diagnostic skips the second run. The [preflight calculation](preflight.md#small-reproducible-check) shows the byte budget.

A slot stores one complete expert at one layer. Two equal numeric IDs at different layers are different keys. A logical load brings all three matrices into a slot. A batch can bring several consecutive keys from one layer in three file stripes. OS-level caching, short reads, request latency and physical SSD activity are separate measurements.

## A concrete example

The [published adaptive audit](../results/graphs/live-feedback.json) used four slots, a maximum read width of four, 16 built-in tasks, 32-token prefill chunks and up to eight generated tokens. Every entry below includes prefill. These are instrumented engine runs. The same tasks recur at each lane count.

| Model | Lanes | Minimum loads proved | Observed loads | Most removable | Minimum batches proved | Observed batches |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Cues | 1 | 421 | 613 | 192 | 106 | 613 |
| Cues | 4 | 109 | 392 | 283 | 28 | 390 |
| Cues | 16 | 54 | 141 | 87 | 14 | 141 |
| Shakespeare | 1 | 721 | 1,089 | 368 | 181 | 1,077 |
| Shakespeare | 4 | 184 | 730 | 546 | 46 | 723 |
| Shakespeare | 16 | 56 | 251 | 195 | 14 | 248 |

At 16 lanes the last row leaves a wide gap. The proof rules out eliminating more than 195 of 251 logical loads by scheduling alone with those four slots. It gives no schedule attaining 56. At one lane the bound is stronger because fewer requests can share a load. Giving each request the option to run first makes the guarantee valid even if a scheduler changes admission order.

The Cues routes require **at least 17 slots** to avoid all reloads. All 24 selected keys fit in 24 slots. For Shakespeare the bracket is **18 to 23**. A necessary capacity can still be insufficient in a real execution. Keeping every distinct key is sufficient for any order. Other prompts can have a different working set.

## How much does replacement alone buy?

The diagnostic also aligns each cohort by graph row and solves the [fixed-wave problem](wave-optimum.md) exactly. It assigns a real slot to every miss. A tie on the next wave can reverse which key is worth keeping. This offline calculation includes prefill and keeps its cache across successive cohorts. Compare it with the unrestricted bound above. Reordering work across graph rows can change the optimum.

## What exactly is proved?

Start with an empty expert cache of S whole slots. At most N requests can be in service at once. Preserve the selected keys of every graph row and the order of rows in each request. Each key belongs to a single immutable model and layer. Ranks inside a row can run in any order. Keep the only reusable copies of expert weights in those S slots. Each logical read batch contains at most W consecutive keys from the same layer, without gaps or unselected padding. A slot stays occupied while the key is used. Cache replacement, grouping, queue order and arrival timing are otherwise free.

The proof is for this observed finite workload. It excludes hidden weight storage, persistent activations used to skip rows, weight compression changes, rerouting and a cache already populated by earlier traffic. It never consults future routes in the serving policy. The receipt contains aggregate counts. The public test fixtures additionally contain the known, non-private route rows used to check them.

### 1. Split one request into consecutive pieces

In a piece, charge once for each distinct key it uses. Its first piece can start at the global empty-cache boundary. At each later boundary, subtract S, since at most S of the next piece's keys can survive in cache. The sum is a lower bound even with arbitrary interleaving and perfect replacement.

For the best such partition, keep the best score ending at each previous row. Appending a key increases a candidate's score only if its final piece starts after the key's previous occurrence. This is a contiguous suffix of candidate starts. A range-maximum tree adds one to that suffix. Opening a new piece costs S. Backtracking produces just a list of row boundaries. Anyone can check a proposed list by counting distinct keys and subtracting the boundary costs.

### 2. Account for the slot in use inside a row

With one slot and a request for A, then B, then A again, a cut between rows could give A credit for surviving in cache. During the B computation, B occupies that slot. The second use of A needs a new load. Counting just the distinct keys gives two loads. The stronger proof gives three.

Look at each gap between **consecutive** uses of a key in one request. Choose points between rows or during the use of an expert in a row. A point inside a row counts only gaps whose two endpoints lie strictly outside that row. None of those keys occur there. For each gap containing at least one chosen point, charge one extra load. If no new load was needed, the key had to stay resident through its first chosen point. At a point between rows at most S such keys can survive. At a point inside a nonempty row at most S − 1 can survive, because one slot is in use by a different key. Subtract those credits, even if several requests were working on the same expert.

Number the rows starting at zero. Even point 2i lies in row i and odd point 2i + 1 follows it. For two uses in rows i and j a point counts exactly when it falls strictly between 2i and 2j. Sweep points in order and keep a score for every possible previous cut. An open gap contributes one exactly when the previous cut predates its start. This is a prefix of the candidates, so the same range-maximum tree can find the best predecessor at each point. Deduct the point's cost and backtrack. A separate checker counts covered gaps directly and charges each at most once.

The two searches can choose different requests and different keys. Use the stronger complete bound, never their sum. A checked set of cuts gives a valid inequality even if the search missed a better one.

### 3. Combine requests without double counting

For each key, count the number of pieces needing it in each request. For the second calculation, instead use one initial load plus the number of covered gaps. Charge that key to **one** request attaining the largest count. Keep the cold first appearance for every other key too. Subtract the boundary and in-row credits of the requests used in this calculation. No load of one key can be charged to two requests. The same preserved slot cannot save two distinct keys at one boundary.

Taking every proposed partition can waste boundary charges. For each key, ask which requests need it in at least two pieces, at least three, and so on. An extra charge counts once if any chosen request reaches that level. Summing these membership masks over subsets evaluates all choices of which proposed partitions to keep. The search uses at most 65,536 subsets for 16 requests. The checker only needs the selected subset and its boundaries. It does not rely on the search having found an optimal multi-request partition.

### 4. Account for the lane limit

For any subset of requests, consider the interval from each admission through its last dispatch. Extend the first N starts in that subset back to the global empty-cache boundary. At most N intervals still overlap. Before those first N have all started there are at most N extended intervals. Afterwards the original lane bound applies.

Each later request may inherit at most S keys at admission in addition to its internal boundary credits. Add the individual bounds, subtract those extra credits and divide by the maximum number of overlapping requests, rounding up. One actual load can pay for at most that many simultaneous claims. The strongest subset of a given size uses the largest individual bounds. Check each size and take the maximum with the distinct-key and partition bounds.

### 5. Bound contiguous batches

Every batch carries at most W keys. Also, some keys cannot possibly share a batch. Split the union at missing keys and layer boundaries. In each contiguous run choose keys spaced at least W positions apart. Maximize their total charge by comparing skipping each key with taking it plus the best compatible earlier choices. At most one chosen key can occur in any legal batch. Subtract the same boundary credits for repeated charges. Use the strongest of this bound, the cold distinct-key spacing bound and the load bound divided by W, rounded up.

### 6. Check whether zero reloads are possible

In a request that never reloads, keys already used and still needed later must remain resident. At each row, count the incoming and outgoing live sets. Keys that span the row occupy slots throughout it. If any other key is used in the row, it needs a slot too. This peak is attainable for a single chain with perfect replacement and free within-row order. Serve keys at their last use first, reuse the freed slots for one-off keys, then load keys whose lifetime begins here. For concurrent requests the largest individual peak remains a lower bound. If the other bounds force a reload at S, at least S + 1 slots are necessary. The number of distinct keys gives a sufficient upper bound.

## Independent checks

```sh
python3 -B -E -S tests/cache_bound.py
```

The [tests](../tests/cache_bound.py) compare the partition, reuse-gap and subset searches against full enumeration, check 2,187 spacing problems, and solve 1,254 small scheduling problems with arbitrary admissions, legal extents, hits, broadcasts and cache contents. The separate gap check enumerates 25,618 candidate sets of points across 100 problems. It improved the final load bound in six cases and never weakened it. The tests also check the one-request capacity threshold and the bounds on all 64 engine and HTTP sessions in the public audit. Tests can catch implementation errors. The argument above supplies the general bound.
