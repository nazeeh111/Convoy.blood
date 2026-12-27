# Cues CPU measurements

5,376 checked responses across 224 timed runs on arm64 Darwin 27.3.0 with 32 GiB RAM. Every response matched its target, prompt length and accepted byte-token count. Cues is a 1.5 MB locally trained memorization fixture. Its weights fit in memory.

The CSV files include every concurrency, pooled p95 to first text, raw trial ranges, the selected settings and physical read counters. Rates divide completed requests by total elapsed time. Latencies use nearest rank on all requests in the cell. Peak memory is the largest trial RSS. Ollama uses the sampled sum of the Go server and runner, which can miss short peaks and double-count shared pages.

**Device-wide I/O includes every process on the physical drive.** The 100 ms pre-run observations in the CSVs measure background traffic. Unrelated reads can overwhelm these short trials. The process byte counter and logical expert fetches answer separate questions. A dash means unavailable or inapplicable.

## Engine

[All 48 cells](engine.csv)

The direct batched engine uses the clean llama.cpp library. Ollama delegates this GGUF to llama.cpp. Its additional HTTP and scheduling work appears in the server measurements.

| Agents | Implementation | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Logical fetches |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | convoy | 19,361 | 539.96 | 14.1 | 961.03 | 20.5 | 1,828 |
| 1 | interleaved | 21,163 | 478.96 | 14.2 | 876.04 | 20.5 | 1,828 |
| 1 | llama-batch | 1,202,942 | 5.34 | 18.5 | 11.65 | 1,884.2 | — |
| 2 | convoy | 23,525 | 716.63 | 15.3 | 664.03 | 7,884.8 | 1,628 |
| 2 | interleaved | 27,328 | 481.56 | 15.3 | 652.36 | 7,229.4 | 1,689 |
| 2 | llama-batch | 259,326 | 136.84 | 18.8 | 63.61 | 2,949.1 | — |
| 4 | convoy | 37,471 | 733.52 | 17.8 | 477.00 | 2,457.6 | 1,380 |
| 4 | interleaved | 35,224 | 1,068.65 | 17.8 | 572.87 | 0.0 | 1,492 |
| 4 | llama-batch | 216,949 | 489.93 | 18.8 | 44.72 | 4,341.8 | — |
| 8 | convoy | 36,448 | 1,765.95 | 22.2 | 731.20 | 0.0 | 1,017 |
| 8 | interleaved | 54,118 | 1,022.34 | 22.5 | 366.45 | 0.0 | 1,387 |
| 8 | llama-batch | 1,814,638 | 68.17 | 20.2 | 8.37 | 5,406.7 | — |
| 16 | convoy | 101,107 | 753.73 | 31.5 | 176.98 | 4,608.0 | 785 |
| 16 | interleaved | 58,992 | 1,134.05 | 30.7 | 306.01 | 0.0 | 1,193 |
| 16 | llama-batch | 1,878,800 | 73.73 | 22.2 | 11.38 | 1,884.2 | — |

* Convoy completed more tasks per hour than interleaved at 7 of 16 concurrency levels. Its p95 was higher at 8 levels.
* Convoy completed more tasks per hour than llama-batch at 0 of 16 concurrency levels. Its p95 was higher at 16 levels.

At 16 agents Convoy issued 785 logical fetches and interleaving issued 1,193. The relative change was -34.2%. Throughput changed by +71.4% and p95 by -33.5%.

## Server

[All 64 cells](server.csv)

Streaming HTTP/1.1 runs over inherited, connected local sockets. Timing ends after the client processes the final reply. The Ollama row uses the pinned server handlers with a descriptor transport adapter.

| Agents | Implementation | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Logical fetches |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | convoy | 14,543 | 597.26 | 14.4 | 1,240.43 | 0.0 | 1,828 |
| 1 | interleaved | 12,746 | 548.99 | 14.3 | 1,431.84 | 2,949.1 | 1,828 |
| 1 | llama-server | 55,750 | 454.77 | 23.8 | 312.07 | 1,310.7 | — |
| 1 | ollama | 21,908 | 467.58 | 49.2 | 791.27 | 6,062.1 | — |
| 2 | convoy | 13,896 | 948.51 | 15.7 | 1,251.19 | 20.5 | 1,671 |
| 2 | interleaved | 16,404 | 791.50 | 15.8 | 1,072.70 | 2,560.0 | 1,674 |
| 2 | llama-server | 27,621 | 541.37 | 23.5 | 675.54 | 1,065.0 | — |
| 2 | ollama | 46,152 | 511.67 | 49.8 | 354.38 | 5,406.7 | — |
| 4 | convoy | 20,302 | 1,333.90 | 18.1 | 765.71 | 1,740.8 | 1,451 |
| 4 | interleaved | 16,495 | 1,547.24 | 17.9 | 1,171.06 | 102.4 | 1,495 |
| 4 | llama-server | 45,988 | 687.46 | 24.3 | 348.35 | 2,621.4 | — |
| 4 | ollama | 29,823 | 885.74 | 51.5 | 514.58 | 3,522.6 | — |
| 8 | convoy | 24,688 | 1,443.76 | 22.9 | 799.08 | 675.8 | 1,150 |
| 8 | interleaved | 20,436 | 2,142.67 | 22.4 | 927.37 | 9,113.6 | 1,304 |
| 8 | llama-server | 54,583 | 892.10 | 26.2 | 304.08 | 737.3 | — |
| 8 | ollama | 28,918 | 1,317.67 | 53.2 | 773.63 | 5,161.0 | — |
| 16 | convoy | 37,097 | 2,049.21 | 32.7 | 522.81 | 0.0 | 774 |
| 16 | interleaved | 29,357 | 2,426.22 | 27.9 | 633.09 | 327.7 | 1,271 |
| 16 | llama-server | 73,325 | 853.75 | 28.8 | 368.43 | 1,556.5 | — |
| 16 | ollama | 47,931 | 1,522.28 | 58.8 | 460.65 | 5,980.2 | — |

* Convoy completed more tasks per hour than interleaved at 10 of 16 concurrency levels. Its p95 was higher at 7 levels.
* Convoy completed more tasks per hour than llama-server at 0 of 16 concurrency levels. Its p95 was higher at 16 levels.
* Convoy completed more tasks per hour than ollama at 0 of 16 concurrency levels. Its p95 was higher at 16 levels.

At 16 agents Convoy issued 774 logical fetches and interleaving issued 1,271. The relative change was -39.1%. Throughput changed by +26.4% and p95 by -15.5%.
