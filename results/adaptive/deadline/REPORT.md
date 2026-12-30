# Mixed expert reads in one running server

**Fixed scheduling remains the default.** 272 timed trials completed 13,056 replies. No swap-free hard RAM limit was verified. This comparison alone cannot establish a gain on an out-of-core pretrained model.

Checkpoint SHA-256 `0345eb478bc94ddf6848799b1d8b26682a12f676cad2e50a6b37ff3d0efdc9a4` (1,525,408 bytes). Each trial used 4 slots, planes layout, synchronous compute, batch 32, context 256, up to 6 generated tokens and the same 4 matched blocks. Cache method `F_NOCACHE`. The workload includes both raw prompts and rendered chat. Each timing row has to match the separately audited output text, token counts, prompt lengths, end reasons and total selected rank count.

The HTTP test keeps the same process alive for A, B, A, B. When one group fills all 16 lanes, A and B contain the same ordered tasks. Fixed settings labeled Layer favor the nearest layer within the original lane deadline. Other fixed settings use cyclic order. Feedback can switch between preferences. The first half requests reduced caching when supported. The second half uses ordinary caching. Each wave ends at the last completed client response. The direct engine processes the same ordered task list as one inbox under ordinary caching. Its request clock starts at admission. The two scopes have different clocks.

Device operations include all concurrent traffic on the measured drive. A process read byte is an OS accounting unit. An expert load is a logical weight transfer. None measures the others. No result here attributes the drive's physical reads to one process. A dash indicates missing data.

[Interactive matched requests](index.html) · [Server CSV](server.csv) · [Engine CSV](engine.csv) · [Fixed winners](effects.csv) · [All HTTP waves](waves.csv) · [Matched requests](pairs.csv)

Task, block, wave and position numbers start at one. A wave in the engine table marks the original submission group in its one inbox. The source column identifies the HTTP input. Positive extra_ns means the adaptive request took longer than the same task with the fastest fixed configuration. Timing alone cannot identify the cause.

## Streaming HTTP at 8 lanes

| Width / grace in μs | Tasks/h | p95 ms | p99 ms | Slowest ms | Peak RSS MiB | Device reads/token | Expert loads/token | Batches/token |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 / 0 | 18,990 | 2,379.4 | 2,581.6 | 2,616.3 | 24.9 | 479.77 | 3.21 | 3.21 |
| 1 / 100 | 17,180 | 2,034.8 | 2,148.1 | 2,206.7 | 24.8 | 448.53 | 3.12 | 3.12 |
| 2 / 0 | 23,741 | 1,750.5 | 2,335.3 | 2,360.8 | 25.4 | 376.00 | 2.78 | 1.85 |
| 2 / 100 | 20,390 | 1,887.0 | 2,085.2 | 2,174.1 | 25.1 | 461.93 | 2.69 | 1.78 |
| 3 / 0 | 20,337 | 1,725.8 | 2,035.1 | 2,055.1 | 25.5 | 450.76 | 2.92 | 1.64 |
| 3 / 100 | 20,008 | 1,710.4 | 1,863.1 | 1,879.3 | 25.1 | 451.37 | 2.75 | 1.58 |
| 4 / 0 | 21,157 | 2,247.2 | 2,514.1 | 2,514.7 | 25.0 | 426.55 | 2.85 | 1.53 |
| 4 / 100 | 21,029 | 1,777.7 | 1,824.3 | 1,825.0 | 25.8 | 432.26 | 2.76 | 1.44 |
| Layer 1 / 0 | 19,882 | 1,982.1 | 2,124.7 | 2,125.0 | 25.5 | 466.54 | 2.93 | 2.93 |
| Layer 1 / 100 | 21,083 | 1,688.4 | 1,881.7 | 1,902.0 | 24.8 | 424.70 | 2.64 | 2.64 |
| Layer 2 / 0 | 21,110 | 1,901.8 | 2,105.8 | 2,115.7 | 24.8 | 437.07 | 2.55 | 1.68 |
| Layer 2 / 100 | 22,488 | 1,887.7 | 1,974.0 | 2,054.7 | 25.5 | 399.03 | 2.46 | 1.56 |
| Layer 3 / 0 | 23,889 | 1,526.8 | 1,640.0 | 1,641.3 | 25.7 | 436.92 | 2.64 | 1.46 |
| Layer 3 / 100 | 22,856 | 1,730.0 | 1,892.7 | 1,943.9 | 25.0 | 346.75 | 2.60 | 1.36 |
| Layer 4 / 0 | 21,321 | 1,772.9 | 1,774.0 | 1,862.8 | 25.1 | 448.19 | 2.76 | 1.35 |
| Layer 4 / 100 | 23,907 | 1,660.2 | 1,663.2 | 1,664.2 | 25.4 | 372.86 | 2.49 | 1.17 |
| **Adaptive** | 23,060 | 1,830.9 | 2,038.7 | 2,091.0 | 25.3 | 379.28 | 2.83 | 2.08 |

