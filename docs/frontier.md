# How far ahead would a request have to go?

```sh
./convoy frontier
./convoy frontier --example granite --lead 0 3 12 19 20
./convoy frontier --example capacity --slots 8 --target 413
```

These run offline with Python 3.11 or later. No compiler, model weights or trace downloads are needed. The first command takes 16 real OLMoE decoder traces. It asks whether reordering could eliminate 5% of the logical loads **after** optimal replacement on aligned rows.

With eight slots the first cohort needs **24,303 loads** under alignment. The target is at most **23,087**. Reordering would require at least **14 rows of lead**. A lead of at most three allows at most **59** more loads to be removed. Even one excursion to a distant layer would only help if enough earlier positions were still unfinished. At least **33 of 512 row prefixes** would have to exceed three.

| Independent cohort | Aligned loads | Floor at lead 3 | Most removable | Lead required for 5% | Prefixes over 3 required | Slots required at lead 3 | Slots sufficient at lead 0 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| OLMoE first 16 | 24,303 | 24,244 | 59 | 14 | 33 | 38 | 48 |
| OLMoE next 16 | 24,773 | 24,714 | 59 | 14 | 33 | 38 | 49 |
| Granite 12 | 7,722 | 7,711 | 11 | 20 | 22 | 37 | 44 |

The two 16-lane cohorts previously left [26,623 loads unresolved](../results/trace/finite/LIMITS.md) with unrestricted reordering. **When lead is capped at three**, 118 of 49,076 aligned loads remain open across those same cohorts. This is a different question with a tighter progress constraint. It rules out a 5% gain in that regime even with future knowledge. The last two columns instead ask about adding memory to reach the original target. The slot floor assumes the cap. The final column gives a conservative sufficient capacity derived from aggregate reuse counts. [Checking the full traces](../tests/frontier_sources.py) finds that 47, 48 and 43 slots, respectively, suffice under alignment and one fewer fails.

For the generated capacity example, 413 is already impossible at eight slots without any lead restriction. The [pair argument](load-limits.md) proves at least 425. Under alignment 19 slots suffice for 413. The implementation checks that unrestricted pair bound on small pairs and uses the recorded bounds for the three bundled decoder cohorts. On longer external inputs it can have a weaker floor.

### What the table means

* A **row** is one routed callback in one request. A decoder layer usually consumes a single position. A prompt row can contain up to 64 positions with repeated destinations. A **key** identifies immutable weights at a specific layer and expert. One logical load fills one slot, even if it takes several reads.
* Number each lane's rows from zero. Prefix k is finished when every lane has completed all its rank work through row k, including any shorter lane's entire assignment. At that instant take the highest row index already served anywhere, including partially served rows. Subtract k to get the **lead at this prefix**. A positive value means later work ran before that prefix finished. Count distinct prefix indices. Several can finish together.
* Each row of the output table answers separate questions. Keep the cache size and cap on lead to read the load floor. Keep the cap and target to read the slot floor. Keep the cache size and target to read how many prefixes must exceed the cap. A zero count leaves the question open. A dash means impossible under the corresponding conditions.
* The maximum lead here counts out-of-order **rank service**, including partial rows. The [two-request map](residency.md) counts **completed rows** before the first retirement. The [online deadline](service-model.md) bounds turns between service opportunities. None of these numbers is a wall-clock latency.

## See what happened in your own engine

```sh
./convoy doctor --model "$MODEL" --lanes 4 --slots 8 --ready-groups --frontier --plan
./convoy doctor --model "$MODEL" --lanes 4 --slots 8 --ready-groups --frontier
```

Add [local prompts](adaptive.md) with `--prompts examples/workload.json`. The diagnostic instruments the engine run already used for greedy parity. It checks ordinary HTTP streams separately. The dispatch analysis needs no second inference pass. It publishes nothing. Keep raw audits private. They include generated token IDs and expert routes. The aggregate diagnostic omits those arrays.

For each successful multiply, Blood writes one number into every original destination's audit row. This happens after submission, including hits rescued just before eviction and consumers joining during a miss. The number is 257 times the one-based dispatch number times the actual slot count, plus 257 times the zero-based slot, plus a tag. A zero tag is a hit. A fresh tag is `1 + 16 × (width − 1) + offset`, using the zero-based offset within the contiguous span. The tag lets the reader check rotated spans whose anchor is in the middle. No marks are allocated in ordinary serving.

The [checker](../bench/dispatch_order.py) reconstructs the cache from empty. Every destination must agree on its key, dispatch number, slot and tag. A group's keys must be adjacent, absent before the read and use distinct slots. Every participating lane must have finished its previous row before the group's first dispatch. The next request on the same lane inherits that ordering constraint. Within a simultaneous multiply we sort the consumers by increasing row index. This convention avoids counting an artificial inversion between tied consumers. The doctor checks dispatches, loads, hits, batches, fresh shared decoder reads and rank totals against engine counters. The order log alone can check internal consistency, but cannot authenticate its producer or detect a missing trailing request that left no gap.

Successive requests on one physical lane form **one continuous chain**. The aligned comparison advances one row of each chain at a time with the same number of slots, assignments and per-lane request order. This permits a different cross-lane admission order and ignores arrival times. A one-lane run has zero lead even when it serves many requests.

### Separate three sources of extra loads

1. Keep the exact sequence of groups. Require all members of a group to fit at once, allowing members already in cache to hit. Optimize replacement. The difference from recorded loads is the **replacement gap**.
2. Keep the actual order of individual keys. Drop the simultaneous residency requirement and allow one slot to be reused within a group. The difference from step 1 is the **grouping gap**.
3. Compare step 2 with the [aligned optimum](wave-optimum.md) on the same lane chains. The **order difference** can be negative. The three signed differences add up to recorded loads minus aligned loads.

