# Mixed expert reads in one running server

**Fixed scheduling remains the default.** 144 timed trials completed 6,912 replies. No swap-free hard RAM limit was verified. This comparison alone cannot establish a gain on an out-of-core pretrained model.

Checkpoint SHA-256 `0345eb478bc94ddf6848799b1d8b26682a12f676cad2e50a6b37ff3d0efdc9a4` (1,525,408 bytes). Each trial used 4 slots, planes layout, synchronous compute, batch 32, context 256, up to 6 generated tokens and the same 4 matched blocks. Cache method `F_NOCACHE`. The workload includes both raw prompts and rendered chat. Each timing row has to match the separately audited output text, token counts, prompt lengths, end reasons and total selected rank count.

The HTTP test keeps the same process alive for A, B, A, B. When one group fills all 16 lanes, A and B contain the same ordered tasks. The first half requests reduced caching when supported. The second half uses ordinary caching. Each wave ends at the last completed client response. The direct engine processes the same ordered task list as one inbox under ordinary caching. Its request clock starts at admission. The two scopes have different clocks.

Device operations include all concurrent traffic on the measured drive. A process read byte is an OS accounting unit. An expert load is a logical weight transfer. None measures the others. No result here attributes the drive's physical reads to one process. A dash indicates missing data.

[Interactive matched requests](index.html) · [Server CSV](server.csv) · [Engine CSV](engine.csv) · [Fixed winners](effects.csv) · [All HTTP waves](waves.csv) · [Matched requests](pairs.csv)

Task, block, wave and position numbers start at one. A wave in the engine table marks the original submission group in its one inbox. The source column identifies the HTTP input. Positive extra_ns means the adaptive request took longer than the same task with the fastest fixed configuration. Timing alone cannot identify the cause.

## Streaming HTTP at 8 lanes

| Width / grace in μs | Tasks/h | p95 ms | p99 ms | Slowest ms | Peak RSS MiB | Device reads/token | Expert loads/token | Batches/token |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 / 0 | 15,943 | 3,892.7 | 4,344.1 | 4,441.2 | 24.2 | 774.48 | 3.16 | 3.16 |
| 1 / 100 | 19,361 | 2,182.4 | 2,474.1 | 2,544.7 | 24.3 | 618.15 | 3.00 | 3.00 |
| 2 / 0 | 23,543 | 1,853.7 | 1,985.2 | 2,079.4 | 25.0 | 537.65 | 2.80 | 1.89 |
| 2 / 100 | 22,587 | 1,916.5 | 1,983.0 | 1,983.5 | 24.5 | 561.85 | 2.82 | 1.88 |
| 3 / 0 | 26,008 | 1,772.8 | 2,335.5 | 2,402.9 | 24.8 | 510.08 | 2.78 | 1.59 |
| 3 / 100 | 23,552 | 1,439.8 | 1,452.8 | 1,517.9 | 24.7 | 491.73 | 2.83 | 1.60 |
| 4 / 0 | 26,571 | 1,484.7 | 1,571.0 | 1,575.3 | 25.5 | 424.29 | 2.81 | 1.54 |
| 4 / 100 | 22,818 | 1,684.4 | 1,688.5 | 1,689.8 | 24.7 | 546.99 | 2.98 | 1.53 |
| **Adaptive** | 20,969 | 1,955.9 | 2,340.6 | 2,341.1 | 25.1 | 608.90 | 2.90 | 1.77 |

### Compared with the best fixed value for each measure

Positive numbers favor feedback. Each omission removes the same block for every arm, then selects the best fixed setting again.

| Measure | Winning fixed width / grace | Adaptive advantage | Range after dropping one block |
| --- | --- | ---: | ---: |
| Throughput | 4 / 0 | -21.1% | -29.7% to -19.8% |
| p95 | 3 / 100 | -35.8% | -70.6% to -14.1% |
| p99 | 3 / 100 | -61.1% | -81.9% to -24.9% |
| Slowest | 3 / 100 | -54.2% | -81.9% to -24.9% |

Against the throughput winner, 84 of 128 matched requests were slower. The p95 of individual latency ratios was 1.84× and the largest ratio was 2.80×. A small denominator can make an individual ratio large. The slowest absolute completion appears in the table.

