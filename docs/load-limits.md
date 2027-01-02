# Which expert loads could any schedule avoid?

```sh
./convoy replay --example capacity --include-prefill --bounds
```

This offline diagnostic takes the routes you already have, counts the logical expert loads each schedule uses and bounds the remaining opportunity. The two requests in the [capacity sample](capacity.md) have 318 distinct layer and expert combinations. With four slots, the example feedback scheduler needs 571 loads. A concrete schedule needs 443. Even a scheduler with perfect knowledge needs at least 437.

**At least 128 loads can be removed in the offline problem. At most 134 can be removed.** The six-load gap is unresolved. Faster delivery of response tokens is a separate question. The cheaper schedule can change replacement, postpone a request or use knowledge that the live scheduler does not have.

| Scope | Slots | Earlier lower bound | New lower bound | Achieved with row alignment |
| --- | ---: | ---: | ---: | ---: |
| Capacity pair, all selected ranks | 4 | 427 | 437 | 443 |
| Same pair | 8 | 411 | 425 | 435 |

The original [eight-slot measurement](../results/capacity/first-metrics.json) made 451 logical loads. Under this model 16–26 of those could be eliminated. The calculation does not convert those counts to physical reads. One load can cover three matrix reads and multiple expert keys can share a transfer. The operating system and device can satisfy reads from their own caches.

If the application limits progress differences, use [`./convoy frontier`](frontier.md) for a second bound that can be much tighter. Its certificate also counts how often a proposed saving would require exceeding the limit.

## What the external routes show

Across the [112 recorded cohorts](../results/trace/finite/LIMITS.md), the new calculation strengthened the earlier lower bound 93 times. For the 18 independent OLMoE pairs with their full prompts and first four decoder inputs, even perfect reordering could save at most **235 of 28,449** loads beyond the optimum with aligned rows. That is less than 1%. Across full OLMoE pairs the unresolved gap is 7.09%.

The same method can be loose at high concurrency. On the two 16-request OLMoE suffix cohorts it excluded schedules with fewer than 22,453 loads against an aligned optimum of 49,076. A gap of 54.25% is an upper limit on possible savings. It does not show how to attain those savings. On the 16-lane starts the earlier floor was stronger, so Convoy kept it.

## On another workload

```sh
./convoy replay --selections choices.jsonl --include-prefill --bounds --plan
./convoy replay --selections choices.jsonl --include-prefill --bounds
./convoy replay --audit-log audit.jsonl --experts 64 --bounds native
./convoy doctor --model "$MODEL" --prompts examples/workload.json --include-prefill --bounds
```

Use [anonymous expert selections](selections.md), an existing [engine audit](decision.md) or a [live probe](adaptive.md). Set the same lane count, slot budget and prompt scope you intend to compare. The live check's engine counters include the prompt and the entire admitted sequence of tasks. Its additional **replay** uses a cold start for each wave. Empty decoder rows do not silently renumber later requests.

The [earlier calculation](cache-bound.md) finds reuse gaps inside one request and combines them across requests, charging each key only once at any repetition level. The new calculation also checks ordered **pairs** of requests. Convoy takes the largest valid lower bound. It takes the smallest observed load count or an attainable offline count for the other end of the interval. This includes the [optimal cache for aligned rows](wave-optimum.md) and, where possible, a [schedule that avoids reloads](residency.md). For a single request the row order is fixed and the aligned cache optimum is exact.

## A lower bound that preserves order

Each graph row requires a set of distinct expert keys. A key is a pair of layer and expert index. Repeated token destinations in a row can share one load. For a lower bound we need only one required use of each key per row. If a schedule splits a key's work across several times, retain the last use in that row. A request cannot start its next row until every required key in its current row has been served.

Consider two requests with a shared, initially empty cache of S equal slots. Follow any legal execution, even one with arbitrary advances and replacement. Linearize simultaneous rank uses while their weights are resident. After either request completes a fixed number h of rows, cut the execution. Repeat from this cut. When both requests have at most h rows left, take the rest in one piece. Every cut after the first has a known property. The request which reached h has not touched its next row. The other request may have served some keys of its current row.

At each pair of row counts and each possible triggering request, compute two suffix bounds.

* **Plain** bounds future loads. If the partly served row finishes in this piece, at least one of its keys must still be served. Do not charge the whole row.
* **Priced** bounds future loads **plus** the number of distinct keys already served in the partial row. When that row finishes in this piece, the added credit allows charging all its keys, including those already served.

In the initial state both rows are untouched and the cache is empty. At later cuts deduct S for keys that could already be resident. Just after a row closes one slot holds its final key. If none of the row's keys can contribute to the new piece, deduct only S − 1.

### Combining a piece with the next one

