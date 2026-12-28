# Should seven consumers count as seven cache touches?

When one load serves seven requests, counting every rank and counting the dispatch give different histories. A widely shared expert may also be popular in later steps. It may instead have already served most of the requests that will ever need it. This experiment compares the two definitions without changing the router, dispatch order, concurrency or number of weight slots.

[FlashMoE](https://arxiv.org/abs/2601.17063) studies learned replacement for expert weights on SSD. [MoE-CORE](https://arxiv.org/abs/2610.01950) combines several placement and history mechanisms. [TinyLFU](https://arxiv.org/abs/1512.00727) studies frequency-based admission. This experiment isolates replacement with a small exact-index counter table. There is no learning pass, admission rejection, router prediction or prefetch.

## Test design

Use the same [pinned route suffixes](research.md), lane order, disjoint complete cohorts and two wave schedules as [the original replay](../results/trace/waves.csv). At each wave, visit each distinct demanded key once in order of first occurrence. Do not serve future work, reorder hits or insert unselected neighbors. A fresh cohort always starts with an empty cache and zero counters.

Compare LRU, counting once per dispatch, and counting each served rank. Both counter modes have one saturating byte for each possible layer and expert pair, including evicted keys. On a hit, refresh recency. On a miss, fill a free slot or replace the resident with the smallest counter, breaking ties by least recent touch. Always admit the required key. Then add either one or the rank multiplicity to that key's counter, capped at 255. After as many dispatches as the model has possible keys, halve all counters, rounding down. Advance the aging clock once per dispatch in both modes. Counters cannot reveal the contents of any future row.

The primary comparison is **loads avoided by counting dispatches against LRU with 64 slots** at the maximum available concurrency, for aligned and skewed waves on both models. Pool counts before computing a percentage. Compare with the offline minimum for the same waves. Check one, four, eight, twelve and, where available, sixteen requests. Test eight slots and a quarter of each expert bank for capacity sensitivity. Show every loss. The rank counter is a diagnostic comparison.

The decision rule for a live experiment is a reduction of at least 5% for the dispatch counter in **all four** primary cells. Crossing that threshold warrants an opt-in implementation and a matched live comparison. It cannot by itself justify changing a default. These are counts of logical expert loads, with no service times or model of the SSD. A live policy also pays for selecting a victim, updating statistics and interacting with real arrivals and grouped reads.

## Outcome

The [original 426 comparisons](../results/trace/RETENTION.md) pass two of the four primary tests. With 64 slots and skewed waves, the dispatch counter saves 17.35% on OLMoE and 12.22% on Granite. In aligned waves at the same concurrency **it never hits a resident weight**. Counting every rank instead saves 3.89% and 2.14% there. Skewed OLMoE with four requests and eight slots loses 3.50% against LRU. The original dispatch counter does not qualify for a live experiment.

One confound is rounding. Halving a counter set to one immediately erases its history. A burst of seven ranks survives two halvings. A second issue is eviction order during a repeated scan. Consider three equally frequent keys A, B, C visited cyclically with two slots. LRU misses every time. On the first miss after filling the slots, evicting the most recently used key instead keeps A resident until its next use.

## Diagnostic follow-up

This is exploratory and uses the same inputs. Preserve the first report. Change the dispatch increment from 1 to 16 within the same byte and count every saturation. Independently flip the recency tie-break from least to most recent. Run both changes, each alone and the combination, and add a plain most-recently-used control with no counters. A tie on counter value is resolved only among installed entries. Every free slot comes first. Each miss still admits its demanded key. All other rules remain fixed.

The new primary candidate combines a 16-unit increment and most-recent tie-break. Apply the same 5% threshold in all four cells before considering a live trial. The individual changes isolate mechanisms. They cannot replace a failing primary candidate. With no clipping, the 16-unit counter retains four extra binary digits after aging. Where clipping occurs it changes the dynamic range as well.

### What changed

The [diagnostic replay](../results/trace/AGING.md) also passes two primary cells. For aligned OLMoE with 16 requests, the larger increment reduces erasures from 12,103 to 352 without clipping once. It still gives zero hits with the LRU tie-break. For aligned Granite with 12 requests, erasures drop from 2,557 to 37 with the same outcome. Rounding alone cannot explain the absence of hits.

Reversing the tie-break with the original increment saves 5.33% and 8.07% on those two aligned traces. Plain MRU saves 6.28% and 7.55%. Combining reversed ties with the larger increment saves only 0.17% and 0.70%. The interactions are large, and the additional precision actually hurts the primary policy on both aligned traces. The combined policy also loses 3.45% against LRU at four skewed OLMoE requests with eight slots.

Both planned candidates failed. The other variants remain diagnostic controls. A future test of reversed ties needs disjoint positions or prompts and a scheduler that lets actual arrivals and grouped reads change the sequence of demands. No change to the serving policy follows from these experiments.

Run `python3 bench/retention.py` and `python3 bench/retention_report.py` from the repository root. Repeat both commands with `--diagnostic` for the follow-up. Each replay needs NumPy and the pinned trace downloads. The [offline tests](../tests/retention.py) check all 852 original and diagnostic rows against the earlier LRU counts and their offline lower bounds. They also compare every cache transition, counter and clipping event against a separate implementation on small inputs.
