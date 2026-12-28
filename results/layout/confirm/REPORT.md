# Cache layout comparison

Both configurations use four slots, a four-expert read limit, zero intentional delay and synchronous execution. Only the placement of weight slices in RAM differs. The run requested F_NOCACHE.

Each cell pools four permutations of 24 tasks. Across both scopes all 6,144 responses matched their targets. Device operation counts include other activity on the same SSD. Process bytes and logical expert payloads are separate counters. A dash means that an observation was unavailable or a zero denominator prevented comparison.

## Tensor planes relative to ordinary slots

Median of per-concurrency changes at 8, 9, 10, 11, 12, 13, 14, 15, 16 agents. Matched wins compare completion rates on the same prompt order within each repeat.

| Scope | Destination segments/token | Process B/payload B | Process B/token | Tasks/h | p95 | Matched wins |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| engine | -50.4% | -26.4% | -27.0% | +2.6% | +0.7% | 18/36 |
| server | -51.5% | -27.6% | -27.9% | +4.9% | -10.5% | 18/36 |

## Engine

[Complete results](engine.csv)

| Agents | Layout | Tasks/h | p95 ms | Peak MiB | Process B/token | SSD ops/token | B/payload B |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | slots | 26,849 | 364.3 | 14.1 | 862,956 | 500.27 | 1.921 |
| 1 | planes | 28,110 | 418.9 | 14.1 | 766,362 | 478.90 | 1.706 |
| 4 | slots | 54,445 | 625.4 | 17.7 | 565,903 | 205.30 | 1.919 |
| 4 | planes | 66,810 | 443.2 | 17.8 | 466,289 | 185.45 | 1.593 |
| 8 | slots | 69,505 | 1,781.7 | 22.4 | 384,123 | 214.73 | 1.921 |
| 8 | planes | 92,630 | 644.8 | 22.5 | 276,562 | 143.79 | 1.477 |
| 16 | slots | 112,290 | 681.8 | 31.2 | 237,076 | 114.43 | 1.918 |
| 16 | planes | 96,913 | 813.8 | 31.1 | 173,179 | 122.52 | 1.409 |

The plane layout had lower throughput at these agent counts — 2, 5, 9, 14, 16.

## Server

[Complete results](server.csv)

| Agents | Layout | Tasks/h | p95 ms | Peak MiB | Process B/token | SSD ops/token | B/payload B |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | slots | 24,136 | 372.5 | 14.5 | 862,945 | 581.13 | 1.921 |
| 1 | planes | 24,324 | 355.0 | 14.5 | 766,362 | 607.87 | 1.706 |
| 4 | slots | 41,600 | 873.2 | 18.2 | 577,495 | 301.75 | 1.920 |
| 4 | planes | 39,377 | 753.9 | 18.2 | 479,355 | 277.40 | 1.615 |
| 8 | slots | 59,638 | 679.1 | 22.9 | 379,740 | 223.26 | 1.918 |
| 8 | planes | 75,051 | 661.0 | 22.8 | 285,901 | 183.64 | 1.450 |
| 16 | slots | 74,551 | 1,008.0 | 32.3 | 252,518 | 167.91 | 1.921 |
| 16 | planes | 80,636 | 1,080.0 | 32.0 | 169,533 | 176.48 | 1.354 |

The plane layout had lower throughput at these agent counts — 2, 4, 5, 6, 13, 14, 15.
