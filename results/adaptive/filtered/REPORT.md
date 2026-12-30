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
| 1 / 0 | 22,728 | 2,130.6 | 2,390.1 | 2,411.9 | 25.0 | 598.49 | 2.99 | 2.99 |
| 1 / 100 | 22,285 | 1,867.6 | 2,096.5 | 2,105.8 | 24.9 | 591.87 | 2.95 | 2.95 |
| 2 / 0 | 26,471 | 1,460.2 | 1,955.8 | 1,973.0 | 25.2 | 472.69 | 2.77 | 1.88 |
| 2 / 100 | 29,078 | 1,228.2 | 1,289.8 | 1,382.1 | 25.0 | 476.40 | 2.82 | 1.91 |
| 3 / 0 | 27,207 | 1,402.1 | 1,559.5 | 1,568.7 | 25.1 | 551.77 | 2.79 | 1.63 |
| 3 / 100 | 24,871 | 1,737.4 | 1,761.4 | 1,813.1 | 25.2 | 537.29 | 2.80 | 1.59 |
| 4 / 0 | 29,138 | 1,333.3 | 1,367.8 | 1,368.5 | 25.4 | 487.96 | 2.89 | 1.54 |
| 4 / 100 | 29,845 | 1,370.5 | 1,501.8 | 1,512.2 | 25.2 | 489.37 | 2.78 | 1.47 |
| **Adaptive** | 28,489 | 1,675.2 | 1,682.2 | 1,682.3 | 25.4 | 435.38 | 2.90 | 2.13 |

### Compared with the best fixed value for each measure

Positive numbers favor feedback. Each omission removes the same block for every arm, then selects the best fixed setting again.

| Measure | Winning fixed width / grace | Adaptive advantage | Range after dropping one block |
| --- | --- | ---: | ---: |
| Throughput | 4 / 100 | -4.5% | -12.6% to +3.0% |
| p95 | 2 / 100 | -36.4% | -37.9% to -17.0% |
| p99 | 2 / 100 | -30.4% | -30.7% to -16.0% |
| Slowest | 4 / 0 | -22.9% | -30.7% to -16.0% |

Against the throughput winner, 77 of 128 matched requests were slower. The p95 of individual latency ratios was 1.83× and the largest ratio was 2.71×. A small denominator can make an individual ratio large. The slowest absolute completion appears in the table.

Slowest adaptive request was task 15 in block 4, wave 1. It took 1,682.27 ms versus 1,030.47 ms with fixed-4-100. The largest added delay was 982.58 ms for task 9 in block 2, wave 1.

### Did the server react to the change?

Process read bytes in the first half were at least twice those in the second half in 36 of 36 trials. The adaptive width moved in both directions in 4 of 4 blocks. 3 of 4 blocks passed the full transition check. That requires grouped reads during early stalls, a later fast window, a final width of one and no wait calls in the final wave.

| Block | Wave | Process read MiB | Read batches | Groups | Final width | Wait calls | Wait ms | Slowest ms |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1 A | 9.58 | 77 | 33 | 4 | 1 | 1.04 | 857.3 |
| 1 | 2 B | 6.92 | 60 | 27 | 4 | 0 | 0.00 | 851.8 |
| 1 | 3 A | 0.97 | 89 | 31 | 1 | 0 | 0.00 | 1175.6 |
| 1 | 4 B | 0.00 | 158 | 13 | 1 | 1 | 0.00 | 1587.2 |
| 2 | 1 A | 12.11 | 100 | 40 | 4 | 1 | 0.07 | 1557.9 |
| 2 | 2 B | 5.53 | 43 | 21 | 4 | 1 | 4.28 | 889.0 |
| 2 | 3 A | 1.03 | 113 | 16 | 1 | 0 | 0.00 | 1283.3 |
| 2 | 4 B | 0.00 | 114 | 0 | 1 | 0 | 0.00 | 959.7 |
| 3 | 1 A | 9.32 | 70 | 33 | 4 | 1 | 0.18 | 1172.0 |
| 3 | 2 B | 9.19 | 75 | 37 | 4 | 1 | 3.49 | 829.9 |
| 3 | 3 A | 0.97 | 126 | 19 | 1 | 0 | 0.00 | 902.8 |
| 3 | 4 B | 0.00 | 185 | 2 | 1 | 0 | 0.00 | 318.5 |
| 4 | 1 A | 8.69 | 72 | 29 | 2 | 1 | 0.04 | 1682.3 |
| 4 | 2 B | 7.94 | 68 | 34 | 4 | 1 | 0.14 | 818.2 |
| 4 | 3 A | 1.00 | 97 | 13 | 1 | 0 | 0.00 | 444.1 |
| 4 | 4 B | 0.00 | 192 | 3 | 1 | 0 | 0.00 | 844.8 |

## Direct engine at 8 lanes