Slowest adaptive request was task 5 in block 2, wave 3. It took 2,341.09 ms versus 971.44 ms with fixed-4-0. The largest added delay was 1,369.66 ms for task 5 in block 2, wave 3.

### Did the server react to the change?

Process read bytes in the first half were at least twice those in the second half in 36 of 36 trials. The adaptive width moved in both directions in 4 of 4 blocks. 0 of 4 blocks passed the full transition check. That requires grouped reads during early stalls, a later fast window, a final width of one and no wait calls in the final wave.

| Block | Wave | Process read MiB | Read batches | Groups | Final width | Wait calls | Wait ms | Slowest ms |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1 A | 10.89 | 78 | 39 | 4 | 3 | 4.17 | 1608.2 |
| 1 | 2 B | 6.78 | 52 | 25 | 4 | 0 | 0.00 | 731.2 |
| 1 | 3 A | 1.08 | 87 | 35 | 4 | 0 | 0.00 | 709.5 |
| 1 | 4 B | 0.00 | 111 | 39 | 2 | 2 | 1.10 | 1408.3 |
| 2 | 1 A | 9.30 | 66 | 38 | 4 | 4 | 10.02 | 1638.4 |
| 2 | 2 B | 6.42 | 52 | 22 | 4 | 1 | 0.27 | 1311.1 |
| 2 | 3 A | 1.03 | 100 | 42 | 4 | 0 | 0.00 | 2341.1 |
| 2 | 4 B | 0.00 | 140 | 12 | 4 | 0 | 0.00 | 910.2 |
| 3 | 1 A | 9.93 | 82 | 41 | 4 | 2 | 8.82 | 1389.0 |
| 3 | 2 B | 7.70 | 69 | 35 | 4 | 1 | 3.55 | 1645.7 |
| 3 | 3 A | 0.92 | 94 | 54 | 4 | 0 | 0.00 | 1896.4 |
| 3 | 4 B | 0.00 | 113 | 30 | 4 | 0 | 0.00 | 1323.1 |
| 4 | 1 A | 10.01 | 78 | 31 | 4 | 0 | 0.00 | 1737.1 |
| 4 | 2 B | 9.08 | 68 | 30 | 4 | 0 | 0.00 | 768.7 |
| 4 | 3 A | 1.08 | 77 | 29 | 2 | 1 | 0.59 | 946.9 |
| 4 | 4 B | 0.00 | 93 | 28 | 2 | 0 | 0.00 | 1611.1 |

## Direct engine at 8 lanes

| Width / grace in μs | Tasks/h | p95 ms | p99 ms | Slowest ms | Peak RSS MiB | Device reads/token | Expert loads/token | Batches/token |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 / 0 | 46,231 | 867.0 | 939.4 | 971.5 | 24.8 | 291.02 | 5.17 | 5.17 |
| 1 / 100 | 45,319 | 1,006.6 | 1,333.8 | 1,396.5 | 24.5 | 264.74 | 4.60 | 4.60 |
| 2 / 0 | 48,841 | 870.0 | 968.6 | 1,028.3 | 24.6 | 286.11 | 4.26 | 2.89 |
| 2 / 100 | 41,530 | 1,046.1 | 1,104.2 | 1,120.3 | 24.7 | 282.21 | 3.89 | 2.58 |
| 3 / 0 | 38,142 | 1,142.3 | 1,237.8 | 1,312.2 | 24.8 | 324.74 | 4.53 | 2.58 |
| 3 / 100 | 48,414 | 1,061.0 | 1,092.3 | 1,309.6 | 25.2 | 295.38 | 3.90 | 2.23 |
| 4 / 0 | 42,810 | 1,098.2 | 1,251.9 | 1,252.0 | 24.2 | 283.23 | 4.70 | 2.50 |
| 4 / 100 | 38,538 | 1,040.8 | 1,338.9 | 1,545.5 | 24.2 | 352.86 | 4.13 | 2.06 |
| **Adaptive** | 53,094 | 821.7 | 1,075.9 | 1,084.0 | 25.1 | 190.45 | 4.81 | 3.68 |

### Compared with the best fixed value for each measure

Positive numbers favor feedback. Each omission removes the same block for every arm, then selects the best fixed setting again.

