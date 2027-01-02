# Which loads could be avoided on a recorded engine run?

The [dispatch audit](../../../docs/frontier.md) checks what was in each slot for every multiplication. The [records](cues.jsonl) contain lane assignments, engine counters and dispatch numbers with slot and transfer information, in the same order as the [independent public reference](../../graphs/ready-feedback.json). The 16 inputs mix raw prompts and rendered chat. This tiny Cues model tests agreement and resource accounting. It cannot establish performance on pretrained models that exceed RAM.

Each of 48 cold runs served all 16 requests. The study varies the lane count from 1 through 16 and uses four slots, 32-position prompt chunks and an eight-token cap. Every run matched all 2,726 recorded rank destinations and 33 output token IDs. That is 130,848 rank destinations and 1,584 output IDs over repeated runs. The interleaved control serves one lane per dispatch. Fixed uses deadline order with a maximum read width of four. Adaptive uses immediate groups with the same width ceiling. All three use the same executable, file, input order and default 100 μs window setting.

### Sixteen lanes

| Policy | Loads | Batches | Best keeping each group together | Best in the same key order | Aligned optimum | Peak lead in rows |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Interleaved | 243 | 243 | 187 | 187 | 105 | 8 |
| Fixed | 129 | 56 | 123 | 108 | 105 | 1 |
| Adaptive | 136 | 62 | 128 | 111 | 105 | 1 |

**Fixed won on both logical loads and batches here.** Adaptive used 31 more loads than alignment. Allowing perfect cache management while retaining simultaneous groups removes eight. Dropping that simultaneous residency requirement removes another 17. Moving from the recorded key order to aligned rows removes six. These are successive offline relaxations. They do not predict the effect of a live policy change.

Fresh loads shared among decoders numbered 46 for fixed and 44 for adaptive. The verifier derives these counts from the positions of the original ranks. A repeated prompt token is never an extra decoder. The [earlier sharing audit](../../../docs/sharing.md) explains why distinct generated prefixes require additional checks.

### All lane counts

| Policy | Loads | Batches | Replacement gap | Grouping gap | Order difference |
| --- | ---: | ---: | ---: | ---: | ---: |
| Interleaved | 5,421 | 5,421 | 1,142 | 0 | +696 |
| Fixed | 4,224 | 1,973 | 271 | 481 | −96 |
| Adaptive | 4,217 | 2,846 | 468 | 262 | −81 |

Across all runs, adaptive used seven fewer loads and **873 more batches** than fixed. A batch is a logical group of expert weights. It normally requires three matrix transfers. Hardware operations can differ. The ordering of concurrent requests varies across executions. These sums describe one run of each setting. They are neither timing estimates nor evidence of a general win.

The aligned comparison keeps the actual assignment on every lane and its request order, so the baseline can vary across runs. A negative order difference means the observed interleaving with perfect scalar replacement beats alignment of those same lane chains. For one lane, alignment needs 435 loads on each policy. All have zero lead. An alignment that could start all requests concurrently would change that comparison by 330 loads.

### Verify or rerun

```sh
python3 -B -E -S tests/order_study.py
# With a built executable and Cues
python3 -B -E -S tests/order_study.py --out build/runs/new-orders.jsonl
```

[The driver](../../../tests/order_study.py) checks the Cues file and reference hashes. A rerun checks tokens and ranks during collection. The compact receipt preserves order marks, not the returned text. Offline checks replay the marks against reference routes and reconcile counts. The maximum service gap and number of eviction assists are reported engine counters with consistency checks. The marks alone cannot reconstruct turn boundaries. No timing, memory or physical read estimate is derived from this audit.

The other files here are [OLMoE cohort one](olmoe.json), [cohort two](olmoe-2.json) and [Granite](granite.json) reuse histograms. Each triple gives the earlier row, next row and count of keys with that gap. The [source test](../../../tests/frontier_sources.py) verifies them against pinned traces when available.
