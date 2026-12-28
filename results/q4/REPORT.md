# Cues CPU measurements

10,752 checked responses across 448 timed runs on arm64 Darwin 27.3.0 with 32 GiB RAM. Every response matched its target, prompt length and accepted byte-token count. Cues is a 511,616-byte locally trained memorization fixture with Q4_0 experts. Its weights fit in memory.

The CSV files include every concurrency, pooled p95 to first text, raw trial ranges, the selected settings and physical read counters. Rates divide completed requests by total elapsed time. Latencies use nearest rank on all requests in the cell. Peak memory is the largest trial RSS. Ollama uses the sampled sum of the Go server and runner, which can miss short peaks and double-count shared pages.

**Device-wide I/O includes every process on the physical drive.** The 100 ms pre-run observations in the CSVs measure background traffic. Unrelated reads can overwhelm these short trials. The process byte counter and logical expert fetches answer separate questions. A dash means unavailable or inapplicable.

Each offload arm used four 6.75 KiB expert slots. Calibration chose settings for each scope separately on eight other prompts at one and eight agents. The benchmark fixes each winner for all 16 concurrency levels. See [the tuning records](tuning.jsonl) and [the protocol](../../docs/benchmark.md).

| Scope | Implementation | Chosen setting |
| --- | --- | --- |
| engine | convoy | `4-100-sync-span` |
| engine | interleaved | `4-0-sync` |
| engine | llama-batch | `1-unified` |
| server | convoy | `4-0-sync-drain` |
| server | interleaved | `4-0-pipe` |
| server | llama-server | `1-unified` |
| server | ollama | `1` |

## Engine

[All 48 cells](engine.csv)

The direct batched engine uses the clean llama.cpp library. Ollama delegates this GGUF to llama.cpp. Its additional HTTP and scheduling work appears in the server measurements.

| Agents | Implementation | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Logical fetches |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | convoy | 17,895 | 724.17 | 14.0 | 655.25 | 4,843.5 | 3,656 |
| 1 | interleaved | 17,234 | 631.65 | 14.0 | 679.27 | 0.0 | 3,656 |
| 1 | llama-batch | 220,939 | 50.55 | 17.7 | 42.94 | 4,137.0 | — |
| 2 | convoy | 17,881 | 865.76 | 15.3 | 619.61 | 1,484.8 | 3,209 |
| 2 | interleaved | 25,573 | 781.18 | 15.3 | 491.84 | 0.0 | 3,341 |
| 2 | llama-batch | 484,161 | 33.17 | 18.0 | 19.79 | 5,335.0 | — |
| 4 | convoy | 33,095 | 848.99 | 17.6 | 334.83 | 1,310.7 | 2,515 |
| 4 | interleaved | 32,110 | 781.48 | 17.8 | 346.73 | 0.0 | 2,865 |
| 4 | llama-batch | 241,286 | 236.53 | 18.5 | 52.55 | 4,997.1 | — |
| 8 | convoy | 45,726 | 1,015.67 | 22.2 | 230.31 | 0.0 | 1,827 |
| 8 | interleaved | 45,247 | 1,098.15 | 22.1 | 227.00 | 0.0 | 2,372 |
| 8 | llama-batch | 386,746 | 688.41 | 19.5 | 29.73 | 5,365.8 | — |
| 16 | convoy | 51,114 | 1,457.48 | 31.5 | 241.09 | 1,310.7 | 1,153 |
| 16 | interleaved | 52,340 | 1,859.69 | 31.2 | 158.61 | 1,146.9 | 1,977 |
| 16 | llama-batch | 1,009,642 | 190.54 | 21.5 | 8.79 | 5,355.5 | — |

* Convoy completed more tasks per hour than interleaved at 9 of 16 concurrency levels. Its p95 was higher at 8 levels.
* Convoy completed more tasks per hour than llama-batch at 0 of 16 concurrency levels. Its p95 was higher at 16 levels.

At 16 agents Convoy issued 1,153 logical fetches and interleaving issued 1,977. The relative change was -41.7%. Throughput changed by -2.3% and p95 by -21.6%.

## Server

[All 64 cells](server.csv)

Streaming HTTP/1.1 runs over inherited, connected local sockets. Timing ends after the client processes the final reply. The Ollama row uses the pinned server handlers with a descriptor transport adapter.

| Agents | Implementation | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Logical fetches |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | convoy | 12,601 | 808.14 | 14.4 | 904.47 | 1,351.7 | 3,656 |
| 1 | interleaved | 8,808 | 944.73 | 14.3 | 1,393.05 | 2,539.5 | 3,656 |
| 1 | llama-server | 20,628 | 531.03 | 23.1 | 505.98 | 1,433.6 | — |
| 1 | ollama | 14,596 | 543.30 | 47.8 | 812.68 | 7,659.5 | — |
| 2 | convoy | 12,578 | 945.55 | 15.7 | 855.14 | 1,474.6 | 3,175 |
| 2 | interleaved | 9,650 | 1,293.77 | 15.7 | 1,178.01 | 1,515.5 | 3,184 |
| 2 | llama-server | 27,152 | 620.17 | 23.4 | 391.69 | 1,310.7 | — |
| 2 | ollama | 21,701 | 750.96 | 49.6 | 494.05 | 6,185.0 | — |
| 4 | convoy | 15,301 | 1,436.60 | 18.0 | 735.14 | 2,754.6 | 2,609 |
| 4 | interleaved | 10,743 | 2,165.56 | 18.0 | 1,021.17 | 942.1 | 2,714 |
| 4 | llama-server | 34,506 | 844.42 | 24.0 | 328.41 | 1,351.7 | — |
| 4 | ollama | 24,023 | 1,237.04 | 51.2 | 459.34 | 6,185.0 | — |
| 8 | convoy | 15,366 | 2,671.81 | 22.9 | 742.57 | 0.0 | 1,961 |
| 8 | interleaved | 9,586 | 4,120.58 | 22.5 | 1,054.27 | 2,549.8 | 2,322 |
| 8 | llama-server | 50,185 | 837.92 | 25.4 | 275.69 | 1,351.7 | — |
| 8 | ollama | 32,665 | 1,587.04 | 53.6 | 367.15 | 7,249.9 | — |
| 16 | convoy | 21,190 | 3,480.28 | 32.1 | 537.25 | 0.0 | 1,352 |
| 16 | interleaved | 10,684 | 6,614.56 | 32.1 | 1,007.57 | 1,720.3 | 2,199 |
| 16 | llama-server | 60,844 | 898.46 | 28.1 | 173.66 | 1,679.4 | — |
| 16 | ollama | 47,362 | 1,681.41 | 56.4 | 263.13 | 5,201.9 | — |

* Convoy completed more tasks per hour than interleaved at 16 of 16 concurrency levels. Its p95 was higher at 0 levels.
* Convoy completed more tasks per hour than llama-server at 0 of 16 concurrency levels. Its p95 was higher at 16 levels.
* Convoy completed more tasks per hour than ollama at 0 of 16 concurrency levels. Its p95 was higher at 16 levels.

At 16 agents Convoy issued 1,352 logical fetches and interleaving issued 2,199. The relative change was -38.5%. Throughput changed by +98.3% and p95 by -47.4%.