| Width / grace in μs | Tasks/h | p95 ms | p99 ms | Slowest ms | Peak RSS MiB | Device reads/token | Expert loads/token | Batches/token |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 / 0 | 66,885 | 770.1 | 791.4 | 794.8 | 25.0 | 188.60 | 4.90 | 4.90 |
| 1 / 100 | 68,933 | 839.1 | 868.9 | 869.0 | 24.8 | 148.19 | 4.18 | 4.18 |
| 2 / 0 | 78,690 | 667.0 | 705.7 | 758.1 | 24.7 | 148.09 | 4.20 | 2.85 |
| 2 / 100 | 58,847 | 851.0 | 1,033.4 | 1,033.7 | 24.6 | 205.47 | 3.70 | 2.44 |
| 3 / 0 | 68,840 | 779.0 | 864.9 | 921.5 | 24.9 | 157.29 | 4.00 | 2.42 |
| 3 / 100 | 67,162 | 733.8 | 754.3 | 761.7 | 24.8 | 155.89 | 3.79 | 2.10 |
| 4 / 0 | 58,529 | 794.7 | 803.5 | 905.3 | 24.9 | 249.13 | 4.40 | 2.37 |
| 4 / 100 | 56,801 | 1,031.2 | 1,060.0 | 1,081.4 | 24.9 | 194.52 | 3.84 | 1.90 |
| **Adaptive** | 53,918 | 876.0 | 950.9 | 951.9 | 24.5 | 252.32 | 4.84 | 4.68 |

### Compared with the best fixed value for each measure

Positive numbers favor feedback. Each omission removes the same block for every arm, then selects the best fixed setting again.

| Measure | Winning fixed width / grace | Adaptive advantage | Range after dropping one block |
| --- | --- | ---: | ---: |
| Throughput | 2 / 0 | -31.5% | -37.5% to -21.8% |
| p95 | 2 / 0 | -31.3% | -63.6% to -28.1% |
| p99 | 2 / 0 | -34.7% | -85.8% to -25.4% |
| Slowest | 2 / 0 | -25.6% | -85.8% to -25.4% |

Against the throughput winner, 90 of 128 matched requests were slower. The p95 of individual latency ratios was 5.46× and the largest ratio was 13.02×. A small denominator can make an individual ratio large. The slowest absolute completion appears in the table.

Slowest adaptive request was task 4 in block 2, wave 1. It took 951.87 ms versus 240.66 ms with fixed-2-0. The largest added delay was 741.71 ms for task 7 in block 2, wave 1.

## Streaming HTTP at 16 lanes

| Width / grace in μs | Tasks/h | p95 ms | p99 ms | Slowest ms | Peak RSS MiB | Device reads/token | Expert loads/token | Batches/token |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 / 0 | 30,659 | 2,592.9 | 2,774.7 | 2,831.4 | 35.5 | 471.72 | 2.02 | 2.02 |
| 1 / 100 | 26,519 | 3,020.3 | 3,435.3 | 3,547.4 | 35.2 | 510.22 | 2.07 | 2.07 |
| 2 / 0 | 36,053 | 2,567.0 | 3,133.0 | 3,156.4 | 35.2 | 367.74 | 1.81 | 1.18 |
| 2 / 100 | 35,938 | 2,051.4 | 2,197.9 | 2,213.8 | 35.4 | 438.73 | 1.70 | 1.08 |
| 3 / 0 | 38,045 | 2,010.4 | 2,251.2 | 2,259.1 | 35.8 | 358.26 | 1.76 | 0.93 |
| 3 / 100 | 27,949 | 4,423.0 | 4,784.5 | 4,810.0 | 36.4 | 473.79 | 1.77 | 0.92 |
| 4 / 0 | 43,321 | 1,917.1 | 2,009.7 | 2,025.6 | 36.0 | 324.55 | 1.80 | 0.86 |
| 4 / 100 | 38,444 | 3,094.9 | 3,107.6 | 3,181.7 | 36.1 | 382.51 | 1.67 | 0.77 |
| **Adaptive** | 42,989 | 1,680.7 | 1,851.8 | 1,884.4 | 36.5 | 350.86 | 1.89 | 1.31 |

### Compared with the best fixed value for each measure

Positive numbers favor feedback. Each omission removes the same block for every arm, then selects the best fixed setting again.

| Measure | Winning fixed width / grace | Adaptive advantage | Range after dropping one block |
| --- | --- | ---: | ---: |
| Throughput | 4 / 0 | -0.8% | -12.9% to +12.1% |
| p95 | 4 / 0 | +12.3% | +4.2% to +18.6% |
| p99 | 4 / 0 | +7.9% | -6.2% to +16.7% |
| Slowest | 4 / 0 | +7.0% | -7.8% to +16.7% |

Against the throughput winner, 129 of 256 matched requests were slower. The p95 of individual latency ratios was 2.62× and the largest ratio was 4.70×. A small denominator can make an individual ratio large. The slowest absolute completion appears in the table.

