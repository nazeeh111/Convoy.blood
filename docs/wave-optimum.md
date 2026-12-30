# How few expert loads can a fixed order of graph rows achieve?

Run `./convoy doctor --model "$MODEL"` to get two different answers from the selected routes. The [unrestricted bound](cache-bound.md) applies even if requests get ahead of one another. This page gives an **exact minimum under a row barrier**. It also gives a concrete assignment of each access to a slot that attains the minimum. The calculation happens after the model has supplied the routes. The serving controller never sees the future.

In the first 32-token OLMoE continuation, one lane with eight slots needed **at least 3,865 loads** for 4,096 selected keys counted with repetitions. An explicit schedule took exactly that many. Even knowing every future use could therefore save at most 231 of those 4,096 loads. For the first 12-token Granite continuation the corresponding numbers were **2,220 of 2,304**, leaving at most 84. The [full grid](../results/trace/MANDATORY.md) includes simultaneous and staggered arrivals.

## What the order fixes

A wave is a nonempty set of immutable expert keys, each identifying a layer and expert. Complete every key in a wave before starting the next wave. One access serves all consumers of the same key in that wave, regardless of rank. The order **within** a wave is free. A cache starts empty, has S equal slots and can evict keys for free. A miss costs one load. It must occupy a slot, even if the expert will never be reused. There is no hidden buffer or prefetch. The objective counts logical loads. It assigns no price to bandwidth, waiting, number of file ranges or accelerator work.

The diagnostic takes the next N requests in input order, with N equal to the lane count. It unions their first graph rows, then their second rows and so on. A shorter request stops contributing after its last row. Once a cohort ends, the next cohort starts with the cache contents left by the previous one. A row can be a prompt chunk or a decoder layer. Keys retain their own layer identity even if other requests in that wave are at different layers. The recorded CPU grid separately fixes the wave offsets used in the [earlier replay](research.md).

### Why a temporary slot matters

With one slot and waves `{A}, {B}, {A}`, an implementation with a separate scratch buffer could keep A and use B once outside the cache. Convoy has to put B somewhere. It must load A again. The totals are two with bypass, three with compulsory admission.