### Compared with the best fixed value for each measure

Positive numbers favor feedback. Each omission removes the same block for every arm, then selects the best fixed setting again.

| Measure | Winning fixed width / grace | Adaptive advantage | Range after dropping one block |
| --- | --- | ---: | ---: |
| Throughput | Layer 4 / 100 | -3.5% | -9.8% to -5.5% |
| p95 | Layer 3 / 0 | -19.9% | -30.9% to -12.5% |
| p99 | Layer 3 / 0 | -24.3% | -36.2% to -5.3% |
| Slowest | Layer 3 / 0 | -27.4% | -36.2% to -5.3% |

Against the throughput winner, 74 of 128 matched requests were slower. The p95 of individual latency ratios was 1.72× and the largest ratio was 2.37×. A small denominator can make an individual ratio large. The slowest absolute completion appears in the table.

Slowest adaptive request was task 15 in block 1, wave 1. It took 2,091.04 ms versus 1,128.96 ms with deadline-4-100. The largest added delay was 1,177.59 ms for task 5 in block 1, wave 1.

### Did the server react to the change?

Process read bytes in the first half were at least twice those in the second half in 68 of 68 trials. The adaptive width moved in both directions in 4 of 4 blocks. 3 of 4 blocks passed the full transition check. That requires grouped reads during early stalls, a later fast window, a final width of one and no wait calls in the final wave.

| Block | Wave | Process read MiB | Read batches | Groups | Final width | Wait calls | Wait ms | Slowest ms |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1 A | 9.64 | 91 | 23 | 2 | 1 | 0.21 | 2091.0 |
| 1 | 2 B | 7.34 | 61 | 29 | 2 | 0 | 0.00 | 1361.5 |
| 1 | 3 A | 0.97 | 146 | 15 | 2 | 0 | 0.00 | 1700.7 |
| 1 | 4 B | 0.00 | 139 | 11 | 1 | 0 | 0.00 | 1113.5 |
| 2 | 1 A | 10.14 | 78 | 36 | 4 | 0 | 0.00 | 1689.0 |
| 2 | 2 B | 5.92 | 46 | 19 | 4 | 1 | 0.09 | 819.0 |
| 2 | 3 A | 1.05 | 138 | 26 | 2 | 0 | 0.00 | 1494.4 |
| 2 | 4 B | 0.00 | 99 | 5 | 1 | 0 | 0.00 | 968.6 |
| 3 | 1 A | 8.60 | 73 | 29 | 4 | 0 | 0.00 | 1601.7 |
| 3 | 2 B | 6.80 | 50 | 31 | 4 | 1 | 0.23 | 1041.4 |
| 3 | 3 A | 0.97 | 137 | 24 | 1 | 0 | 0.00 | 1187.8 |
| 3 | 4 B | 0.00 | 147 | 10 | 2 | 0 | 0.00 | 924.7 |
| 4 | 1 A | 10.24 | 84 | 40 | 4 | 1 | 1.14 | 967.1 |
| 4 | 2 B | 6.84 | 54 | 30 | 4 | 0 | 0.00 | 1100.9 |
| 4 | 3 A | 0.97 | 123 | 27 | 4 | 0 | 0.00 | 1187.6 |
| 4 | 4 B | 0.00 | 134 | 8 | 1 | 0 | 0.00 | 733.6 |

## Direct engine at 8 lanes

