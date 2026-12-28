# Read ranges with normal file caching

128 timed runs, 3,072 exact completions and 12,800 accepted tokens. All policies use four expert slots, zero intentional wait and synchronous computation. Each point pools four matched runs. See the [design](../../../docs/range-experiment.md), [raw observations](trials.jsonl) and [artifact digests](manifest.json).

Share consumes one key for all waiting requests. Drain also finishes pending work on a resident entry before evicting it. Span4 adds reads of up to four adjacent selected IDs. One call means one positional read into the cache. Process bytes are OS disk accounting. SSD operations measure the entire device and include other work.

## Changes at higher concurrency

Median of per-concurrency changes over 8, 16 agents. A negative change means fewer calls, fewer process bytes or lower latency. A positive rate change means more completed tasks per hour.

| Scope | Comparison | Calls/token | Process B/token | Tasks/h | p95 | Faster matched runs |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| engine | Drain vs Share | -12.9% | — | -3.8% | +44.0% | 4/8 |
| engine | Span4 vs Drain | -50.7% | — | -11.5% | +21.6% | — |
| engine | Span4 vs Share | -57.1% | — | -15.3% | +49.8% | 4/8 |
| engine | Span4 vs Interleaved | -63.2% | — | +12.3% | +11.6% | — |
| server | Drain vs Share | -5.6% | — | +7.4% | +1.8% | 6/8 |
| server | Span4 vs Drain | -51.8% | — | +18.0% | -23.5% | — |
| server | Span4 vs Share | -54.7% | — | +25.7% | -26.5% | 7/8 |
| server | Span4 vs Interleaved | -64.6% | — | +39.2% | -40.2% | — |

## Engine

[All measurements for this scope](engine.csv)

| Agents | Policy | Tasks/h | p95 ms | Peak MiB | Calls/token | Process B/token | SSD ops/token |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | Interleaved | 71,596 | 266.2 | 14.3 | 27.42 | 0 | 231.23 |
| 1 | Share | 68,592 | 314.9 | 14.3 | 27.42 | 0 | 267.75 |
| 1 | Drain | 58,850 | 340.8 | 14.3 | 27.42 | 0 | 395.03 |
| 1 | Span4 | 84,082 | 195.2 | 14.3 | 20.82 | 0 | 150.11 |
| 4 | Interleaved | 104,304 | 356.4 | 17.9 | 20.33 | 0 | 199.23 |
| 4 | Share | 90,267 | 590.6 | 17.9 | 20.15 | 0 | 229.04 |
| 4 | Drain | 61,937 | 632.8 | 18.0 | 19.57 | 0 | 315.69 |
| 4 | Span4 | 77,553 | 449.6 | 17.9 | 13.43 | 0 | 239.63 |
| 8 | Interleaved | 75,460 | 809.4 | 22.5 | 18.05 | 0 | 342.32 |
| 8 | Share | 115,566 | 585.4 | 22.7 | 16.90 | 10 | 132.96 |
| 8 | Drain | 118,546 | 538.9 | 22.6 | 14.75 | 0 | 153.62 |
| 8 | Span4 | 96,144 | 918.7 | 22.7 | 7.40 | 0 | 137.31 |
| 16 | Interleaved | 123,900 | 730.1 | 31.5 | 14.86 | 0 | 138.25 |
| 16 | Share | 139,661 | 561.6 | 31.4 | 11.51 | 0 | 114.98 |
| 16 | Drain | 125,560 | 1,100.5 | 31.7 | 10.01 | 0 | 196.59 |
| 16 | Span4 | 120,511 | 801.6 | 31.7 | 4.84 | 0 | 170.57 |

* Span4 had lower throughput than Share at 4, 8, 16 agents.
* Span4 had higher p95 than Share at 8, 16 agents.

## Server

[All measurements for this scope](server.csv)

| Agents | Policy | Tasks/h | p95 ms | Peak MiB | Calls/token | Process B/token | SSD ops/token |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | Interleaved | 39,728 | 323.8 | 14.6 | 27.42 | 0 | 511.60 |
| 1 | Share | 36,189 | 373.7 | 14.6 | 27.42 | 0 | 528.93 |
| 1 | Drain | 28,464 | 389.2 | 14.6 | 27.42 | 0 | 694.13 |
| 1 | Span4 | 43,236 | 377.5 | 14.6 | 20.82 | 0 | 434.91 |
| 4 | Interleaved | 41,430 | 719.7 | 18.3 | 20.30 | 0 | 485.03 |
| 4 | Share | 41,411 | 662.1 | 18.3 | 19.21 | 0 | 404.44 |
| 4 | Drain | 48,241 | 559.7 | 18.3 | 19.00 | 0 | 369.90 |
| 4 | Span4 | 44,717 | 604.7 | 18.4 | 12.20 | 0 | 392.56 |
| 8 | Interleaved | 38,534 | 1,221.4 | 23.2 | 17.50 | 0 | 549.62 |
| 8 | Share | 44,649 | 1,100.1 | 23.2 | 15.97 | 10 | 346.28 |
| 8 | Drain | 50,740 | 860.6 | 22.9 | 14.41 | 0 | 347.70 |
| 8 | Span4 | 51,367 | 819.6 | 23.2 | 7.60 | 0 | 316.28 |
| 16 | Interleaved | 54,725 | 1,631.1 | 32.2 | 15.68 | 0 | 268.48 |
| 16 | Share | 58,210 | 1,184.7 | 32.5 | 10.01 | 0 | 325.17 |
| 16 | Drain | 58,940 | 1,484.9 | 32.3 | 9.86 | 0 | 273.09 |
| 16 | Span4 | 79,398 | 857.8 | 32.6 | 4.30 | 0 | 245.74 |

* No measured point had lower throughput with Span4 than with Share.
* Span4 had higher p95 than Share at 1 agents.