The earlier [CPU calculation](../bench/replay.py) allows bypass. Batched replacement with optional admission has a classical next-use solution. See Theorem 2 of [Albers, *New Results on Web Caching with Request Reordering*](https://www14.informatik.tu-muenchen.de/personen/albers/papers/spaa04.pdf). Below we derive the rule for the slot requirement used here.

### Why looking only one use ahead fails

Take one slot and three waves.

| Wave | Demand | Order that saves a load | Slot at the end | New loads |
| ---: | --- | --- | --- | ---: |
| 1 | A, B | A then B | B | 2 |
| 2 | A, B | B then A | A | 1 |
| 3 | A | A | A | 0 |

A and B tie on their next wave. Keeping A at the end of wave 1 forces B to displace it during wave 2 and A must be loaded again. The right choice is B precisely because A will be **more** valuable *after* the next wave. Extend the tied prefix to any number of identical `{A, B}` waves. The right first survivor alternates with the length of the prefix. Breaking ties with a fixed number of future appearances can miss the last deciding wave.

## The rule

1. **Rank future needs backwards.** Earlier next wave is better. Among keys next used in the same wave, prefer the one that will be less valuable just after that wave. Reverse the later preference again at every tie. Two keys with no remaining use are interchangeable.
2. **Execute forwards.** In each wave, serve all resident keys first. Then load misses from least to most valuable according to the order after this wave. On a full cache, evict its least valuable occupant before each load. Every requested expert occupies a slot.
3. **Replay the assignment.** Check each row against the complete demand set and each slot against capacity. Derive misses from the slot contents alone. Separately check the [reuse-gap inequality](cache-bound.md#2-account-for-the-slot-in-use-inside-a-row) and the exact slot threshold for zero reloads.

The [implementation](../bench/cache_bound.py) handles long ties with integer ranks. Give each wave a disjoint block of consecutive integers in chronological order. Visiting waves backwards, give the smallest integer in the current block to the key whose later rank is largest. Use a sentinel beyond all blocks for a missing later rank. Sorting once per wave creates priorities for all slot budgets. With D distinct accesses summed over waves, largest wave size W and S slots, ranking takes O(D log(W + 1)) time. The forward pass uses a heap and takes O(D log(S + 1)) time. Rebuilding the heap when stale entries exceed the slot count keeps its size linear in S. The stored access and slot traces take O(D) space.

## Proof of optimality

**Claim.** For every finite sequence of these waves and every positive integer S, the rule minimizes the number of logical loads, starting with any fixed initial cache.

### One missing key costs at most one extra load

Consider a plan that starts with one additional key. Starting without it, leave its slot free. If that plan evicts the key before use, reuse its slot as planned. If it uses the key first, load the key into the free slot at that use. The rest of the plan can then be identical. Extra initial contents can always be discarded. This proves both monotonicity and the one-load bound.

### Which contents can leave a wave?

Let C be the entering cache, D the demanded set and M the keys in D absent from C. At least one load is necessary for each key in M. If M is empty, keep C. Otherwise an outgoing set Y can be attained with just those loads whenever

* Y is contained in the union of C and D,
* Y contains at most S keys, and
* fewer than S keys of Y belong to C.

First serve all hits. Keep the old keys in Y. Use one free slot for each transient miss in succession. Finally load the missing members of Y into the available slots. This realizes Y without bypass.

The only excluded outgoing set within capacity is the entire full entering cache C. To keep all of C despite a miss, some old key has to be evicted and loaded again. Dropping it from the outgoing cache saves at least one load now and can cost at most one later by the preceding argument. Therefore some optimal plan always uses the stated transitions and pays exactly the number of misses in each wave.

### Exchange one key in a common background

Consider two entering caches that contain the same other keys G. One contains X as its additional key, the other Y. We prove by induction on the remaining waves that preferring X by the backwards ranking never gives a larger optimal remaining cost. If neither key has a future use, either is disposable.

**Different next waves.** Suppose X is needed sooner. Follow a plan for the Y cache, using X in its place. Until the first use of X, that substitution cannot interfere with a demand. If Y is evicted first, the caches can agree immediately. Otherwise the Y plan must load X. The X plan saves this load and can discard the same victim. It now has all the Y plan's keys except possibly Y, whose later absence can cost at most one load. This proves the exchange.

**Tied next wave.** Follow the same substitution until the common next wave. If Y was evicted earlier the costs already agree. Otherwise the two caches at the wave still differ by just X and Y. Both keys are demanded, so the miss counts are equal. Take any optimal outgoing set for the Y plan in the form proved above. The X plan can produce that same set at the same cost, with exactly one possible exception. The proposed outgoing set might equal the full entering cache G plus X. In that case the X plan can leave G plus Y instead, loading Y as its last miss. By construction the backwards order favors Y, or ties it with X, **after** this wave. Induction applies to that shorter suffix and gives no higher remaining cost. The exceptional case is the reason for reversing the tie.

### Select the outgoing set

If there is a miss, the forward algorithm finishes with the best miss and up to S − 1 of the best remaining candidates from C and D combined. Before the last miss, every full-cache eviction removes the worst current occupant. After each insertion the best S − 1 candidates seen so far are still present, because the previous best S − 1 were retained and the new candidate is now present. The last miss is the best of the misses.

Any other feasible outgoing set can first be extended to the same size for free. It contains at least one miss. Exchange that member for the best miss if necessary, then exchange any other inferior members for the best remaining candidates. Each exchange is valid for the suffix by the preceding argument. The best miss stays present, so the outgoing set remains feasible. Consequently the constructed choice has minimum remaining cost. Applying it at every wave proves the claim.

## Verification and limits

The [independent enumerator](../tests/wave_optimum.py) tries every next key and every legal victim on a full cache. It also checks the exchange claim for possible initial caches. The deeper run covers every sequence of one through six nonempty sets over three keys and one through four sets over four keys, at every capacity through the size of the alphabet. It checks **628,728** cold optima and **4,250,592** adjacent preference comparisons. The suite additionally exercises tied prefixes through 4,096 shared waves. The proof supplies the general claim. Exhaustive checks test the implementation on finite inputs.

```sh
python3 -B -E -S tests/wave_optimum.py --deep
python3 -B -E -S bench/wave_oracle.py --check results/trace
# With NumPy and the pinned local CPU traces
python3 -B bench/wave_oracle.py --routes .local/traces --out build/new-slot-study
```

The offline check compares the stored counts against the earlier LRU and bypass controls, checks capacity monotonicity and regenerates the report. Reproducing the slot schedules needs the two [pinned trace inputs](../results/trace/sources.json). Only aggregate counts are published. A scheduler that moves requests between waves may improve on the fixed-wave optimum. A different cache model, shared intermediate activations or an extra scratch slot changes the problem.