| Width / grace in μs | Tasks/h | p95 ms | p99 ms | Slowest ms | Peak RSS MiB | Device reads/token | Expert loads/token | Batches/token |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 / 0 | 40,465 | 1,064.2 | 1,137.6 | 1,137.8 | 24.8 | 242.58 | 4.93 | 4.93 |
| 1 / 100 | 36,874 | 1,089.6 | 1,360.8 | 1,562.5 | 24.5 | 229.33 | 4.76 | 4.76 |
| 2 / 0 | 43,286 | 1,143.3 | 1,312.5 | 1,437.4 | 24.7 | 189.68 | 4.52 | 3.07 |
| 2 / 100 | 40,759 | 1,232.8 | 1,233.3 | 1,233.4 | 24.8 | 207.66 | 4.04 | 2.72 |
| 3 / 0 | 44,172 | 1,091.1 | 1,093.2 | 1,093.3 | 24.9 | 176.36 | 4.54 | 2.65 |
| 3 / 100 | 42,439 | 1,078.1 | 1,355.1 | 1,355.4 | 24.7 | 160.50 | 4.08 | 2.28 |
| 4 / 0 | 40,490 | 1,070.4 | 1,214.0 | 1,214.4 | 24.9 | 244.43 | 4.38 | 2.34 |
| 4 / 100 | 45,846 | 1,178.2 | 1,196.8 | 1,198.4 | 25.0 | 212.59 | 3.88 | 1.93 |
| Layer 1 / 0 | 36,185 | 1,403.7 | 1,572.7 | 1,576.0 | 25.1 | 279.17 | 4.55 | 4.55 |
| Layer 1 / 100 | 38,722 | 1,106.9 | 1,161.0 | 1,177.9 | 25.0 | 226.33 | 4.35 | 4.35 |
| Layer 2 / 0 | 42,212 | 1,075.0 | 1,226.3 | 1,291.7 | 24.4 | 176.75 | 4.20 | 2.80 |
| Layer 2 / 100 | 51,472 | 883.2 | 913.9 | 914.8 | 24.5 | 150.10 | 3.54 | 2.30 |
| Layer 3 / 0 | 51,075 | 864.5 | 1,033.0 | 1,209.6 | 24.9 | 139.95 | 4.33 | 2.48 |
| Layer 3 / 100 | 46,448 | 894.9 | 1,258.6 | 1,290.3 | 24.5 | 178.79 | 3.45 | 1.81 |
| Layer 4 / 0 | 40,539 | 1,102.7 | 1,305.4 | 1,523.2 | 24.7 | 236.29 | 4.18 | 2.10 |
| Layer 4 / 100 | 42,907 | 872.3 | 927.2 | 941.9 | 24.7 | 179.27 | 3.90 | 1.84 |
| **Adaptive** | 47,010 | 1,054.6 | 1,327.1 | 1,541.5 | 24.4 | 193.40 | 5.03 | 4.62 |

### Compared with the best fixed value for each measure

Positive numbers favor feedback. Each omission removes the same block for every arm, then selects the best fixed setting again.

| Measure | Winning fixed width / grace | Adaptive advantage | Range after dropping one block |
| --- | --- | ---: | ---: |
| Throughput | Layer 2 / 100 | -8.7% | -18.4% to +2.3% |
| p95 | Layer 3 / 0 | -22.0% | -49.4% to -5.9% |
| p99 | Layer 2 / 100 | -45.2% | -68.5% to -46.6% |
| Slowest | Layer 2 / 100 | -68.5% | -68.5% to -46.6% |

Against the throughput winner, 66 of 128 matched requests were slower. The p95 of individual latency ratios was 2.86× and the largest ratio was 39.25×. A small denominator can make an individual ratio large. The slowest absolute completion appears in the table.

Slowest adaptive request was task 4 in block 1, wave 2. It took 1,541.46 ms versus 764.03 ms with deadline-2-100. The largest added delay was 869.69 ms for task 5 in block 1, wave 3.

## Streaming HTTP at 16 lanes

