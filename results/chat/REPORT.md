# Cues chat on CPU

10,752 checked responses across 448 timed runs on arm64 Darwin 27.3.0 with 32 GiB RAM. Every response matched its target, prompt length and accepted byte-token count. Cues is a 1.5 MB locally trained memorization fixture. Its weights fit in memory.

The CSV files include every concurrency, pooled p95 to first text, raw trial ranges, the selected settings and physical read counters. Rates divide completed requests by total elapsed time. Latencies use nearest rank on all requests in the cell. Peak memory is the largest trial RSS. Ollama uses the sampled sum of the Go server and runner, which can miss short peaks and double-count shared pages.

**Device-wide I/O includes every process on the physical drive.** The 100 ms pre-run observations in the CSVs measure background traffic. Unrelated reads can overwhelm these short trials. The process byte counter and logical expert fetches answer separate questions. A dash means unavailable or inapplicable.

Each server received one user message per request. Convoy and Ollama used `/api/chat`. The llama.cpp server used `/v1/chat/completions`. The direct engines received matching, already formatted ChatML. The [study design](../../docs/chat-benchmark.md) explains timing, EOS accounting, prompt caching and the tuning grid.

The following counts pool all server concurrency levels. The accepted token denominator excludes EOS. The two upstream servers include EOS in their own evaluation counts. Prefix reuse concerns prompt tokens. A shared expert load concerns immutable weights.

| Server | Input tokens | Cached input tokens | Reported output count | Accepted tokens |
| --- | ---: | ---: | ---: | ---: |
| convoy | 38,016 | 0 | 6,400 | 6,400 |
| interleaved | 38,016 | 0 | 6,400 | 6,400 |
| llama-server | 38,016 | 6,010 | 7,936 | 6,400 |
| ollama | 38,016 | 6,036 | 7,936 | 6,400 |

Each offload arm used four 48 KiB expert slots. Calibration chose settings for each scope separately on eight other prompts at one and eight agents. The benchmark fixes each winner for all 16 concurrency levels. See [the tuning records](tuning.jsonl) and [the protocol](../../docs/benchmark.md).

| Scope | Implementation | Chosen setting |
| --- | --- | --- |
| engine | convoy | `4-100-sync-span-b64` |
| engine | interleaved | `4-0-sync-b64` |
| engine | llama-batch | `1-unified` |
| server | convoy | `4-100-sync-span` |
| server | interleaved | `4-0-pipe-b64` |
| server | llama-server | `1-unified-reuse` |
| server | ollama | `1` |

## Engine

[All 48 cells](engine.csv)

The direct batched engine uses the clean llama.cpp library. Ollama delegates this GGUF to llama.cpp. Its additional HTTP and scheduling work appears in the server measurements.

| Agents | Implementation | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Logical fetches |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | convoy | 87,751 | 259.30 | 14.4 | 117.24 | 0.0 | 4,028 |
| 1 | interleaved | 64,684 | 299.02 | 14.4 | 186.26 | 0.0 | 4,028 |
| 1 | llama-batch | 281,439 | 4.64 | 18.7 | 16.50 | 3,645.4 | — |
| 2 | convoy | 77,846 | 315.58 | 15.7 | 107.72 | 0.0 | 3,357 |
| 2 | interleaved | 57,185 | 362.28 | 15.7 | 191.34 | 0.0 | 3,462 |
| 2 | llama-batch | 253,616 | 202.86 | 19.1 | 14.05 | 3,113.0 | — |
| 4 | convoy | 46,930 | 555.40 | 18.2 | 237.94 | 0.0 | 2,595 |
| 4 | interleaved | 56,615 | 569.41 | 18.1 | 167.51 | 0.0 | 2,966 |
| 4 | llama-batch | 170,920 | 513.71 | 19.8 | 63.64 | 1,351.7 | — |
| 8 | convoy | 53,516 | 1,039.58 | 23.0 | 325.52 | 0.0 | 1,865 |
| 8 | interleaved | 69,067 | 757.89 | 23.1 | 238.15 | 0.0 | 2,387 |
| 8 | llama-batch | 279,366 | 643.97 | 20.8 | 56.92 | 3,809.3 | — |
| 16 | convoy | 124,836 | 960.35 | 32.3 | 62.41 | 0.0 | 1,216 |
| 16 | interleaved | 102,213 | 1,074.30 | 32.5 | 80.54 | 0.0 | 1,965 |
| 16 | llama-batch | 407,595 | 335.92 | 22.5 | 18.22 | 3,809.3 | — |

