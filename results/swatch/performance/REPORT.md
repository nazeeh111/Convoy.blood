# Swatch on CPU

The model answered **128 of 128 unseen histories** correctly. All 18,432 measured replies over 576 runs matched its independent greedy outputs. 18,432 replies also matched the requested color. The 128 histories recur across 144 cells. The [task design and sharing audit](../../../docs/swatch.md) describe model accuracy, rank parity and isolation.

The reference and timing runs used identical Convoy, native library and independent engine binaries.

Every offload arm used the same four 48 KiB slots, a 64-token prefill chunk, no grace, cyclic ownership and synchronous compute. Interleaving serves just the owner. Convoy can execute other pending uses of the same key. The span4 arm adds eviction assistance and contiguous groups of at most four cold experts. Differences in arrival and eviction order are part of the measured effect.

**Timing sensitivity.** The drive was already serving a median of 13,878 reads/s immediately before the calibration trials and 8,666 before the evaluation trials. These short samples describe activity on the whole drive. The report retains all timed trials without subtracting a background estimate. The slowest eight-request calibration took 404.29 seconds. Treat these rates as observations under shared-machine load.

After 44 calibration runs the direct llama.cpp engine used `2-unified`, its HTTP server used `1-unified-reuse` and Ollama used a thread count of 1. Ollama delegates this GGUF to llama.cpp. Its HTTP result includes the server and runner. Both upstream HTTP servers allow prompt reuse. The direct engines use the same pre-rendered inputs. The selected setting survived all four single-block omissions for 3 of 3 controls. [Inspect every selection](calibration.csv).

Hardware was arm64 Darwin 27.3.0 with 32 GiB RAM. The model fits in memory. Each cell uses all 128 requests once, in four different 32-history blocks. Rates pool total wall time. P95 uses nearest rank over individual requests. RSS is the largest recorded peak. Ollama uses a sampled sum over two processes. All HTTP runs use connected local sockets.

**SSD operations include unrelated activity on the physical drive.** A dash means unavailable. Logical misses, process disk bytes and physical read operations are different counters.

[Protocol](../../../docs/swatch-comparison.md) · [Calibration](tuning.jsonl) · [Raw trials](trials.jsonl) · [Manifest](manifest.json) · [Every pair](comparisons.csv)

![Logical expert loads avoided and task rate changes across all 16 agent counts](sharing.svg)

## Changes at 8–16 agents

Each percentage is the median of nine within-count changes. Positive rates and negative latency or load changes favor the candidate. Faster blocks compare the same 32 histories at the same concurrency. The four blocks contain different questions or histories. Their outcomes provide no confidence interval.

| Scope | Candidate | Control | Rate | p95 | Loads | Read batches | Owner turns | Faster blocks |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| engine | convoy | interleaved | +7.0% | -22.2% | +0.6% | +0.6% | -62.1% | 19/36 |
| engine | span4 | convoy | -4.9% | +3.2% | -12.1% | -44.1% | -39.5% | 20/36 |
| engine | span4 | interleaved | +9.5% | -1.5% | -15.8% | -49.6% | -76.4% | 20/36 |
| engine | convoy | llama-batch | -34.5% | -51.0% | — | — | — | 7/36 |
| engine | span4 | llama-batch | -38.0% | -50.2% | — | — | — | 10/36 |
| server | convoy | interleaved | +6.8% | -6.4% | +6.8% | +6.8% | -66.2% | 20/36 |
| server | span4 | convoy | +11.8% | -11.7% | -10.4% | -49.3% | -46.1% | 24/36 |
| server | span4 | interleaved | +20.2% | -18.7% | -4.3% | -43.8% | -81.3% | 27/36 |
| server | convoy | llama-server | -32.4% | +6.2% | — | — | — | 3/36 |
| server | convoy | ollama | -45.6% | +1.2% | — | — | — | 4/36 |
| server | span4 | llama-server | -24.4% | -3.9% | — | — | — | 7/36 |
| server | span4 | ollama | -29.7% | -4.7% | — | — | — | 7/36 |

The primary comparison pairs Convoy with interleaving. Recompute the task rate at each agent count after leaving out each of the four input blocks in turn. This measures dependence on blocks and timing, with no refitting.
In the engine, 5 of nine high-concurrency cells stayed positive and 3 stayed negative across all four omissions.
In the server, 5 of nine high-concurrency cells stayed positive and 1 stayed negative across all four omissions.