| Width / grace in μs | Tasks/h | p95 ms | p99 ms | Slowest ms | Peak RSS MiB | Device reads/token | Expert loads/token | Batches/token |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 / 0 | 26,981 | 3,002.3 | 3,403.1 | 3,451.9 | 35.0 | 333.94 | 2.10 | 2.10 |
| 1 / 100 | 30,191 | 2,586.7 | 2,612.2 | 2,717.3 | 35.2 | 380.50 | 1.97 | 1.97 |
| 2 / 0 | 37,558 | 1,990.3 | 2,137.1 | 2,302.7 | 36.2 | 256.62 | 1.74 | 1.13 |
| 2 / 100 | 31,581 | 2,311.6 | 2,447.2 | 2,553.0 | 35.9 | 311.67 | 1.72 | 1.09 |
| 3 / 0 | 37,726 | 1,965.2 | 2,081.5 | 2,108.1 | 35.6 | 267.96 | 1.79 | 0.93 |
| 3 / 100 | 35,818 | 1,932.6 | 2,031.6 | 2,271.5 | 36.0 | 272.53 | 1.77 | 0.91 |
| 4 / 0 | 36,728 | 1,820.5 | 2,049.9 | 2,109.0 | 36.0 | 278.64 | 1.92 | 0.92 |
| 4 / 100 | 39,997 | 1,859.1 | 1,986.9 | 2,133.6 | 36.1 | 261.91 | 1.77 | 0.79 |
| Layer 1 / 0 | 35,732 | 2,017.8 | 2,179.7 | 2,180.2 | 35.5 | 323.79 | 1.56 | 1.56 |
| Layer 1 / 100 | 27,685 | 3,020.7 | 3,353.0 | 3,356.1 | 35.6 | 396.07 | 1.53 | 1.53 |
| Layer 2 / 0 | 37,577 | 2,044.9 | 2,370.1 | 2,390.3 | 35.1 | 273.99 | 1.44 | 0.88 |
| Layer 2 / 100 | 36,357 | 1,956.2 | 1,978.6 | 1,978.7 | 36.7 | 314.40 | 1.43 | 0.86 |
| Layer 3 / 0 | 37,199 | 2,012.1 | 2,223.4 | 2,516.7 | 37.1 | 256.99 | 1.58 | 0.76 |
| Layer 3 / 100 | 37,141 | 2,039.9 | 2,429.6 | 2,504.5 | 36.6 | 279.70 | 1.48 | 0.69 |
| Layer 4 / 0 | 41,693 | 2,007.6 | 2,189.5 | 2,189.7 | 36.7 | 261.91 | 1.57 | 0.65 |
| Layer 4 / 100 | 38,127 | 2,039.5 | 2,360.3 | 2,397.7 | 35.8 | 263.39 | 1.54 | 0.60 |
| **Adaptive** | 35,658 | 2,379.1 | 2,509.9 | 2,530.9 | 35.8 | 270.27 | 1.77 | 1.27 |

### Compared with the best fixed value for each measure

Positive numbers favor feedback. Each omission removes the same block for every arm, then selects the best fixed setting again.

| Measure | Winning fixed width / grace | Adaptive advantage | Range after dropping one block |
| --- | --- | ---: | ---: |
| Throughput | Layer 4 / 0 | -14.5% | -19.0% to -9.1% |
| p95 | 4 / 0 | -30.7% | -50.2% to -10.8% |
| p99 | Layer 2 / 100 | -26.9% | -41.1% to -14.6% |
| Slowest | Layer 2 / 100 | -27.9% | -42.2% to -15.3% |

Against the throughput winner, 146 of 256 matched requests were slower. The p95 of individual latency ratios was 2.71× and the largest ratio was 3.27×. A small denominator can make an individual ratio large. The slowest absolute completion appears in the table.

Slowest adaptive request was task 9 in block 3, wave 2. It took 2,530.94 ms versus 1,768.20 ms with deadline-4-0. The largest added delay was 1,372.04 ms for task 8 in block 2, wave 3.

### Did the server react to the change?

Process read bytes in the first half were at least twice those in the second half in 68 of 68 trials. The adaptive width moved in both directions in 4 of 4 blocks. 4 of 4 blocks passed the full transition check. That requires grouped reads during early stalls, a later fast window, a final width of one and no wait calls in the final wave.

| Block | Wave | Process read MiB | Read batches | Groups | Final width | Wait calls | Wait ms | Slowest ms |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1 A | 9.97 | 80 | 37 | 4 | 0 | 0.00 | 1707.9 |
| 1 | 2 B | 9.89 | 79 | 41 | 2 | 0 | 0.00 | 1361.9 |
| 1 | 3 A | 0.97 | 140 | 36 | 1 | 0 | 0.00 | 1975.8 |
| 1 | 4 B | 0.00 | 197 | 13 | 1 | 0 | 0.00 | 1568.5 |
| 2 | 1 A | 10.69 | 83 | 41 | 4 | 1 | 1.05 | 1406.4 |
| 2 | 2 B | 9.56 | 67 | 43 | 4 | 0 | 0.00 | 1235.0 |
| 2 | 3 A | 1.03 | 196 | 12 | 2 | 0 | 0.00 | 2144.0 |
| 2 | 4 B | 0.00 | 200 | 8 | 1 | 0 | 0.00 | 1583.7 |
| 3 | 1 A | 9.47 | 65 | 33 | 4 | 0 | 0.00 | 1351.4 |
| 3 | 2 B | 8.19 | 50 | 36 | 4 | 0 | 0.00 | 2530.9 |
| 3 | 3 A | 1.06 | 144 | 29 | 1 | 0 | 0.00 | 1495.0 |
| 3 | 4 B | 0.00 | 199 | 7 | 1 | 0 | 0.00 | 1797.5 |
| 4 | 1 A | 9.32 | 78 | 35 | 4 | 1 | 0.00 | 1347.6 |
| 4 | 2 B | 7.48 | 52 | 37 | 4 | 1 | 0.51 | 992.8 |
| 4 | 3 A | 0.97 | 145 | 20 | 1 | 0 | 0.00 | 1478.6 |
| 4 | 4 B | 0.00 | 169 | 10 | 1 | 0 | 0.00 | 1868.4 |

