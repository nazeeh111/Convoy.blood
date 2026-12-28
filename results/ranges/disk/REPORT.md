# Read ranges with F_NOCACHE

512 timed runs, 12,288 exact completions and 51,200 accepted tokens. All policies use four expert slots, zero intentional wait and synchronous computation. Each point pools four matched runs. See the [design](../../../docs/range-experiment.md), [raw observations](trials.jsonl) and [artifact digests](manifest.json).

Share consumes one key for all waiting requests. Drain also finishes pending work on a resident entry before evicting it. Span4 adds reads of up to four adjacent selected IDs. One call means one positional read into the cache. Process bytes are OS disk accounting. SSD operations measure the entire device and include other work.

## Changes at higher concurrency

Median of per-concurrency changes over 8, 9, 10, 11, 12, 13, 14, 15, 16 agents. A negative change means fewer calls, fewer process bytes or lower latency. A positive rate change means more completed tasks per hour.

| Scope | Comparison | Calls/token | Process B/token | Tasks/h | p95 | Faster matched runs |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| engine | Drain vs Share | -11.5% | -11.2% | +9.2% | -15.6% | 25/36 |
| engine | Span4 vs Drain | -60.3% | -9.5% | +38.4% | -13.5% | — |
| engine | Span4 vs Share | -66.2% | -18.2% | +45.6% | -27.3% | 32/36 |
| engine | Span4 vs Interleaved | -78.1% | -49.4% | +131.2% | -48.5% | — |
| server | Drain vs Share | -11.4% | -12.6% | -0.2% | +0.5% | 17/36 |
| server | Span4 vs Drain | -61.3% | -8.9% | +49.6% | -31.3% | — |
| server | Span4 vs Share | -65.9% | -19.6% | +60.6% | -40.7% | 34/36 |
| server | Span4 vs Interleaved | -78.4% | -46.6% | +128.1% | -58.4% | — |

Span4 met the preselected thresholds against Share for this workload. The threshold is a deployment heuristic for the fixture. Four repeats do not establish a population effect or a speedup on a larger model.

## Engine

[All measurements for this scope](engine.csv)

| Agents | Policy | Tasks/h | p95 ms | Peak MiB | Calls/token | Process B/token | SSD ops/token |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | Interleaved | 12,206 | 503.8 | 14.2 | 27.42 | 857,999 | 1,467.43 |
| 1 | Share | 11,150 | 464.2 | 14.2 | 27.42 | 857,999 | 1,701.76 |
| 1 | Drain | 10,464 | 610.2 | 14.2 | 27.42 | 858,327 | 1,693.03 |
| 1 | Span4 | 12,642 | 467.7 | 14.2 | 20.82 | 857,999 | 1,471.22 |
| 4 | Interleaved | 22,261 | 1,126.5 | 17.9 | 19.82 | 619,971 | 866.87 |
| 4 | Share | 22,757 | 954.1 | 17.9 | 18.85 | 589,087 | 763.13 |
| 4 | Drain | 23,175 | 982.9 | 17.8 | 17.61 | 550,758 | 740.57 |
| 4 | Span4 | 26,973 | 810.5 | 17.9 | 10.39 | 547,922 | 778.34 |
| 8 | Interleaved | 22,434 | 2,182.2 | 22.4 | 17.62 | 551,291 | 971.42 |
| 8 | Share | 25,613 | 1,598.3 | 22.3 | 14.14 | 441,948 | 795.80 |
| 8 | Drain | 13,329 | 3,495.8 | 22.4 | 12.51 | 474,696 | 1,328.69 |
| 8 | Span4 | 31,998 | 1,418.0 | 22.3 | 5.82 | 384,020 | 568.64 |
| 16 | Interleaved | 23,008 | 3,132.0 | 30.9 | 16.49 | 514,427 | 811.62 |
| 16 | Share | 32,531 | 2,621.6 | 31.0 | 9.33 | 290,611 | 532.45 |
| 16 | Drain | 45,343 | 1,664.7 | 31.0 | 8.30 | 258,785 | 421.72 |
| 16 | Span4 | 47,250 | 1,681.6 | 31.1 | 3.13 | 230,318 | 370.91 |

* No measured point had lower throughput with Span4 than with Share.
* Span4 had higher p95 than Share at 1, 3 agents.

## Server

[All measurements for this scope](server.csv)

| Agents | Policy | Tasks/h | p95 ms | Peak MiB | Calls/token | Process B/token | SSD ops/token |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | Interleaved | 9,881 | 649.9 | 14.5 | 27.42 | 857,999 | 1,731.32 |
| 1 | Share | 9,560 | 662.9 | 14.5 | 27.42 | 858,081 | 1,804.55 |
| 1 | Drain | 10,016 | 572.1 | 14.6 | 27.42 | 856,433 | 2,081.32 |
| 1 | Span4 | 10,084 | 690.1 | 14.5 | 20.82 | 862,484 | 1,730.13 |
| 4 | Interleaved | 16,432 | 1,426.8 | 18.2 | 19.65 | 614,492 | 984.27 |
| 4 | Share | 19,042 | 1,295.8 | 18.3 | 19.18 | 600,115 | 1,009.98 |
| 4 | Drain | 18,600 | 1,266.1 | 18.3 | 17.39 | 544,410 | 975.79 |
| 4 | Span4 | 18,666 | 1,074.9 | 18.3 | 10.70 | 553,585 | 873.60 |
| 8 | Interleaved | 14,680 | 3,243.2 | 22.8 | 17.45 | 559,452 | 1,304.35 |
| 8 | Share | 16,089 | 4,097.4 | 23.0 | 14.05 | 462,664 | 1,078.11 |
| 8 | Drain | 20,818 | 2,000.2 | 22.9 | 12.62 | 394,486 | 931.78 |
| 8 | Span4 | 25,245 | 1,754.4 | 23.2 | 5.89 | 393,042 | 701.20 |
| 16 | Interleaved | 15,579 | 4,834.0 | 32.0 | 16.61 | 518,840 | 1,062.99 |
| 16 | Share | 26,025 | 2,965.6 | 32.3 | 9.28 | 289,751 | 729.11 |
| 16 | Drain | 25,968 | 2,979.1 | 32.1 | 8.09 | 252,518 | 754.90 |
| 16 | Span4 | 44,978 | 1,583.9 | 32.5 | 3.13 | 228,024 | 428.32 |

* Span4 had lower throughput than Share at 4 agents.
* Span4 had higher p95 than Share at 1, 2, 14 agents.