## Why shared work can increase reads

The independent routes require 6,909 uses across the 128 histories. One use covers all the positions requesting the same expert within a single operation of one request. A dispatch can serve several uses. Each dispatch either hits the cache or loads an expert. Relative to interleaving, **saved loads equal saved dispatches minus the decrease in hits**. A negative value under saved loads means additional expert loads.

The hit difference includes hits absorbed into a shared dispatch as well as changes in cache order. This accounting cannot assign a cause to each missing hit. Several loads can occupy one read batch. [All 64 comparisons](balance.csv) include the underlying counts.

| Scope | Agents | Candidate | Saved dispatches | Fewer hits | Saved loads | Saved batches |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| engine | 1 | convoy | +0 | +0 | +0 | +0 |
| engine | 1 | span4 | +0 | +0 | +0 | +2,067 |
| engine | 4 | convoy | +1,855 | +1,793 | +62 | +62 |
| engine | 4 | span4 | +1,882 | +1,549 | +333 | +1,612 |
| engine | 8 | convoy | +3,173 | +3,246 | -73 | -73 |
| engine | 8 | span4 | +3,061 | +2,916 | +145 | +1,215 |
| engine | 16 | convoy | +4,767 | +4,620 | +147 | +147 |
| engine | 16 | span4 | +4,654 | +4,254 | +400 | +1,009 |
| server | 1 | convoy | +0 | +0 | +0 | +0 |
| server | 1 | span4 | +0 | +0 | +0 | +2,067 |
| server | 4 | convoy | +1,985 | +2,149 | -164 | -164 |
| server | 4 | span4 | +2,219 | +1,879 | +340 | +1,555 |
| server | 8 | convoy | +3,847 | +4,155 | -308 | -308 |
| server | 8 | span4 | +4,057 | +3,977 | +80 | +973 |
| server | 16 | convoy | +5,020 | +5,295 | -275 | -275 |
| server | 16 | span4 | +5,234 | +5,155 | +79 | +687 |

## Engine

[Every concurrency](engine.csv) includes rates for both completed and correct tasks, first-output latency, sample peaks, process disk bytes, cached prompt tokens and expert counters.

| Agents | Implementation | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Loads |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | interleaved | 59,787 | 333.28 | 14.5 | 73.57 | 0.0 | 6,909 |
| 1 | convoy | 75,746 | 339.98 | 14.6 | 99.82 | 0.0 | 6,909 |
| 1 | span4 | 50,541 | 425.95 | 14.6 | 178.90 | 0.0 | 6,909 |
| 1 | llama-batch | 74,866 | 55.34 | 18.9 | 101.24 | 2,261.3 | — |
| 2 | interleaved | 50,304 | 532.43 | 16.0 | 175.19 | 0.0 | 5,465 |
| 2 | convoy | 54,812 | 387.47 | 15.9 | 142.11 | 0.0 | 5,561 |
| 2 | span4 | 44,846 | 483.69 | 16.0 | 194.63 | 0.0 | 5,659 |
| 2 | llama-batch | 101,594 | 489.53 | 19.4 | 51.54 | 2,197.3 | — |
| 4 | interleaved | 59,382 | 525.85 | 18.6 | 98.76 | 0.0 | 4,225 |
| 4 | convoy | 51,199 | 802.79 | 18.7 | 154.26 | 346.7 | 4,163 |
| 4 | span4 | 55,445 | 531.53 | 18.8 | 134.07 | 5.3 | 3,892 |
| 4 | llama-batch | 97,128 | 566.49 | 20.1 | 104.49 | 1,642.7 | — |
| 8 | interleaved | 69,152 | 823.98 | 24.0 | 85.22 | 0.0 | 3,003 |
| 8 | convoy | 65,148 | 607.09 | 23.8 | 109.74 | 0.0 | 3,076 |
| 8 | span4 | 76,599 | 560.73 | 24.1 | 92.20 | 0.0 | 2,858 |
| 8 | llama-batch | 279,001 | 930.42 | 21.0 | 7.17 | 1,962.7 | — |
| 16 | interleaved | 76,962 | 1,081.52 | 34.4 | 98.17 | 0.0 | 1,990 |
| 16 | convoy | 101,379 | 819.12 | 34.5 | 33.73 | 0.0 | 1,843 |
| 16 | span4 | 96,407 | 845.26 | 34.0 | 75.33 | 0.0 | 1,590 |
| 16 | llama-batch | 110,436 | 1,697.10 | 22.7 | 44.40 | 1,664.0 | — |

