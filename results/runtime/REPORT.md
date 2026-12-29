# Shared execution with and without the register tile

**The grouped NEON configuration missed the requirements for a recommendation across both scopes.**

All 30,720 timed answers in 960 trials matched the independent greedy targets. These are repeated measurements on 128 histories over 240 cells. Each cell used four different 32-history blocks. Every history returned six correct characters.

[Design](../../docs/runtime-comparison.md) · [Untimed route checks](parity.json) · [Build and sample fields](manifest.json) · [Every paired comparison](comparisons.csv) · [Summary](summary.csv) · [Block 1](block1.jsonl) · [Block 2](block2.jsonl) · [Block 3](block3.jsonl) · [Block 4](block4.jsonl)

## Primary result at 8–16 agents

Both arms share ready work, serve victims before eviction and group up to four adjacent experts. The only command difference is the F32 NEON flag. Rates and p95 are median relative changes over nine agent counts. Wins compare durations on the same block. Stable gains require a higher rate after each possible single-block omission at the same count.

| Scope | Task rate | p95 | Logical loads | Faster blocks | Stable gains | Pass |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| engine | +8.7% | +3.0% | +4.3% | 17/36 | 3/9 | no |
| server | +10.9% | -16.6% | +6.5% | 22/36 | 5/9 | yes |

Positive rates and negative p95 favor the tile. The decision requires over 5% higher median rate, no increase in median p95 and at least 19 of 36 paired wins for each scope.

## All matched effects at 8–16 agents

A suffix of `-neon` enables register reuse for eligible F32 projections. Interleaved execution can also use the tile on a multi-position prefill inside one request. The single policy shares one key at a time. Grouped adds eviction assistance and adjacent reads. Every offload policy uses four 48 KiB slots, no grace and synchronous compute. Changes in graph readiness can change the order of cache accesses even when only a compute flag changes.

| Scope | Candidate | Control | Rate | p95 | Loads | Batches | Faster blocks |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| engine | interleaved-neon | interleaved | -4.8% | -2.3% | +3.5% | +3.5% | 17/36 |
| engine | single-neon | single | +6.4% | -16.0% | +3.0% | +3.0% | 18/36 |
| engine | grouped-neon | grouped | +8.7% | +3.0% | +4.3% | -1.2% | 17/36 |
| engine | single | interleaved | +5.9% | +3.7% | -4.5% | -4.5% | 20/36 |
| engine | grouped | interleaved | +3.1% | -6.5% | -12.8% | -46.0% | 19/36 |
| engine | grouped | single | +9.6% | -8.9% | -9.5% | -42.7% | 22/36 |
| engine | grouped | llama-batch | -40.0% | -53.4% | — | — | 11/36 |
| engine | single-neon | interleaved-neon | +8.0% | -7.5% | -4.4% | -4.4% | 23/36 |
| engine | grouped-neon | interleaved-neon | +7.7% | -1.5% | -13.8% | -46.3% | 20/36 |
| engine | grouped-neon | single-neon | -0.6% | +4.8% | -12.0% | -44.7% | 17/36 |
| engine | grouped-neon | llama-batch | -33.9% | -50.4% | — | — | 8/36 |
| server | interleaved-neon | interleaved | +7.1% | -1.2% | +7.9% | +7.9% | 18/36 |
| server | single-neon | single | -0.9% | -7.7% | +3.2% | +3.2% | 16/36 |
| server | grouped-neon | grouped | +10.9% | -16.6% | +6.5% | +5.2% | 22/36 |
| server | single | interleaved | +12.2% | -8.2% | +9.8% | +9.8% | 24/36 |
| server | grouped | interleaved | +9.1% | -7.7% | +0.0% | -45.2% | 21/36 |
| server | grouped | single | -0.7% | -8.9% | -13.3% | -49.3% | 16/36 |
| server | grouped | llama-server | -38.6% | +0.1% | — | — | 7/36 |
| server | grouped | ollama | -42.4% | +11.4% | — | — | 5/36 |
| server | single-neon | interleaved-neon | +2.8% | -16.0% | +2.9% | +2.9% | 19/36 |
| server | grouped-neon | interleaved-neon | +18.6% | -17.1% | -6.2% | -46.0% | 25/36 |
| server | grouped-neon | single-neon | +11.9% | -8.4% | -12.0% | -48.8% | 26/36 |
| server | grouped-neon | llama-server | -28.4% | -19.9% | — | — | 7/36 |
| server | grouped-neon | ollama | -34.7% | -3.0% | — | — | 6/36 |

## Per-request measurements

Hardware was arm64 Darwin 27.3.0 with 32 GiB RAM. The 1.5 MB checkpoint fits in RAM. The CPU engines use pre-rendered ChatML. Servers accept the same three messages over connected HTTP sockets. The upstream controls use the [frozen development settings](../swatch/performance/calibration.csv). All three upstream binaries matched the calibration hashes.

Rates pool wall times, p95 uses nearest rank over individual requests and RSS shows the largest observed peak. Ollama uses a sampled server and runner sum. A dash indicates an unavailable metric. The tile column counts projections executed by the tile as a fraction of all three projections per routed rank.

Median physical drive reads per second just before a trial were 4,127. **SSD operations include unrelated processes.** The table divides them by accepted non-EOS tokens. Process disk bytes follow OS accounting and can be zero even when the expert loader runs. Block sensitivity does not establish a confidence interval.

### Engine at 16 agents

[All 16 counts](engine.csv)

| Configuration | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Loads | Tile |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| interleaved | 117,572 | 767.88 | 34.4 | 34.05 | 0.0 | 2,036 | 0.0% |
| interleaved-neon | 110,857 | 921.39 | 34.4 | 48.48 | 0.0 | 1,856 | 85.7% |
| single | 112,672 | 683.12 | 34.7 | 34.60 | 0.0 | 1,655 | 0.0% |
| single-neon | 119,681 | 665.06 | 34.3 | 45.34 | 0.0 | 1,704 | 98.3% |
| grouped | 100,481 | 954.07 | 34.3 | 44.33 | 0.0 | 1,535 | 0.0% |
| grouped-neon | 118,763 | 982.77 | 34.5 | 35.87 | 0.0 | 1,499 | 98.0% |
| llama-batch | 108,430 | 2,048.81 | 22.6 | 66.89 | 2,112.0 | — | — |

### Server at 16 agents

[All 16 counts](server.csv)

| Configuration | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Loads | Tile |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| interleaved | 41,911 | 1,749.58 | 35.0 | 96.12 | 0.0 | 1,238 | 0.0% |
| interleaved-neon | 37,900 | 2,417.39 | 35.4 | 130.55 | 0.0 | 1,776 | 85.7% |
| single | 58,222 | 1,188.40 | 35.7 | 52.13 | 320.0 | 1,624 | 0.0% |
| single-neon | 51,611 | 1,603.38 | 35.4 | 87.35 | 0.0 | 1,599 | 98.5% |
| grouped | 57,826 | 1,662.25 | 35.2 | 89.43 | 0.0 | 1,238 | 0.0% |
| grouped-neon | 51,376 | 1,363.55 | 35.4 | 115.34 | 0.0 | 1,362 | 98.4% |
| llama-server | 56,363 | 2,235.03 | 29.5 | 90.73 | 661.3 | — | — |
| ollama | 47,523 | 2,394.23 | 59.9 | 76.99 | 3,050.7 | — | — |
