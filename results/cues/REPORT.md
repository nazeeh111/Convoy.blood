# Cues CPU measurements

4,608 checked responses across 192 timed runs on arm64 Darwin 27.3.0 with 32 GiB RAM. Every response matched its target, prompt length and accepted byte-token count. Cues is a 1.5 MB locally trained memorization fixture. Its weights fit in memory.

The CSV files include every concurrency, pooled p95 to first text, raw trial ranges, the selected settings and physical read counters. Rates divide completed requests by total elapsed time. Latencies use nearest rank on all requests in the cell. Peak memory is the largest trial RSS. This sweep has no Ollama measurements.

**Device-wide I/O includes every process on the physical drive.** The 100 ms pre-run observations in the CSVs measure background traffic. Unrelated reads can overwhelm these short trials. The process byte counter and logical expert fetches answer separate questions. A dash means unavailable or inapplicable.

## Engine

[All 48 cells](engine.csv)

The direct batched engine uses the clean llama.cpp library.

| Agents | Implementation | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Logical fetches |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | convoy | 12,473 | 580.50 | 14.0 | 1,143.62 | 0.0 | 1,828 |
| 1 | interleaved | 17,114 | 759.54 | 14.0 | 867.95 | 0.0 | 1,828 |
| 1 | llama-batch | 180,151 | 121.08 | 18.4 | 65.25 | 2,457.6 | — |
| 2 | convoy | 16,643 | 814.96 | 15.2 | 852.82 | 41.0 | 1,615 |
| 2 | interleaved | 16,497 | 758.82 | 15.1 | 801.68 | 2,232.3 | 1,708 |
| 2 | llama-batch | 115,511 | 374.02 | 18.7 | 127.17 | 5,161.0 | — |
| 4 | convoy | 27,764 | 830.49 | 17.4 | 445.39 | 266.2 | 1,435 |
| 4 | interleaved | 24,460 | 1,154.67 | 17.5 | 595.13 | 20.5 | 1,548 |
| 4 | llama-batch | 368,513 | 61.07 | 18.9 | 48.81 | 4,096.0 | — |
| 8 | convoy | 42,399 | 989.79 | 22.2 | 444.44 | 0.0 | 1,064 |
| 8 | interleaved | 49,027 | 922.44 | 22.3 | 272.80 | 163.8 | 1,373 |
| 8 | llama-batch | 106,907 | 732.12 | 20.2 | 148.33 | 4,833.3 | — |
| 16 | convoy | 57,987 | 1,119.99 | 30.6 | 325.02 | 20.5 | 736 |
| 16 | interleaved | 81,445 | 756.16 | 30.9 | 212.56 | 20.5 | 1,206 |
| 16 | llama-batch | 141,131 | 1,161.24 | 22.1 | 125.95 | 4,198.4 | — |

* Convoy completed more tasks per hour than interleaved at 6 of 16 concurrency levels. Its p95 was higher at 9 levels.
* Convoy completed more tasks per hour than llama-batch at 0 of 16 concurrency levels. Its p95 was higher at 15 levels.

At 16 agents Convoy issued 736 logical fetches and interleaving issued 1,206. The relative change was -39.0%. Throughput changed by -28.8% and p95 by +48.1%.

## Server

[All 48 cells](server.csv)

Streaming HTTP/1.1 runs over inherited, connected local sockets. Timing ends after the client processes the final reply.

| Agents | Implementation | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Logical fetches |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | convoy | 8,355 | 947.06 | 14.1 | 2,007.33 | 41.0 | 1,828 |
| 1 | interleaved | 8,767 | 683.29 | 14.2 | 1,581.20 | 0.0 | 1,828 |
| 1 | llama-server | 14,289 | 525.97 | 23.6 | 1,055.68 | 2,949.1 | — |
| 2 | convoy | 10,321 | 1,176.86 | 15.4 | 1,345.29 | 0.0 | 1,645 |
| 2 | interleaved | 12,431 | 884.79 | 15.5 | 1,127.55 | 1,638.4 | 1,682 |
| 2 | llama-server | 17,691 | 714.31 | 23.5 | 889.20 | 1,720.3 | — |
| 4 | convoy | 14,906 | 1,613.31 | 17.9 | 985.12 | 20.5 | 1,442 |
| 4 | interleaved | 15,810 | 1,621.97 | 17.8 | 882.43 | 0.0 | 1,527 |
| 4 | llama-server | 21,932 | 936.50 | 24.5 | 720.61 | 2,785.3 | — |
| 8 | convoy | 21,387 | 1,841.45 | 22.8 | 799.69 | 0.0 | 1,007 |
| 8 | interleaved | 22,128 | 1,930.65 | 22.3 | 685.18 | 0.0 | 1,364 |
| 8 | llama-server | 40,270 | 1,050.76 | 25.5 | 339.37 | 3,194.9 | — |
| 16 | convoy | 24,157 | 2,886.00 | 31.8 | 632.96 | 0.0 | 776 |
| 16 | interleaved | 21,383 | 3,403.50 | 31.9 | 760.77 | 0.0 | 1,326 |
| 16 | llama-server | 65,285 | 1,134.06 | 28.5 | 250.06 | 1,310.7 | — |

* Convoy completed more tasks per hour than interleaved at 7 of 16 concurrency levels. Its p95 was higher at 6 levels.
* Convoy completed more tasks per hour than llama-server at 0 of 16 concurrency levels. Its p95 was higher at 16 levels.

At 16 agents Convoy issued 776 logical fetches and interleaving issued 1,326. The relative change was -41.5%. Throughput changed by +13.0% and p95 by -15.2%.
