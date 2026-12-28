# Cache layout comparison

Both configurations use four slots, a four-expert read limit, zero intentional delay and synchronous execution. Only the placement of weight slices in RAM differs. The run used normal file caching.

Each cell pools four permutations of 24 tasks. Across both scopes all 1,536 responses matched their targets. Device operation counts include other activity on the same SSD. Process bytes and logical expert payloads are separate counters. A dash means that an observation was unavailable or a zero denominator prevented comparison.

## Tensor planes relative to ordinary slots

Median of per-concurrency changes at 8, 16 agents. Matched wins compare completion rates on the same prompt order within each repeat.

| Scope | Destination segments/token | Process B/payload B | Process B/token | Tasks/h | p95 | Matched wins |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| engine | -38.4% | — | — | +4.7% | -6.0% | 4/8 |
| server | -42.0% | — | — | +9.3% | -15.7% | 3/8 |

## Engine

[Complete results](engine.csv)

| Agents | Layout | Tasks/h | p95 ms | Peak MiB | Process B/token | SSD ops/token | B/payload B |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | slots | 171,947 | 156.1 | 14.1 | 0 | 111.48 | 0.000 |
| 1 | planes | 204,110 | 136.7 | 14.2 | 0 | 97.97 | 0.000 |
| 4 | slots | 170,641 | 286.0 | 17.7 | 0 | 111.86 | 0.000 |
| 4 | planes | 182,413 | 226.0 | 17.7 | 0 | 105.93 | 0.000 |
| 8 | slots | 159,197 | 342.8 | 22.3 | 0 | 89.69 | 0.000 |
| 8 | planes | 203,900 | 269.0 | 22.2 | 0 | 79.22 | 0.000 |
| 16 | slots | 307,483 | 300.9 | 31.1 | 0 | 54.55 | 0.000 |
| 16 | planes | 249,965 | 329.5 | 31.1 | 0 | 63.28 | 0.000 |

The plane layout had lower throughput at these agent counts — 16.

## Server

[Complete results](server.csv)

| Agents | Layout | Tasks/h | p95 ms | Peak MiB | Process B/token | SSD ops/token | B/payload B |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | slots | 85,425 | 215.5 | 14.5 | 0 | 208.04 | 0.000 |
| 1 | planes | 67,008 | 203.4 | 14.5 | 0 | 221.97 | 0.000 |
| 4 | slots | 79,293 | 341.8 | 18.2 | 0 | 250.67 | 0.000 |
| 4 | planes | 89,534 | 411.8 | 18.4 | 0 | 219.25 | 0.000 |
| 8 | slots | 95,951 | 680.8 | 22.8 | 0 | 169.15 | 0.000 |
| 8 | planes | 110,373 | 451.3 | 23.0 | 0 | 125.07 | 0.000 |
| 16 | slots | 144,803 | 486.6 | 32.2 | 0 | 123.47 | 0.000 |
| 16 | planes | 149,859 | 497.7 | 32.0 | 0 | 126.16 | 0.000 |

The plane layout had lower throughput at these agent counts — 1.