| Measure | Winning fixed width / grace | Adaptive advantage | Range after dropping one block |
| --- | --- | ---: | ---: |
| Throughput | 2 / 0 | +8.7% | -14.2% to +11.1% |
| p95 | 1 / 0 | +5.2% | -0.0% to +6.9% |
| p99 | 1 / 0 | -14.5% | -16.4% to -11.1% |
| Slowest | 1 / 0 | -11.6% | -16.4% to -11.1% |

Against the throughput winner, 47 of 128 matched requests were slower. The p95 of individual latency ratios was 4.80× and the largest ratio was 59.04×. A small denominator can make an individual ratio large. The slowest absolute completion appears in the table.

Slowest adaptive request was task 6 in block 4, wave 2. It took 1,083.96 ms versus 506.33 ms with fixed-2-0. The largest added delay was 807.83 ms for task 14 in block 4, wave 2.

## Streaming HTTP at 16 lanes

| Width / grace in μs | Tasks/h | p95 ms | p99 ms | Slowest ms | Peak RSS MiB | Device reads/token | Expert loads/token | Batches/token |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 / 0 | 24,745 | 3,103.6 | 3,201.5 | 3,234.5 | 34.9 | 498.56 | 2.00 | 2.00 |
| 1 / 100 | 23,282 | 2,698.8 | 3,978.3 | 4,019.6 | 34.9 | 546.76 | 1.99 | 1.99 |
| 2 / 0 | 28,905 | 2,653.7 | 2,708.2 | 2,839.9 | 35.0 | 391.86 | 1.79 | 1.16 |
| 2 / 100 | 28,474 | 2,369.7 | 2,405.1 | 2,497.6 | 35.4 | 452.12 | 1.69 | 1.08 |
| 3 / 0 | 36,034 | 2,220.6 | 2,303.7 | 2,305.7 | 36.8 | 313.15 | 1.81 | 0.94 |
| 3 / 100 | 29,208 | 3,143.1 | 3,156.0 | 3,157.3 | 35.3 | 408.82 | 1.84 | 0.93 |
| 4 / 0 | 32,852 | 2,197.7 | 2,520.2 | 2,559.4 | 34.9 | 377.88 | 1.87 | 0.87 |
| 4 / 100 | 31,916 | 2,592.8 | 3,139.4 | 3,211.6 | 35.0 | 331.56 | 1.81 | 0.80 |
| **Adaptive** | 31,622 | 2,379.9 | 2,698.9 | 2,740.2 | 35.8 | 381.42 | 1.85 | 1.08 |

### Compared with the best fixed value for each measure

Positive numbers favor feedback. Each omission removes the same block for every arm, then selects the best fixed setting again.

| Measure | Winning fixed width / grace | Adaptive advantage | Range after dropping one block |
| --- | --- | ---: | ---: |
| Throughput | 3 / 0 | -12.2% | -21.2% to -3.6% |
| p95 | 4 / 0 | -8.3% | -35.4% to +2.6% |
| p99 | 3 / 0 | -17.2% | -44.9% to +1.5% |
| Slowest | 3 / 0 | -18.8% | -43.2% to -1.5% |

Against the throughput winner, 162 of 256 matched requests were slower. The p95 of individual latency ratios was 2.22× and the largest ratio was 2.76×. A small denominator can make an individual ratio large. The slowest absolute completion appears in the table.

Slowest adaptive request was task 10 in block 3, wave 4. It took 2,740.16 ms versus 996.80 ms with fixed-3-0. The largest added delay was 1,743.35 ms for task 10 in block 3, wave 4.

### Did the server react to the change?

Process read bytes in the first half were at least twice those in the second half in 36 of 36 trials. The adaptive width moved in both directions in 4 of 4 blocks. 0 of 4 blocks passed the full transition check. That requires grouped reads during early stalls, a later fast window, a final width of one and no wait calls in the final wave.