## Direct engine at 16 lanes

| Width / grace in μs | Tasks/h | p95 ms | p99 ms | Slowest ms | Peak RSS MiB | Device reads/token | Expert loads/token | Batches/token |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 / 0 | 69,861 | 1,161.8 | 1,554.7 | 1,672.0 | 35.3 | 158.75 | 3.18 | 3.18 |
| 1 / 100 | 87,809 | 900.4 | 1,130.0 | 1,202.2 | 35.7 | 124.07 | 3.05 | 3.05 |
| 2 / 0 | 76,930 | 1,081.5 | 1,405.2 | 1,493.9 | 36.0 | 136.06 | 2.68 | 1.73 |
| 2 / 100 | 91,174 | 867.5 | 964.6 | 1,000.9 | 35.8 | 114.38 | 2.62 | 1.68 |
| 3 / 0 | 76,006 | 1,190.9 | 1,329.8 | 1,784.0 | 35.5 | 145.06 | 2.93 | 1.58 |
| 3 / 100 | 83,508 | 911.1 | 1,018.6 | 1,253.0 | 35.5 | 119.76 | 2.56 | 1.33 |
| 4 / 0 | 86,467 | 1,167.4 | 1,222.9 | 1,225.3 | 35.4 | 97.55 | 2.84 | 1.35 |
| 4 / 100 | 83,489 | 1,060.1 | 1,177.5 | 1,200.5 | 35.6 | 115.79 | 2.64 | 1.19 |
| Layer 1 / 0 | 85,816 | 1,109.8 | 1,269.9 | 1,358.6 | 34.9 | 139.25 | 2.62 | 2.62 |
| Layer 1 / 100 | 77,693 | 1,324.7 | 1,415.9 | 1,416.3 | 36.2 | 130.06 | 2.54 | 2.54 |
| Layer 2 / 0 | 77,510 | 1,211.8 | 1,290.1 | 1,329.9 | 36.2 | 156.42 | 2.36 | 1.52 |
| Layer 2 / 100 | 72,512 | 1,105.6 | 1,231.0 | 1,520.5 | 35.8 | 179.88 | 1.87 | 1.15 |
| Layer 3 / 0 | 81,191 | 1,065.0 | 1,082.0 | 1,083.1 | 35.5 | 140.17 | 2.19 | 1.16 |
| Layer 3 / 100 | 78,279 | 1,000.2 | 1,113.5 | 1,185.5 | 35.5 | 101.33 | 2.27 | 1.14 |
| Layer 4 / 0 | 82,987 | 990.1 | 1,255.3 | 1,458.7 | 36.0 | 119.46 | 2.48 | 1.16 |
| Layer 4 / 100 | 71,767 | 1,062.8 | 1,116.0 | 1,169.3 | 35.2 | 140.68 | 2.04 | 0.88 |
| **Adaptive** | 73,742 | 1,081.1 | 1,140.1 | 1,333.1 | 35.5 | 119.11 | 3.17 | 3.01 |

### Compared with the best fixed value for each measure

Positive numbers favor feedback. Each omission removes the same block for every arm, then selects the best fixed setting again.

| Measure | Winning fixed width / grace | Adaptive advantage | Range after dropping one block |
| --- | --- | ---: | ---: |
| Throughput | 2 / 100 | -19.1% | -27.2% to -13.2% |
| p95 | 2 / 100 | -24.6% | -50.9% to -22.0% |
| p99 | 2 / 100 | -18.2% | -40.6% to -14.8% |
| Slowest | 2 / 100 | -33.2% | -39.3% to -11.3% |

Against the throughput winner, 162 of 256 matched requests were slower. The p95 of individual latency ratios was 18.53× and the largest ratio was 41.72×. A small denominator can make an individual ratio large. The slowest absolute completion appears in the table.

Slowest adaptive request was task 4 in block 1, wave 2. It took 1,333.11 ms versus 408.30 ms with fixed-2-100. The largest added delay was 924.80 ms for task 4 in block 1, wave 2.
