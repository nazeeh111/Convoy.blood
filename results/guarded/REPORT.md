# Cues CPU measurements

10,752 checked responses across 448 timed runs on arm64 Darwin 27.3.0 with 32 GiB RAM. Every response matched its target, prompt length and accepted byte-token count. Cues is a 1.5 MB locally trained memorization fixture. Its weights fit in memory.

The CSV files include every concurrency, pooled p95 to first text, raw trial ranges, the selected settings and physical read counters. Rates divide completed requests by total elapsed time. Latencies use nearest rank on all requests in the cell. Peak memory is the largest trial RSS. Ollama uses the sampled sum of the Go server and runner, which can miss short peaks and double-count shared pages.

**Device-wide I/O includes every process on the physical drive.** The 100 ms pre-run observations in the CSVs measure background traffic. Unrelated reads can overwhelm these short trials. The process byte counter and logical expert fetches answer separate questions. A dash means unavailable or inapplicable.

Each offload arm used four 48 KiB expert slots. Calibration chose settings for each scope separately on eight other prompts at one and eight agents. The benchmark fixes each winner for all 16 concurrency levels. See [the tuning records](tuning.jsonl) and [the protocol](../../docs/benchmark.md).

| Scope | Implementation | Chosen setting |
| --- | --- | --- |
| engine | convoy | `4-0-pipe-planes` |
| engine | interleaved | `4-0-sync` |
| engine | llama-batch | `1-unified` |
| server | convoy | `4-0-pipe-planes` |
| server | interleaved | `4-0-sync` |
| server | llama-server | `1-unified` |
| server | ollama | `1` |

## Engine

[All 48 cells](engine.csv)

The direct batched engine uses the clean llama.cpp library. Ollama delegates this GGUF to llama.cpp. Its additional HTTP and scheduling work appears in the server measurements.

| Agents | Implementation | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Logical fetches |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | convoy | 23,104 | 557.56 | 14.2 | 585.74 | 2,846.7 | 3,656 |
| 1 | interleaved | 38,713 | 430.69 | 14.1 | 462.52 | 0.0 | 3,656 |
| 1 | llama-batch | 210,678 | 42.57 | 18.4 | 101.94 | 4,055.0 | — |
| 2 | convoy | 37,468 | 532.95 | 15.4 | 473.97 | 1,433.6 | 3,157 |
| 2 | interleaved | 47,308 | 443.16 | 15.3 | 383.15 | 0.0 | 3,237 |
| 2 | llama-batch | 868,211 | 26.95 | 18.8 | 13.65 | 3,932.2 | — |
| 4 | convoy | 41,596 | 835.64 | 17.9 | 355.32 | 0.0 | 2,579 |
| 4 | interleaved | 38,669 | 723.78 | 17.8 | 390.72 | 0.0 | 2,862 |
| 4 | llama-batch | 255,239 | 274.01 | 19.3 | 55.23 | 4,751.4 | — |
| 8 | convoy | 44,973 | 1,255.40 | 22.2 | 313.23 | 0.0 | 1,637 |
| 8 | interleaved | 59,222 | 733.39 | 22.5 | 238.15 | 20.5 | 2,400 |
| 8 | llama-batch | 462,409 | 633.47 | 20.3 | 59.52 | 4,638.7 | — |
| 16 | convoy | 62,606 | 1,176.13 | 31.5 | 254.43 | 532.5 | 1,052 |
| 16 | interleaved | 85,655 | 1,343.45 | 31.2 | 172.18 | 0.0 | 2,145 |
| 16 | llama-batch | 377,612 | 769.35 | 22.2 | 60.25 | 3,358.7 | — |

* Convoy completed more tasks per hour than interleaved at 2 of 16 concurrency levels. Its p95 was higher at 14 levels.
* Convoy completed more tasks per hour than llama-batch at 0 of 16 concurrency levels. Its p95 was higher at 16 levels.

At 16 agents Convoy issued 1,052 logical fetches and interleaving issued 2,145. The relative change was -51.0%. Throughput changed by -26.9% and p95 by -12.5%.

## Server

[All 64 cells](server.csv)

Streaming HTTP/1.1 runs over inherited, connected local sockets. Timing ends after the client processes the final reply. The Ollama row uses the pinned server handlers with a descriptor transport adapter.

| Agents | Implementation | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Logical fetches |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | convoy | 15,277 | 604.50 | 14.5 | 901.57 | 51.2 | 3,656 |
| 1 | interleaved | 19,346 | 555.41 | 14.5 | 790.74 | 2,826.2 | 3,656 |
| 1 | llama-server | 46,703 | 402.92 | 23.9 | 268.44 | 3,891.2 | — |
| 1 | ollama | 34,952 | 433.60 | 49.9 | 550.31 | 4,546.6 | — |
| 2 | convoy | 20,211 | 721.50 | 15.7 | 710.42 | 0.0 | 3,198 |
| 2 | interleaved | 23,702 | 815.30 | 15.8 | 488.11 | 10.2 | 3,250 |
| 2 | llama-server | 74,625 | 420.89 | 24.2 | 228.51 | 696.3 | — |
| 2 | ollama | 56,274 | 434.19 | 50.5 | 248.41 | 3,932.2 | — |
| 4 | convoy | 20,869 | 1,381.74 | 18.2 | 776.37 | 1,699.8 | 2,590 |
| 4 | interleaved | 21,993 | 1,126.20 | 18.2 | 735.57 | 0.0 | 2,777 |
| 4 | llama-server | 64,289 | 771.54 | 24.7 | 193.94 | 1,597.4 | — |
| 4 | ollama | 40,634 | 800.60 | 51.0 | 301.38 | 5,857.3 | — |
| 8 | convoy | 36,762 | 1,671.64 | 23.1 | 417.68 | 10.2 | 1,691 |
| 8 | interleaved | 26,285 | 1,590.73 | 23.0 | 735.23 | 1,843.2 | 2,272 |
| 8 | llama-server | 85,683 | 905.91 | 26.2 | 151.15 | 1,269.8 | — |
| 8 | ollama | 46,462 | 1,218.58 | 54.5 | 375.01 | 4,546.6 | — |
| 16 | convoy | 43,313 | 1,509.52 | 32.5 | 375.21 | 0.0 | 1,073 |
| 16 | interleaved | 27,833 | 2,342.66 | 32.0 | 641.48 | 41.0 | 2,178 |
| 16 | llama-server | 92,243 | 1,038.61 | 28.9 | 160.16 | 1,515.5 | — |
| 16 | ollama | 97,374 | 825.69 | 58.6 | 180.07 | 2,457.6 | — |

* Convoy completed more tasks per hour than interleaved at 11 of 16 concurrency levels. Its p95 was higher at 8 levels.
* Convoy completed more tasks per hour than llama-server at 0 of 16 concurrency levels. Its p95 was higher at 16 levels.
* Convoy completed more tasks per hour than ollama at 0 of 16 concurrency levels. Its p95 was higher at 14 levels.

At 16 agents Convoy issued 1,073 logical fetches and interleaving issued 2,178. The relative change was -50.7%. Throughput changed by +55.6% and p95 by -35.6%.