* Convoy completed more tasks per hour than interleaved at 9 of 16 concurrency levels. Its p95 was higher at 4 levels.
* Convoy completed more tasks per hour than llama-batch at 0 of 16 concurrency levels. Its p95 was higher at 15 levels.

At 16 agents Convoy issued 1,216 logical fetches and interleaving issued 1,965. The relative change was -38.1%. Throughput changed by +22.1% and p95 by -10.6%.

## Server

[All 64 cells](server.csv)

Streaming HTTP/1.1 runs over inherited, connected local sockets. Timing ends after the client processes the final reply. The Ollama row uses the pinned server handlers with a descriptor transport adapter.

| Agents | Implementation | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Logical fetches |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | convoy | 35,766 | 410.19 | 15.0 | 266.01 | 0.0 | 5,184 |
| 1 | interleaved | 30,278 | 516.27 | 14.8 | 370.00 | 0.0 | 4,028 |
| 1 | llama-server | 72,307 | 429.93 | 24.1 | 107.56 | 614.4 | — |
| 1 | ollama | 39,379 | 380.31 | 50.7 | 216.72 | 2,826.2 | — |
| 2 | convoy | 31,936 | 485.71 | 16.5 | 202.06 | 0.0 | 4,315 |
| 2 | interleaved | 37,363 | 464.80 | 16.2 | 275.06 | 0.0 | 3,461 |
| 2 | llama-server | 97,699 | 415.50 | 24.6 | 69.50 | 696.3 | — |
| 2 | ollama | 62,550 | 435.86 | 51.7 | 161.60 | 3,563.5 | — |
| 4 | convoy | 28,711 | 813.81 | 19.4 | 389.51 | 0.0 | 3,198 |
| 4 | interleaved | 28,582 | 924.13 | 18.6 | 497.47 | 0.0 | 2,800 |
| 4 | llama-server | 70,891 | 623.97 | 25.3 | 197.38 | 204.8 | — |
| 4 | ollama | 70,088 | 440.67 | 52.8 | 135.96 | 3,727.4 | — |
| 8 | convoy | 33,821 | 1,477.67 | 25.2 | 436.83 | 0.0 | 2,160 |
| 8 | interleaved | 24,669 | 2,236.16 | 23.6 | 614.02 | 0.0 | 2,196 |
| 8 | llama-server | 101,604 | 629.99 | 26.6 | 125.63 | 0.0 | — |
| 8 | ollama | 58,079 | 1,045.75 | 55.8 | 219.09 | 6,123.5 | — |
| 16 | convoy | 54,146 | 1,360.71 | 36.2 | 148.11 | 0.0 | 1,315 |
| 16 | interleaved | 37,515 | 1,919.90 | 33.5 | 218.96 | 0.0 | 1,866 |
| 16 | llama-server | 144,817 | 834.94 | 29.3 | 44.06 | 409.6 | — |
| 16 | ollama | 73,528 | 1,160.55 | 59.2 | 113.17 | 2,170.9 | — |

* Convoy completed more tasks per hour than interleaved at 14 of 16 concurrency levels. Its p95 was higher at 2 levels.
* Convoy completed more tasks per hour than llama-server at 0 of 16 concurrency levels. Its p95 was higher at 14 levels.
* Convoy completed more tasks per hour than ollama at 0 of 16 concurrency levels. Its p95 was higher at 15 levels.

At 16 agents Convoy issued 1,315 logical fetches and interleaving issued 1,866. The relative change was -29.5%. Throughput changed by +44.3% and p95 by -29.1%.
