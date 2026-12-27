# Cues CPU measurements

3,072 checked responses across 128 timed runs on arm64 Darwin 27.3.0 with 32 GiB RAM. Every response matched its target, prompt length and accepted byte-token count. Cues is a 1.5 MB locally trained memorization fixture. Its weights fit in memory.

The CSV files include every concurrency, pooled p95 to first text, raw trial ranges, the selected settings and physical read counters. Rates divide completed requests by total elapsed time. Latencies use nearest rank on all requests in the cell. Peak memory is the largest trial RSS. This sweep has no Ollama measurements.

**Device-wide I/O includes every process on the physical drive.** The 100 ms pre-run observations in the CSVs measure background traffic. Unrelated reads can overwhelm these short trials. The process byte counter and logical expert fetches answer separate questions. A dash means unavailable or inapplicable.

The two offload arms requested Darwin F_NOCACHE on the model descriptor. Both used two slots, zero intentional wait and synchronous execution. Process disk bytes are charged by the OS. Read operations remain device-wide.

## Engine

[All 32 cells](engine.csv)

The engine consumes a fixed queue of raw generation requests.

| Agents | Implementation | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Logical fetches |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | convoy | 6,949 | 931.83 | 14.0 | 2,127.68 | 854,671.4 | 1,828 |
| 1 | interleaved | 7,811 | 949.31 | 14.0 | 1,854.99 | 854,753.3 | 1,828 |
| 2 | convoy | 9,628 | 1,194.70 | 15.3 | 1,855.53 | 770,805.8 | 1,633 |
| 2 | interleaved | 9,922 | 1,183.75 | 15.3 | 1,722.47 | 771,194.9 | 1,629 |
| 4 | convoy | 13,915 | 1,446.36 | 17.5 | 1,121.78 | 652,984.3 | 1,373 |
| 4 | interleaved | 12,774 | 1,681.35 | 17.6 | 1,149.22 | 682,639.4 | 1,475 |
| 8 | convoy | 16,485 | 2,158.89 | 22.2 | 1,007.35 | 429,117.4 | 925 |
| 8 | interleaved | 14,493 | 3,036.98 | 22.3 | 1,054.05 | 641,126.4 | 1,383 |
| 16 | convoy | 24,233 | 2,774.29 | 30.9 | 575.99 | 293,355.5 | 632 |
| 16 | interleaved | 13,012 | 5,129.01 | 30.7 | 1,062.01 | 618,188.8 | 1,333 |

* Convoy completed more tasks per hour than interleaved at 13 of 16 concurrency levels. Its p95 was higher at 4 levels.

At 16 agents Convoy issued 632 logical fetches and interleaving issued 1,333. The relative change was -52.6%. Throughput changed by +86.2% and p95 by -45.9%.

## Server

[All 32 cells](server.csv)

Streaming HTTP/1.1 runs over inherited, connected local sockets. Timing ends after the client processes the final reply.

| Agents | Implementation | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Logical fetches |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | convoy | 6,080 | 933.29 | 14.3 | 2,656.39 | 855,244.8 | 1,828 |
| 1 | interleaved | 6,191 | 913.69 | 14.4 | 2,482.10 | 729,497.6 | 1,828 |
| 2 | convoy | 8,210 | 1,366.86 | 15.5 | 1,956.67 | 759,889.9 | 1,609 |
| 2 | interleaved | 8,615 | 1,283.22 | 15.8 | 1,890.56 | 516,526.1 | 1,633 |
| 4 | convoy | 9,425 | 2,073.37 | 18.0 | 1,573.37 | 648,110.1 | 1,392 |
| 4 | interleaved | 8,062 | 2,439.43 | 17.9 | 1,916.24 | 684,687.4 | 1,476 |
| 8 | convoy | 11,450 | 3,402.96 | 22.5 | 1,343.38 | 447,610.9 | 966 |
| 8 | interleaved | 8,348 | 4,555.35 | 22.7 | 1,854.54 | 641,433.6 | 1,377 |
| 16 | convoy | 13,495 | 4,624.32 | 31.4 | 1,151.23 | 318,586.9 | 686 |
| 16 | interleaved | 6,878 | 10,480.84 | 31.4 | 2,191.61 | 625,971.2 | 1,351 |

* Convoy completed more tasks per hour than interleaved at 13 of 16 concurrency levels. Its p95 was higher at 3 levels.

At 16 agents Convoy issued 686 logical fetches and interleaving issued 1,351. The relative change was -49.2%. Throughput changed by +96.2% and p95 by -55.9%.