* Convoy finished more tasks per hour than interleaved at 10 of 16 agent counts. Convoy p95 was higher at 7 counts.
* Convoy finished more tasks per hour than llama-batch at 4 of 16 agent counts. Convoy p95 was higher at 3 counts.

## Server

[Every concurrency](server.csv) includes rates for both completed and correct tasks, first-output latency, sample peaks, process disk bytes, cached prompt tokens and expert counters.

| Agents | Implementation | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Loads |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | interleaved | 33,072 | 412.75 | 15.0 | 212.31 | 5.3 | 6,909 |
| 1 | convoy | 23,346 | 525.04 | 15.0 | 404.30 | 0.0 | 6,909 |
| 1 | span4 | 30,237 | 431.63 | 15.1 | 197.97 | 3,904.0 | 6,909 |
| 1 | llama-server | 58,886 | 419.16 | 24.3 | 116.43 | 789.3 | — |
| 1 | ollama | 56,411 | 513.71 | 51.2 | 145.07 | 2,496.0 | — |
| 2 | interleaved | 30,532 | 497.48 | 16.5 | 194.73 | 0.0 | 5,210 |
| 2 | convoy | 23,934 | 593.19 | 16.4 | 308.99 | 0.0 | 5,360 |
| 2 | span4 | 27,111 | 624.64 | 16.5 | 247.87 | 0.0 | 5,362 |
| 2 | llama-server | 56,304 | 621.92 | 24.8 | 129.32 | 512.0 | — |
| 2 | ollama | 81,221 | 576.97 | 52.7 | 114.63 | 2,794.7 | — |
| 4 | interleaved | 32,334 | 772.82 | 19.2 | 191.94 | 0.0 | 3,994 |
| 4 | convoy | 30,002 | 982.08 | 19.2 | 229.20 | 581.3 | 4,158 |
| 4 | span4 | 35,331 | 790.00 | 19.5 | 166.34 | 0.0 | 3,654 |
| 4 | llama-server | 76,120 | 714.49 | 25.6 | 69.96 | 256.0 | — |
| 4 | ollama | 89,482 | 726.02 | 53.9 | 48.50 | 3,162.7 | — |
| 8 | interleaved | 32,434 | 1,315.15 | 24.7 | 281.49 | 0.0 | 2,289 |
| 8 | convoy | 37,548 | 1,067.88 | 24.6 | 144.61 | 0.0 | 2,597 |
| 8 | span4 | 37,948 | 1,005.46 | 24.6 | 218.23 | 0.0 | 2,209 |
| 8 | llama-server | 65,373 | 1,094.71 | 27.0 | 102.15 | 490.7 | — |
| 8 | ollama | 68,997 | 1,055.09 | 56.0 | 86.95 | 1,642.7 | — |
| 16 | interleaved | 43,202 | 1,725.12 | 35.5 | 89.01 | 0.0 | 1,385 |
| 16 | convoy | 41,019 | 1,787.23 | 35.5 | 124.29 | 0.0 | 1,660 |
| 16 | span4 | 58,000 | 1,577.79 | 35.2 | 118.20 | 5.3 | 1,306 |
| 16 | llama-server | 49,696 | 2,462.93 | 29.6 | 104.32 | 320.0 | — |
| 16 | ollama | 76,913 | 1,422.39 | 59.7 | 59.49 | 1,258.7 | — |

* Convoy finished more tasks per hour than interleaved at 7 of 16 agent counts. Convoy p95 was higher at 10 counts.
* Convoy finished more tasks per hour than llama-server at 0 of 16 agent counts. Convoy p95 was higher at 10 counts.
* Convoy finished more tasks per hour than ollama at 0 of 16 agent counts. Convoy p95 was higher at 12 counts.

Compare the single-key arm with interleaving first. A one-agent difference cannot come from cross-request sharing. The grouped arm changes more than one mechanism.