Slowest adaptive request was task 9 in block 4, wave 2. It took 1,884.36 ms versus 752.69 ms with fixed-4-0. The largest added delay was 1,131.67 ms for task 9 in block 4, wave 2.

### Did the server react to the change?

Process read bytes in the first half were at least twice those in the second half in 36 of 36 trials. The adaptive width moved in both directions in 4 of 4 blocks. 4 of 4 blocks passed the full transition check. That requires grouped reads during early stalls, a later fast window, a final width of one and no wait calls in the final wave.

| Block | Wave | Process read MiB | Read batches | Groups | Final width | Wait calls | Wait ms | Slowest ms |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1 A | 11.99 | 79 | 48 | 4 | 0 | 0.00 | 1687.4 |
| 1 | 2 B | 8.62 | 52 | 38 | 4 | 1 | 2.25 | 1109.9 |
| 1 | 3 A | 1.08 | 165 | 17 | 1 | 0 | 0.00 | 1244.1 |
| 1 | 4 B | 0.00 | 206 | 20 | 1 | 0 | 0.00 | 890.1 |
| 2 | 1 A | 10.00 | 75 | 38 | 4 | 0 | 0.00 | 1214.6 |
| 2 | 2 B | 10.25 | 73 | 43 | 4 | 1 | 3.67 | 1138.2 |
| 2 | 3 A | 1.02 | 143 | 28 | 1 | 0 | 0.00 | 1200.4 |
| 2 | 4 B | 0.00 | 211 | 20 | 1 | 0 | 0.00 | 1534.0 |
| 3 | 1 A | 10.49 | 73 | 42 | 4 | 0 | 0.00 | 1421.7 |
| 3 | 2 B | 10.20 | 69 | 44 | 4 | 1 | 0.09 | 1451.4 |
| 3 | 3 A | 1.17 | 153 | 14 | 1 | 0 | 0.00 | 1257.1 |
| 3 | 4 B | 0.00 | 225 | 13 | 1 | 0 | 0.00 | 1338.6 |
| 4 | 1 A | 11.79 | 78 | 46 | 4 | 0 | 0.00 | 974.3 |
| 4 | 2 B | 10.30 | 64 | 42 | 4 | 0 | 0.00 | 1884.4 |
| 4 | 3 A | 1.08 | 136 | 35 | 1 | 0 | 0.00 | 1368.9 |
| 4 | 4 B | 0.00 | 203 | 7 | 1 | 0 | 0.00 | 1723.2 |

## Direct engine at 16 lanes

| Width / grace in μs | Tasks/h | p95 ms | p99 ms | Slowest ms | Peak RSS MiB | Device reads/token | Expert loads/token | Batches/token |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 / 0 | 109,903 | 843.6 | 936.5 | 1,020.2 | 34.8 | 123.37 | 3.25 | 3.25 |
| 1 / 100 | 88,084 | 1,303.1 | 1,578.6 | 1,626.0 | 35.4 | 148.69 | 2.92 | 2.92 |
| 2 / 0 | 101,301 | 810.3 | 823.1 | 969.1 | 36.0 | 134.24 | 2.71 | 1.78 |
| 2 / 100 | 93,126 | 1,216.4 | 1,420.6 | 1,463.9 | 35.5 | 136.94 | 2.60 | 1.64 |
| 3 / 0 | 98,340 | 871.6 | 963.5 | 968.1 | 35.5 | 143.58 | 2.89 | 1.55 |
| 3 / 100 | 89,071 | 874.5 | 935.5 | 940.9 | 35.8 | 146.02 | 2.49 | 1.31 |
| 4 / 0 | 89,733 | 931.2 | 1,149.7 | 1,358.7 | 35.6 | 133.48 | 2.93 | 1.41 |
| 4 / 100 | 120,433 | 937.4 | 982.5 | 1,033.8 | 35.5 | 111.10 | 2.39 | 1.09 |
| **Adaptive** | 106,696 | 824.0 | 867.5 | 997.3 | 35.4 | 139.70 | 3.19 | 3.06 |

### Compared with the best fixed value for each measure

Positive numbers favor feedback. Each omission removes the same block for every arm, then selects the best fixed setting again.

| Measure | Winning fixed width / grace | Adaptive advantage | Range after dropping one block |
| --- | --- | ---: | ---: |
| Throughput | 4 / 100 | -11.4% | -21.7% to +0.8% |
| p95 | 2 / 0 | -1.7% | -25.5% to +2.9% |
| p99 | 2 / 0 | -5.4% | -26.9% to -5.7% |
| Slowest | 3 / 100 | -6.0% | -22.8% to -5.4% |

Against the throughput winner, 119 of 256 matched requests were slower. The p95 of individual latency ratios was 10.98× and the largest ratio was 14.08×. A small denominator can make an individual ratio large. The slowest absolute completion appears in the table.

Slowest adaptive request was task 15 in block 4, wave 1. It took 997.30 ms versus 89.79 ms with fixed-4-100. The largest added delay was 907.52 ms for task 15 in block 4, wave 1.
