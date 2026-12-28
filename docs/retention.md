# Should seven consumers count as seven cache touches?

When one load serves seven requests, counting every rank and counting the dispatch give different histories. A widely shared expert may also be popular in later steps. It may instead have already served most of the requests that will ever need it. This experiment compares the two definitions without changing the router, dispatch order, concurrency or number of weight slots.

[FlashMoE](https://arxiv.org/abs/2601.17063) studies learned replacement for expert weights on SSD. [MoE-CORE](https://arxiv.org/abs/2610.01950) combines several placement and history mechanisms. [TinyLFU](https://arxiv.org/abs/1512.00727) studies frequency-based admission. This experiment isolates replacement with a small exact-index counter table. There is no learning pass, admission rejection, router prediction or prefetch.

## Test design

Use the same [pinned route suffixes](research.md), lane order, disjoint complete cohorts and two wave schedules as [the original replay](../results/trace/waves.csv). At each wave, visit each distinct demanded key once in order of first occurrence. Do not serve future work, reorder hits or insert unselected neighbors. A fresh cohort always starts with an empty cache and zero counters.

Compare LRU, counting once per dispatch, and counting each served rank. Both counter modes have one saturating byte for each possible layer and expert pair, including evicted keys. On a hit, refresh recency. On a miss, fill a free slot or replace the resident with the smallest counter, breaking ties by least recent touch. Always admit the required key. Then add either one or the rank multiplicity to that key's counter, capped at 255. After as many dispatches as the model has possible keys, halve all counters, rounding down. Advance the aging clock once per dispatch in both modes. Counters cannot reveal the contents of any future row.

The primary comparison is **loads avoided by counting dispatches against LRU with 64 slots** at the maximum available concurrency, for aligned and skewed waves on both models. Pool counts before computing a percentage. Compare with the offline minimum for the same waves. Check one, four, eight, twelve and, where available, sixteen requests. Test eight slots and a quarter of each expert bank for capacity sensitivity. Show every loss. The rank counter is a diagnostic comparison.

The decision rule for a live experiment is a reduction of at least 5% for the dispatch counter in **all four** primary cells. Crossing that threshold warrants an opt-in implementation and a matched live comparison. It cannot by itself justify changing a default. These are counts of logical expert loads, with no service times or model of the SSD. A live policy also pays for selecting a victim, updating statistics and interacting with real arrivals and grouped reads.