The first two optima follow the farthest-next-use rule. In the grouped case protect all requested keys, then make room for missing keys by evicting nonmembers whose next demand is farthest away. An exchange proof follows the scalar case. If another optimum discards an earlier-needed key instead, swap the two until either one is discarded or the earlier demand arrives. At that demand the other plan must bring in the earlier key and the swapped plan can restore the other key at no greater cost, even if both are demanded together. Ties inside a future group are harmless. [The test](../tests/dispatch.py) compares both implementations against all eviction choices on small orders.

These are offline alternatives. They relax worker pinning, time, cache policy and the shape of the resulting transfers. Breaking up a group can save loads while requiring more individual I/O operations. Changing replacement can change the next dispatch in a real server. Never treat a gap as a promised speedup, physical SSD savings or proof that an online alternative exists.

### Other inputs

```sh
./convoy frontier --selections selections.jsonl --chunk 32 --slots 4 --save-percent 10
./convoy frontier --audit-log engine.jsonl --experts 64 --slots 8
./convoy engine --model "$MODEL" --audit-order --ready-groups --lanes 4 < requests.jsonl |
  ./convoy frontier --order - --experts 64
```

Use the actual number of experts per layer in place of 64. [Anonymous selections](selections.md) and plain [engine audits](decision.md) treat each request as a separate lane and use all rows, including prompts. Among these three inputs, only `--order` uses the observed lane assignment, slot count and dispatches. Use one complete run starting cold. With raw pipelines check both exit statuses. Prefer `doctor --frontier` for automatic parity and counter checks.

The diagnostic accepts 1–16 requests, up to 8 MiB of input, 8,192 rows per lane chain and at most 262,144 distinct demands summed over rows. The engine flag also caps the entire run at 262,144 rank destinations including repeats. A raw engine stream can exceed the parser's byte or request limit. For the integrated check, the doctor budgets the worst case before starting. Use a smaller context or fewer prompts when needed. Use `--json` for aggregate counts.

## How the certificate works

The cache starts empty. All experts occupy one slot each. Ranks may be processed in any order within their row. One request cannot start a later row before its current row finishes. Physical reads, partial experts, prediction and timing have no role in the bound. Every required use needs the key in a slot.

Take the union of demanded keys at each row index across the lanes. For each key consider the gaps between consecutive indices where it occurs. For a gap from i to j and a lead limit L, mark any prefix k satisfying

```text
i ≤ k    and    k + L < j
```

When that prefix finishes within the limit, all uses on the earlier side of the gap are done and none on the later side has run. Avoiding another load across this separation requires a slot. Assign each covered gap to just one mark. Two different marked gaps of the same key have at least one required use between their separations. A missing key at both therefore forces two distinct reloads. For a given mark the gaps concern distinct keys.

There are two kinds of mark. Charge S slots at the end of a prefix. Alternatively, exclude gaps starting at k and charge S−1 slots **during** the last use of row k. This last improvement is valid when every lane reaches k. That use needs its own slot and its key cannot be in the charged gaps. After a short lane retires the last use completing a prefix might be from an earlier row, so the verifier keeps the full S charge there.

Start with one load per distinct key. Add the number of covered gaps and subtract the corresponding slot charges. The [search](../bench/lead.py) uses range additions to maximize this bound. A different pass packs candidate gaps in order and drops the latest-ending gap when capacity overflows. The two counts must agree. A checker only has to assign each covered gap to one chosen mark and subtract its charge. The packing is a relaxation, so matching these two counts does not establish an attainable execution.

For the memory upper bound, set the lead to zero. At the first capacity that passes the packing test, each retained gap occupies a slot between its consecutive uses. Adding one spare slot is enough to realize this plan on aligned rows. Process all resident hits first. Keep keys retained into the next row. Use the spare slot repeatedly for misses that do not survive. Finally load the new survivors. Their number plus old survivors fits by the packing constraint. The lower and upper slot bounds are therefore at most one apart for alignment. With the original rows we replay both candidates using exact replacement.

For the prefix count, discard all contributions from prefixes where the cap was exceeded. Even the most favorable choice must discard enough of the largest contributions to meet the target. Partition marks into disjoint sets by their remainder modulo a period and repeat that test separately in each set. **Add counts of affected prefixes across disjoint sets, never their load bounds.** Try multiple periods and keep the strongest proof. This can turn one required excursion into many.

## Reproduction and scope

The [pinned traces](research.md) supply the same disjoint suffix cohorts as the [earlier study](load-limits.md). Drop prompts and the first four generated inputs. Use the next 32 inputs for OLMoE or 12 for Granite. The [bundled histograms](../results/trace/frontier) retain only the row indices of consecutive uses and their multiplicity. They contain no input text, weights, token IDs or expert IDs. The eight-slot aligned counts come from the earlier study. Checking the source archives also validates every histogram and the original cohort fingerprint.

```sh
python3 -B -E -S tests/lead.py
python3 -B -E -S tests/dispatch.py
python3 -B -E -S tests/frontier_sources.py
python3 -B -E -S tests/order_study.py
# With a local build and Cues
python3 -B -E -S tests/dispatch.py --live build/convoy
# With the two existing local trace archives
python3 -B -E -S tests/frontier_sources.py --trace-dir .local/traces
./convoy frontier --archive olmoe --lanes 16 --start 16 --scope suffix
./convoy frontier --archive granite --scope starts --slots 4
```

[Exhaustive tests](../tests/lead.py) checked 4,816 load bounds on 1,677 small cache problems. Of these, 3,603 were tight and 1,213 left a gap. The tests also checked 12,448 budget cases against attainable prefix leads. For the running engine see [the Cues dispatch audit](../results/trace/frontier/README.md).