Call the union of the required full rows **F**. There may also be a requirement to serve at least one key from a partial row. Count **d**, the size of F plus one if that requirement does not intersect F. Let **z** be the number of keys served from the next unfinished row by the time the piece ends. At most **c** of these can overlap with the d required keys. Compute c from the intersection with F, allowing an additional match when the single outstanding requirement can supply it. Cap c at the size of the unfinished row minus one.

The charged work in the piece is at least d plus the larger of zero and z − c, less the resident credit. If the next bounds are L and P, the suffix costs at least the larger of L and P − z. Adding gives a lower bound independent of z.

```text
max(L, d − resident credit + max(L, P − c))
```

If the same partly served row spans the entire piece, z can include earlier uses. In the plain case use only L for the suffix. In the priced case those earlier uses are covered by the entry credit. A terminal piece uses zero continuation cost. Minimize over the possible cut endpoints. A cut can have either triggering request and up to h positions of the other. Backwards induction therefore covers every actual schedule. The bound need not be attainable.

The [Python evaluator](../bench/pair_cache.py) uses unions of bit sets. Its horizon is at most the routed layer count, 64, and the smallest distance between repeated keys on either lane. The [C++ evaluator](../bench/pair_cache.cpp) uses this separation to replace intersections of windows by sums in a row intersection matrix. It keeps just h + 2 stripes of suffix sums and h + 1 stripes of bounds. It runs only in the diagnostic.

## Combining many pairs

Project an actual schedule onto each pair. Count a loaded copy in that projection only if it served a required use of either member. Discarding copies that served neither member can only free slots. A copy retained across several uses still counts once. Summing the pair bounds therefore gives a minimum total number of such charges.

Suppose a copy serves r of n requests. Exactly r × (n − 1) − r × (r − 1) / 2 pairs touch those consumers. The subtraction removes pairs counted twice. The same number is the sum, over integers j from 1 to n − 1, of the smaller of r and j.

For one key loaded x times, let each request contribute its number of required rows capped at x. Call the sum D(x). Across all copies the number of request and copy incidences is at most D(x). Hence the pair charges for that key are at most

```text
sum over j = 1 through n − 1 of min(D(x), j × x)
```

Each term is increasing in the weak sense with nonincreasing marginal gains. D is the sum of capped linear functions. Taking the minimum with another linear function preserves concavity. Charge the mandatory first copy of every key. Then take the largest remaining marginal gains first until the sum could pay for all pair bounds. Fewer loads cannot suffice. A single pair also forces its own bound plus every distinct key neither member uses. Take the strongest of these bounds and the earlier checks. Pairwise schedules need not be jointly compatible.

## Cost and verification

The interactive command uses the standard library by default. It allows up to one million candidate transitions for pair checks and skips already closed intervals. `--bounds native` raises this to 400 million and requires a C++17 compiler for eligible pairs. It builds the checker in private temporary storage. The two evaluators use the same mathematical bound. Jobs with more than 8,192 rows per lane, more than 65,536 distinct keys or excessive bitset workspace retain the independent bounds. The output shows how many pairs actually ran. The total replay bound analysis accepts at most 1,048,576 selected ranks.

```sh
python3 -B -E -S tests/pair_proof.py
python3 -B -E -S tests/load_limits.py
python3 -B -E -S tests/pair_proof.py --compiled
python3 -B -E -S tests/load_limits.py --compiled --live
```

The [collector](../bench/pair_study.py) takes the [same pinned local archives](prompt-traces.md#reproduce), uses eight slots and checks fresh cohorts. Starts keeps all prompt positions and the first four decoder inputs. Suffix uses the following 32 OLMoE or 12 Granite inputs. Whole covers every position in pairs. Cohorts of a given size are disjoint within a study. Each repetition of a pair at another concurrency must produce the same bound.

```sh
python3 -B -E -S tests/pair_receipts.py
python3 -B -E -S bench/pair_report.py results/trace/finite --check
# With existing local archives and C++17
mkdir -p build/runs/my-limits
python3 -B -E -S bench/pair_study.py --out build/runs/my-limits/runs.json
python3 -B -E -S bench/pair_report.py build/runs/my-limits --routes .local/traces --current
```

Use a fresh output folder. The collector verifies completed trials and input digests before resuming a partial receipt. The report generator refuses to overwrite existing tables. Use `--check` on a completed folder.

The tests independently enumerate partial-row subsets for 6,666 evaluations. They compare lower bounds with exact schedules for 1,815 tiny instances. The strongest of three tested horizons and the cold distinct count was tight in 1,292 of the 1,700 pairs. The native checker matched the separate Python calculation on 2,545 pairs. The live test requires a build and the Cues checkpoint.
