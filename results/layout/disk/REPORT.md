# Cache layout comparison

Both configurations use four slots, a four-expert read limit, zero intentional delay and synchronous execution. Only the placement of weight slices in RAM differs. The run requested F_NOCACHE.

Each cell pools four permutations of 24 tasks. Across both scopes all 6,144 responses matched their targets. Device operation counts include other activity on the same SSD. Process bytes and logical expert payloads are separate counters. A dash means that an observation was unavailable or a zero denominator prevented comparison.

## Tensor planes relative to ordinary slots

Median of per-concurrency changes at 8, 9, 10, 11, 12, 13, 14, 15, 16 agents. Matched wins compare completion rates on the same prompt order within each repeat.

| Scope | Destination segments/token | Process B/payload B | Process B/token | Tasks/h | p95 | Matched wins |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| engine | -48.1% | -26.3% | -22.3% | +57.2% | -36.7% | 24/36 |
| server | -51.9% | -27.7% | -28.4% | +19.5% | -22.7% | 22/36 |

## Engine

[Complete results](engine.csv)

| Agents | Layout | Tasks/h | p95 ms | Peak MiB | Process B/token | SSD ops/token | B/payload B |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | slots | 117,341 | 134.3 | 14.2 | 647,209 | 121.12 | 1.441 |
| 1 | planes | 124,701 | 99.8 | 14.2 | 575,078 | 90.74 | 1.280 |
| 4 | slots | 78,607 | 517.9 | 17.8 | 557,588 | 278.97 | 1.919 |
| 4 | planes | 83,179 | 593.6 | 17.9 | 449,126 | 302.43 | 1.574 |
| 8 | slots | 121,650 | 661.5 | 22.4 | 385,024 | 190.76 | 1.919 |
| 8 | planes | 123,322 | 699.6 | 22.3 | 277,791 | 133.43 | 1.473 |
| 16 | slots | 108,513 | 1,367.7 | 31.4 | 228,106 | 160.38 | 1.920 |
| 16 | planes | 126,080 | 1,372.8 | 31.1 | 182,764 | 107.35 | 1.403 |

The plane layout had lower throughput at these agent counts — 2, 10.

## Server

[Complete results](server.csv)

| Agents | Layout | Tasks/h | p95 ms | Peak MiB | Process B/token | SSD ops/token | B/payload B |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | slots | 82,150 | 174.4 | 14.5 | 647,209 | 161.70 | 1.441 |
| 1 | planes | 85,169 | 133.9 | 14.6 | 575,539 | 165.75 | 1.281 |
| 4 | slots | 52,170 | 877.2 | 18.3 | 574,464 | 378.74 | 1.921 |
| 4 | planes | 53,439 | 772.1 | 18.4 | 480,993 | 341.78 | 1.611 |
| 8 | slots | 88,221 | 1,087.2 | 22.9 | 373,309 | 203.89 | 1.919 |
| 8 | planes | 105,417 | 556.3 | 23.1 | 299,991 | 217.02 | 1.477 |
| 16 | slots | 90,220 | 1,372.3 | 32.3 | 234,414 | 212.75 | 1.923 |
| 16 | planes | 119,937 | 1,060.2 | 32.0 | 180,920 | 178.17 | 1.380 |

The plane layout had lower throughput at these agent counts — 2, 5, 9.
