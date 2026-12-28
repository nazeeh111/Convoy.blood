# Which pending request should run next?

Only the choice of owner changes. Both arms serve the same Cues prompts with four tensor-plane slots, four-key reads, synchronous compute, eviction assistance and zero intentional wait. Sweep makes a row urgent after 32 turns. The model descriptor requested F_NOCACHE.

All 6,144 responses matched the targets. Each cell pools four matched permutations. Device operations cover the whole SSD. A dash means an unavailable observation or a comparison with a zero denominator. See [the policy and protocol](../../../docs/sweep.md).

## Sweep relative to cyclic order

Median relative change over the tested counts of at least eight agents. Faster pairs use matching task order and concurrency.

| Scope | Expert loads | Calls/token | Process B/token | Tasks/h | p95 | Faster pairs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| engine | -12.9% | -17.9% | -13.4% | -5.0% | +8.5% | 15/36 |
| server | -12.3% | -18.2% | -14.5% | +8.9% | +1.1% | 19/36 |

## Engine

[All observations by concurrency](engine.csv)

| Agents | Order | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Loads | Max gap |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | cyclic | 14,816 | 565.2 | 14.2 | 847.77 | 766,362 | 3,656 | 1 |
| 1 | sweep | 16,037 | 463.6 | 14.2 | 858.82 | 766,362 | 3,656 | 1 |
| 4 | cyclic | 29,585 | 1,049.6 | 17.7 | 446.90 | 519,137 | 2,577 | 4 |
| 4 | sweep | 46,580 | 789.6 | 18.0 | 242.56 | 479,775 | 2,447 | 9 |
| 8 | cyclic | 141,897 | 499.7 | 22.6 | 89.42 | 336,609 | 1,792 | 7 |
| 8 | sweep | 84,194 | 683.6 | 22.5 | 129.41 | 260,547 | 1,465 | 13 |
| 12 | cyclic | 120,193 | 1,122.4 | 27.3 | 84.61 | 225,567 | 1,268 | 9 |
| 12 | sweep | 97,418 | 846.3 | 27.3 | 124.49 | 211,640 | 1,215 | 11 |
| 16 | cyclic | 88,280 | 1,125.5 | 31.2 | 148.54 | 197,714 | 1,143 | 10 |
| 16 | sweep | 77,898 | 1,303.1 | 31.8 | 163.95 | 169,421 | 996 | 8 |

Throughput fell at 9 of 16 concurrency levels (2, 3, 5, 6, 8, 12, 13, 15, 16).

p95 rose at 11 of 16 concurrency levels (2, 3, 5, 6, 8, 9, 10, 13, 14, 15, 16).

The number of expert loads rose at 0 of 16 concurrency levels.

## Server

[All observations by concurrency](server.csv)

| Agents | Order | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Loads | Max gap |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | cyclic | 10,874 | 772.5 | 14.5 | 1,103.85 | 766,362 | 3,656 | 1 |
| 1 | sweep | 11,913 | 727.2 | 14.6 | 1,020.39 | 766,382 | 3,656 | 1 |
| 4 | cyclic | 17,319 | 1,518.7 | 18.2 | 619.90 | 486,492 | 2,458 | 4 |
| 4 | sweep | 19,421 | 1,313.0 | 18.3 | 679.04 | 454,451 | 2,380 | 9 |
| 8 | cyclic | 28,507 | 1,659.5 | 23.1 | 481.69 | 307,988 | 1,695 | 7 |
| 8 | sweep | 31,040 | 1,617.5 | 23.2 | 392.83 | 266,127 | 1,487 | 10 |
| 12 | cyclic | 38,735 | 2,235.2 | 27.7 | 257.80 | 228,157 | 1,302 | 10 |
| 12 | sweep | 39,358 | 2,503.5 | 27.7 | 264.00 | 194,980 | 1,163 | 8 |
| 16 | cyclic | 27,209 | 3,623.2 | 32.4 | 476.39 | 206,295 | 1,172 | 10 |
| 16 | sweep | 32,351 | 2,747.8 | 32.2 | 397.01 | 173,261 | 1,017 | 12 |

Throughput fell at 4 of 16 concurrency levels (2, 6, 10, 15).

p95 rose at 7 of 16 concurrency levels (2, 6, 9, 10, 12, 14, 15).

The number of expert loads rose at 0 of 16 concurrency levels.
