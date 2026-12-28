# Which pending request should run next?

Only the choice of owner changes. Both arms serve the same Cues prompts with four tensor-plane slots, four-key reads, synchronous compute, eviction assistance and zero intentional wait. Sweep makes a row urgent after 32 turns. File caching was ordinary.

All 1,920 responses matched the targets. Each cell pools four matched permutations. Device operations cover the whole SSD. A dash means an unavailable observation or a comparison with a zero denominator. See [the policy and protocol](../../../docs/sweep.md).

## Sweep relative to cyclic order

Median relative change over the tested counts of at least eight agents. Faster pairs use matching task order and concurrency.

| Scope | Expert loads | Calls/token | Process B/token | Tasks/h | p95 | Faster pairs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| engine | -9.9% | -14.2% | — | +2.2% | +13.1% | 7/12 |
| server | -14.4% | -22.3% | — | +7.4% | -16.2% | 7/12 |

## Engine

[All observations by concurrency](engine.csv)

| Agents | Order | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Loads | Max gap |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | cyclic | 42,193 | 461.4 | 14.2 | 276.14 | 61 | 3,656 | 1 |
| 1 | sweep | 26,190 | 522.7 | 14.2 | 496.85 | 0 | 3,656 | 1 |
| 4 | cyclic | 51,245 | 763.6 | 17.9 | 246.43 | 0 | 2,650 | 4 |
| 4 | sweep | 58,564 | 661.5 | 17.9 | 193.35 | 10 | 2,462 | 9 |
| 8 | cyclic | 70,377 | 787.6 | 22.2 | 157.37 | 0 | 2,061 | 7 |
| 8 | sweep | 54,194 | 931.5 | 22.6 | 217.75 | 10 | 1,678 | 14 |
| 12 | cyclic | 64,226 | 1,187.5 | 26.8 | 226.76 | 10 | 1,531 | 10 |
| 12 | sweep | 65,642 | 1,069.3 | 26.8 | 174.01 | 0 | 1,380 | 10 |
| 16 | cyclic | 63,958 | 1,038.3 | 31.8 | 265.60 | 0 | 1,260 | 9 |
| 16 | sweep | 77,406 | 1,174.3 | 31.8 | 223.17 | 0 | 1,221 | 11 |

Throughput fell at 2 of 5 concurrency levels (1, 8).

p95 rose at 3 of 5 concurrency levels (1, 8, 16).

The number of expert loads rose at 0 of 5 concurrency levels.

## Server

[All observations by concurrency](server.csv)

| Agents | Order | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Loads | Max gap |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | cyclic | 20,375 | 638.0 | 14.5 | 597.20 | 10 | 3,656 | 1 |
| 1 | sweep | 20,225 | 590.1 | 14.5 | 613.90 | 0 | 3,656 | 1 |
| 4 | cyclic | 17,423 | 1,282.4 | 18.2 | 597.13 | 0 | 2,583 | 4 |
| 4 | sweep | 17,823 | 1,307.1 | 18.2 | 730.73 | 10 | 2,410 | 9 |
| 8 | cyclic | 23,613 | 1,750.9 | 23.0 | 516.73 | 0 | 1,964 | 8 |
| 8 | sweep | 26,621 | 1,468.0 | 22.8 | 456.13 | 0 | 1,682 | 19 |
| 12 | cyclic | 28,727 | 2,120.2 | 27.8 | 466.15 | 51 | 1,435 | 9 |
| 12 | sweep | 26,581 | 2,213.9 | 27.5 | 525.47 | 10 | 1,310 | 12 |
| 16 | cyclic | 30,652 | 3,034.3 | 31.9 | 465.10 | 0 | 1,279 | 10 |
| 16 | sweep | 32,916 | 2,233.3 | 31.9 | 509.96 | 10 | 1,043 | 10 |

Throughput fell at 2 of 5 concurrency levels (1, 12).

p95 rose at 2 of 5 concurrency levels (4, 12).

The number of expert loads rose at 0 of 5 concurrency levels.