| Block | Wave | Process read MiB | Read batches | Groups | Final width | Wait calls | Wait ms | Slowest ms |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1 A | 11.13 | 76 | 42 | 4 | 1 | 1.92 | 1160.1 |
| 1 | 2 B | 10.78 | 75 | 41 | 4 | 0 | 0.00 | 1957.3 |
| 1 | 3 A | 1.08 | 96 | 51 | 2 | 0 | 0.00 | 1473.4 |
| 1 | 4 B | 0.00 | 126 | 47 | 4 | 0 | 0.00 | 1676.7 |
| 2 | 1 A | 13.19 | 95 | 46 | 4 | 1 | 2.12 | 2202.8 |
| 2 | 2 B | 10.69 | 68 | 50 | 4 | 0 | 0.00 | 1492.9 |
| 2 | 3 A | 1.06 | 84 | 44 | 2 | 1 | 0.00 | 2341.0 |
| 2 | 4 B | 0.44 | 236 | 31 | 2 | 0 | 0.00 | 1691.5 |
| 3 | 1 A | 9.80 | 60 | 44 | 4 | 1 | 1.03 | 2066.4 |
| 3 | 2 B | 9.20 | 61 | 37 | 4 | 0 | 0.00 | 1695.6 |
| 3 | 3 A | 1.08 | 102 | 46 | 4 | 0 | 0.00 | 1772.8 |
| 3 | 4 B | 0.30 | 176 | 47 | 2 | 0 | 0.00 | 2740.2 |
| 4 | 1 A | 10.47 | 74 | 38 | 4 | 1 | 2.82 | 1996.3 |
| 4 | 2 B | 11.17 | 81 | 47 | 4 | 0 | 0.00 | 2058.9 |
| 4 | 3 A | 1.02 | 89 | 40 | 1 | 0 | 0.00 | 943.1 |
| 4 | 4 B | 0.00 | 164 | 24 | 2 | 0 | 0.00 | 1875.2 |

## Direct engine at 16 lanes

| Width / grace in μs | Tasks/h | p95 ms | p99 ms | Slowest ms | Peak RSS MiB | Device reads/token | Expert loads/token | Batches/token |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 / 0 | 83,569 | 1,153.1 | 1,282.4 | 1,390.4 | 35.0 | 127.80 | 3.24 | 3.24 |
| 1 / 100 | 79,021 | 1,132.9 | 1,258.0 | 1,407.0 | 35.2 | 148.48 | 3.40 | 3.40 |
| 2 / 0 | 65,693 | 1,295.5 | 1,776.7 | 1,777.6 | 36.1 | 194.95 | 2.78 | 1.79 |
| 2 / 100 | 64,226 | 1,412.9 | 1,539.6 | 1,577.1 | 34.8 | 182.79 | 2.41 | 1.53 |
| 3 / 0 | 73,684 | 1,056.8 | 1,352.1 | 1,451.0 | 35.3 | 176.29 | 2.69 | 1.46 |
| 3 / 100 | 86,772 | 966.0 | 1,111.4 | 1,114.8 | 34.8 | 106.09 | 2.59 | 1.35 |
| 4 / 0 | 80,846 | 1,159.5 | 1,308.2 | 1,457.0 | 35.3 | 127.89 | 2.86 | 1.35 |
| 4 / 100 | 73,386 | 1,192.7 | 1,361.7 | 1,405.8 | 36.5 | 165.79 | 2.56 | 1.16 |
| **Adaptive** | 79,739 | 1,201.9 | 1,317.8 | 1,339.3 | 34.6 | 155.43 | 2.96 | 2.24 |

### Compared with the best fixed value for each measure

Positive numbers favor feedback. Each omission removes the same block for every arm, then selects the best fixed setting again.

| Measure | Winning fixed width / grace | Adaptive advantage | Range after dropping one block |
| --- | --- | ---: | ---: |
| Throughput | 3 / 100 | -8.1% | -19.8% to -0.4% |
| p95 | 3 / 100 | -24.4% | -25.4% to -10.0% |
| p99 | 3 / 100 | -18.6% | -26.0% to -18.5% |
| Slowest | 3 / 100 | -20.1% | -36.4% to -20.1% |

Against the throughput winner, 109 of 256 matched requests were slower. The p95 of individual latency ratios was 3.20× and the largest ratio was 16.24×. A small denominator can make an individual ratio large. The slowest absolute completion appears in the table.

Slowest adaptive request was task 13 in block 2, wave 2. It took 1,339.33 ms versus 516.93 ms with fixed-3-100. The largest added delay was 1,009.13 ms for task 7 in block 2, wave 2.
