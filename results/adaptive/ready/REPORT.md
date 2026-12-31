# Mixed expert reads in one running server

**Fixed scheduling remains the default.** 288 timed trials completed 13,824 replies. No swap-free hard RAM limit was verified. This comparison alone cannot establish a gain on an out-of-core pretrained model.

Checkpoint SHA-256 `0345eb478bc94ddf6848799b1d8b26682a12f676cad2e50a6b37ff3d0efdc9a4` (1,525,408 bytes). Each trial used 4 slots, planes layout, synchronous compute, batch 32, context 256, up to 6 generated tokens and the same 4 matched blocks. Cache method `F_NOCACHE`. The workload includes both raw prompts and rendered chat. Each timing row has to match the separately audited output text, token counts, prompt lengths, end reasons and total selected rank count.

The HTTP test keeps the same process alive for A, B, A, B. When one group fills all 16 lanes, A and B contain the same ordered tasks. Fixed settings labeled Layer favor the nearest layer within the original lane deadline. Other fixed settings use cyclic order. Feedback can switch between preferences. Adaptive also allows immediate groups when two lanes already have work on one layer. It always favors nearby layers within the original turn limit. It serves parked users of an eviction candidate before replacing it. The stall-based width controls deliberate waiting. Feedback only is a separate adaptive control. It is excluded from all fixed winners. The first half requests reduced caching when supported. The second half uses ordinary caching. Each wave ends at the last completed client response. The direct engine processes the same ordered task list as one inbox under ordinary caching. Its request clock starts at admission. The two scopes have different clocks.

Device operations include all concurrent traffic on the measured drive. A process read byte is an OS accounting unit. An expert load is a logical weight transfer. None measures the others. No result here attributes the drive's physical reads to one process. A dash indicates missing data.

[Interactive matched requests](index.html) · [Server CSV](server.csv) · [Engine CSV](engine.csv) · [Fixed winners](effects.csv) · [All HTTP waves](waves.csv) · [Matched requests](pairs.csv)

Task, block, wave and position numbers start at one. A wave in the engine table marks the original submission group in its one inbox. The source column identifies the HTTP input. Positive extra_ns means the adaptive request took longer than the same task with the fastest fixed configuration. Timing alone cannot identify the cause.

## Streaming HTTP at 8 lanes

| Width / grace in μs | Tasks/h | p95 ms | p99 ms | Slowest ms | Peak RSS MiB | Device reads/token | Expert loads/token | Batches/token |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 / 0 | 30,522 | 1,146.5 | 1,184.3 | 1,296.0 | 25.4 | 109.84 | 3.18 | 3.18 |
| 1 / 100 | 24,457 | 1,723.4 | 1,970.1 | 2,172.9 | 25.0 | 238.16 | 3.00 | 3.00 |
| 2 / 0 | 32,113 | 1,315.2 | 1,494.0 | 1,494.8 | 25.3 | 122.87 | 2.86 | 1.91 |
| 2 / 100 | 25,784 | 1,553.4 | 1,616.7 | 1,617.3 | 25.5 | 253.63 | 2.66 | 1.78 |
| 3 / 0 | 25,993 | 1,474.1 | 1,540.9 | 1,622.4 | 25.3 | 209.56 | 2.81 | 1.61 |
| 3 / 100 | 30,071 | 1,394.8 | 1,435.1 | 1,513.9 | 26.1 | 190.80 | 2.71 | 1.54 |
| 4 / 0 | 27,481 | 1,222.9 | 1,440.5 | 1,462.3 | 25.5 | 273.93 | 2.85 | 1.52 |
| 4 / 100 | 29,897 | 1,412.4 | 1,514.7 | 1,593.4 | 25.6 | 140.76 | 2.74 | 1.41 |
| Layer 1 / 0 | 32,931 | 1,321.5 | 1,360.1 | 1,375.4 | 25.6 | 70.58 | 2.73 | 2.73 |
| Layer 1 / 100 | 27,582 | 1,649.7 | 1,671.5 | 1,673.5 | 25.7 | 249.67 | 2.65 | 2.65 |
| Layer 2 / 0 | 33,596 | 1,150.9 | 1,152.1 | 1,152.1 | 25.5 | 95.78 | 2.61 | 1.71 |
| Layer 2 / 100 | 31,704 | 1,290.0 | 1,313.4 | 1,313.6 | 25.2 | 197.37 | 2.39 | 1.51 |
| Layer 3 / 0 | 35,321 | 1,381.5 | 1,407.7 | 1,430.5 | 26.1 | 167.90 | 2.62 | 1.38 |
| Layer 3 / 100 | 31,071 | 1,754.2 | 1,773.0 | 1,858.2 | 25.6 | 101.15 | 2.43 | 1.24 |
| Layer 4 / 0 | 30,540 | 1,263.5 | 1,339.0 | 1,594.2 | 25.1 | 135.39 | 2.89 | 1.42 |
| Layer 4 / 100 | 30,492 | 1,366.2 | 1,576.2 | 1,666.7 | 25.6 | 155.83 | 2.40 | 1.07 |
| Feedback only | 29,703 | 2,365.0 | 2,582.5 | 2,660.0 | 25.9 | 108.07 | 2.96 | 2.25 |
| **Adaptive** | 32,093 | 1,284.7 | 1,334.9 | 1,384.0 | 25.5 | 211.75 | 2.72 | 1.45 |

### Compared with feedback alone

Throughput +8.0%, p95 improvement +45.7%, slowest improvement +48.0%. The comparison changes layer preference, victim handling and immediate grouping together. It cannot isolate the contribution of one of these changes.

Dropping each matched block in turn put throughput change at -2.3% to +33.2%, p95 improvement at -8.4% to +51.4%, p99 improvement at -16.2% to +52.2% and slowest improvement at -16.2% to +52.2%.

Immediate groups contain more keys than the stall-based width at issue time. An extra key is one key above that width. Only observed, contiguous demand can qualify. Times sum all matching wave durations, or whole inboxes in the engine.

| Part | Policy | Time ms | Loads | Batches | Layer turns | Immediate groups | Extra keys | Wait calls |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| First half | Feedback only | 7,785.1 | 952 | 499 | 498 | 0 | 0 | 6 |
| First half | Adaptive | 6,568.0 | 1,045 | 550 | 619 | 50 | 122 | 6 |
| Second half | Feedback only | 7,728.5 | 1,325 | 1,227 | 102 | 0 | 0 | 0 |
| Second half | Adaptive | 7,790.2 | 1,045 | 563 | 739 | 209 | 382 | 0 |

### Compared with the best fixed value for each measure

Positive numbers favor feedback. Each omission removes the same block for every arm, then selects the best fixed setting again.

| Measure | Winning fixed width / grace | Adaptive advantage | Range after dropping one block |
| --- | --- | ---: | ---: |
| Throughput | Layer 3 / 0 | -9.1% | -17.8% to -2.4% |
| p95 | 1 / 0 | -12.1% | -24.7% to -2.0% |
| p99 | Layer 2 / 0 | -15.9% | -29.8% to -10.3% |
| Slowest | Layer 2 / 0 | -20.1% | -29.8% to -10.3% |

Against the throughput winner, 73 of 128 matched requests were slower. The p95 of individual latency ratios was 1.86× and the largest ratio was 2.68×. A small denominator can make an individual ratio large. The slowest absolute completion appears in the table.

Slowest adaptive request was task 14 in block 4, wave 2. It took 1,383.99 ms versus 752.17 ms with deadline-3-0. The largest added delay was 631.82 ms for task 14 in block 4, wave 2.

### Did the server react to the change?

Process read bytes in the first half were at least twice those in the second half in 72 of 72 trials. The adaptive width moved in both directions in 4 of 4 blocks. 4 of 4 blocks passed the full transition check. That requires grouped reads during early stalls, a later fast window, a final width of one and no wait calls in the final wave.

| Block | Wave | Process read MiB | Read batches | Groups | Final width | Wait calls | Wait ms | Slowest ms |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1 A | 11.22 | 88 | 31 | 4 | 1 | 0.12 | 1145.0 |
| 1 | 2 B | 9.84 | 73 | 36 | 4 | 0 | 0.00 | 720.5 |
| 1 | 3 A | 1.08 | 72 | 39 | 1 | 0 | 0.00 | 1098.2 |
| 1 | 4 B | 0.00 | 93 | 31 | 1 | 0 | 0.00 | 1270.6 |
| 2 | 1 A | 8.68 | 54 | 38 | 2 | 1 | 0.06 | 277.1 |
| 2 | 2 B | 5.92 | 52 | 20 | 4 | 0 | 0.00 | 783.3 |
| 2 | 3 A | 1.03 | 59 | 38 | 1 | 0 | 0.00 | 741.1 |
| 2 | 4 B | 0.00 | 49 | 17 | 1 | 0 | 0.00 | 481.3 |
| 3 | 1 A | 8.47 | 54 | 32 | 4 | 1 | 0.05 | 454.3 |
| 3 | 2 B | 10.89 | 87 | 36 | 4 | 2 | 0.19 | 516.7 |
| 3 | 3 A | 1.08 | 67 | 37 | 1 | 0 | 0.00 | 909.0 |
| 3 | 4 B | 0.00 | 72 | 30 | 1 | 0 | 0.00 | 970.0 |
| 4 | 1 A | 9.41 | 65 | 34 | 4 | 1 | 0.02 | 1287.2 |
| 4 | 2 B | 10.53 | 77 | 39 | 4 | 0 | 0.00 | 1384.0 |
| 4 | 3 A | 1.05 | 58 | 25 | 1 | 0 | 0.00 | 1289.5 |
| 4 | 4 B | 0.00 | 93 | 29 | 1 | 0 | 0.00 | 1030.7 |

## Direct engine at 8 lanes

| Width / grace in μs | Tasks/h | p95 ms | p99 ms | Slowest ms | Peak RSS MiB | Device reads/token | Expert loads/token | Batches/token |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 / 0 | 68,256 | 896.0 | 997.2 | 997.3 | 24.9 | 31.62 | 4.77 | 4.77 |
| 1 / 100 | 45,887 | 1,027.4 | 1,200.9 | 1,560.6 | 24.7 | 126.28 | 4.29 | 4.29 |
| 2 / 0 | 67,880 | 702.8 | 755.8 | 756.8 | 24.9 | 76.65 | 4.26 | 2.91 |
| 2 / 100 | 57,854 | 906.3 | 907.7 | 941.2 | 25.2 | 93.96 | 3.75 | 2.45 |
| 3 / 0 | 84,220 | 756.5 | 1,010.9 | 1,011.7 | 25.2 | 35.28 | 4.26 | 2.47 |
| 3 / 100 | 51,676 | 908.4 | 1,096.6 | 1,108.8 | 25.1 | 116.25 | 3.57 | 1.96 |
| 4 / 0 | 66,761 | 773.5 | 1,043.9 | 1,056.4 | 24.8 | 86.16 | 4.22 | 2.17 |
| 4 / 100 | 59,690 | 828.2 | 923.3 | 1,057.4 | 25.0 | 50.65 | 3.60 | 1.72 |
| Layer 1 / 0 | 61,830 | 984.8 | 1,095.6 | 1,110.1 | 25.2 | 80.24 | 4.32 | 4.32 |
| Layer 1 / 100 | 48,349 | 1,162.5 | 1,311.2 | 1,311.3 | 24.9 | 124.27 | 3.78 | 3.78 |
| Layer 2 / 0 | 79,928 | 727.3 | 986.7 | 987.7 | 24.6 | 51.86 | 3.92 | 2.59 |
| Layer 2 / 100 | 57,015 | 737.5 | 781.5 | 818.3 | 24.5 | 75.92 | 3.48 | 2.22 |
| Layer 3 / 0 | 56,565 | 781.5 | 830.5 | 956.8 | 24.8 | 70.07 | 3.73 | 2.11 |
| Layer 3 / 100 | 49,860 | 809.0 | 1,004.2 | 1,068.2 | 24.5 | 91.88 | 3.61 | 1.90 |
| Layer 4 / 0 | 71,134 | 1,067.8 | 1,068.5 | 1,068.6 | 24.9 | 45.22 | 4.26 | 2.31 |
| Layer 4 / 100 | 67,866 | 687.2 | 925.9 | 1,084.3 | 25.3 | 89.83 | 3.17 | 1.42 |
| Feedback only | 63,586 | 983.0 | 1,003.9 | 1,285.9 | 24.8 | 89.63 | 5.02 | 4.98 |
| **Adaptive** | 68,189 | 869.7 | 901.5 | 958.1 | 25.5 | 51.53 | 4.00 | 2.49 |

### Compared with feedback alone

Throughput +7.2%, p95 improvement +11.5%, slowest improvement +25.5%. The comparison changes layer preference, victim handling and immediate grouping together. It cannot isolate the contribution of one of these changes.

Dropping each matched block in turn put throughput change at -12.6% to +36.7%, p95 improvement at -41.3% to +28.9%, p99 improvement at +2.5% to +31.9% and slowest improvement at +2.5% to +31.9%.

Immediate groups contain more keys than the stall-based width at issue time. An extra key is one key above that width. Only observed, contiguous demand can qualify. Times sum all matching wave durations, or whole inboxes in the engine.

| Part | Policy | Time ms | Loads | Batches | Layer turns | Immediate groups | Extra keys | Wait calls |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Whole inbox | Feedback only | 7,246.8 | 3,854 | 3,821 | 56 | 0 | 0 | 1 |
| Whole inbox | Adaptive | 6,757.7 | 3,071 | 1,909 | 2,450 | 590 | 1,152 | 0 |

### Compared with the best fixed value for each measure

Positive numbers favor feedback. Each omission removes the same block for every arm, then selects the best fixed setting again.

| Measure | Winning fixed width / grace | Adaptive advantage | Range after dropping one block |
| --- | --- | ---: | ---: |
| Throughput | 3 / 0 | -19.0% | -30.2% to -4.6% |
| p95 | Layer 4 / 100 | -26.6% | -55.9% to -1.8% |
| p99 | 2 / 0 | -19.3% | -31.1% to -19.6% |
| Slowest | 2 / 0 | -26.6% | -31.1% to -19.6% |

Against the throughput winner, 71 of 128 matched requests were slower. The p95 of individual latency ratios was 75.54× and the largest ratio was 126.09×. A small denominator can make an individual ratio large. The slowest absolute completion appears in the table.

Slowest adaptive request was task 8 in block 4, wave 1. It took 958.09 ms versus 498.20 ms with fixed-3-0. The largest added delay was 865.99 ms for task 8 in block 3, wave 2.

## Streaming HTTP at 16 lanes

| Width / grace in μs | Tasks/h | p95 ms | p99 ms | Slowest ms | Peak RSS MiB | Device reads/token | Expert loads/token | Batches/token |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 / 0 | 26,029 | 2,746.3 | 3,313.3 | 3,331.1 | 36.2 | 249.73 | 2.12 | 2.12 |
| 1 / 100 | 27,988 | 2,376.1 | 2,643.6 | 2,758.8 | 35.5 | 295.29 | 2.05 | 2.05 |
| 2 / 0 | 34,312 | 2,029.7 | 2,475.2 | 2,475.7 | 36.9 | 254.89 | 1.80 | 1.15 |
| 2 / 100 | 33,009 | 2,571.4 | 2,958.0 | 2,979.6 | 35.9 | 210.37 | 1.73 | 1.10 |
| 3 / 0 | 37,085 | 2,268.3 | 2,417.8 | 2,536.8 | 36.9 | 225.95 | 1.87 | 0.97 |
| 3 / 100 | 32,045 | 2,947.7 | 3,232.5 | 3,239.0 | 35.1 | 194.88 | 1.70 | 0.85 |
| 4 / 0 | 31,747 | 2,717.3 | 3,221.7 | 3,493.2 | 36.6 | 248.08 | 1.86 | 0.87 |
| 4 / 100 | 32,367 | 2,270.0 | 2,364.0 | 2,507.6 | 35.6 | 205.23 | 1.80 | 0.81 |
| Layer 1 / 0 | 31,283 | 2,614.6 | 2,797.2 | 2,806.9 | 35.2 | 264.61 | 1.62 | 1.62 |
| Layer 1 / 100 | 30,461 | 2,721.4 | 2,920.3 | 2,943.3 | 35.0 | 267.00 | 1.54 | 1.54 |
| Layer 2 / 0 | 35,080 | 2,199.1 | 2,519.0 | 2,593.6 | 36.9 | 264.28 | 1.50 | 0.92 |
| Layer 2 / 100 | 35,737 | 2,153.0 | 2,791.9 | 2,892.6 | 36.7 | 224.70 | 1.47 | 0.89 |
| Layer 3 / 0 | 27,176 | 7,233.0 | 7,760.0 | 7,777.0 | 36.7 | 247.28 | 1.55 | 0.73 |
| Layer 3 / 100 | 35,058 | 2,235.7 | 2,258.1 | 2,263.6 | 37.0 | 232.35 | 1.49 | 0.69 |
| Layer 4 / 0 | 32,968 | 2,945.3 | 3,382.5 | 3,402.6 | 35.0 | 173.39 | 1.57 | 0.66 |
| Layer 4 / 100 | 36,190 | 1,975.8 | 2,009.7 | 2,175.9 | 35.4 | 192.57 | 1.50 | 0.56 |
| Feedback only | 27,504 | 4,571.2 | 4,968.4 | 5,092.0 | 36.4 | 306.27 | 1.86 | 1.46 |
| **Adaptive** | 33,464 | 2,260.6 | 2,348.9 | 2,496.2 | 36.7 | 236.88 | 1.55 | 0.67 |

### Compared with feedback alone

Throughput +21.7%, p95 improvement +50.5%, slowest improvement +51.0%. The comparison changes layer preference, victim handling and immediate grouping together. It cannot isolate the contribution of one of these changes.

Dropping each matched block in turn put throughput change at +2.3% to +32.2%, p95 improvement at +1.9% to +50.6%, p99 improvement at -2.0% to +55.5% and slowest improvement at -4.3% to +55.6%.

Immediate groups contain more keys than the stall-based width at issue time. An extra key is one key above that width. Only observed, contiguous demand can qualify. Times sum all matching wave durations, or whole inboxes in the engine.

| Part | Policy | Time ms | Loads | Batches | Layer turns | Immediate groups | Extra keys | Wait calls |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| First half | Feedback only | 17,041.3 | 1,146 | 596 | 538 | 0 | 0 | 1 |
| First half | Adaptive | 12,137.2 | 1,119 | 454 | 517 | 128 | 267 | 3 |
| Second half | Feedback only | 16,467.0 | 1,712 | 1,648 | 86 | 0 | 0 | 0 |
| Second half | Adaptive | 15,402.8 | 1,266 | 568 | 745 | 306 | 626 | 0 |

### Compared with the best fixed value for each measure

Positive numbers favor feedback. Each omission removes the same block for every arm, then selects the best fixed setting again.

| Measure | Winning fixed width / grace | Adaptive advantage | Range after dropping one block |
| --- | --- | ---: | ---: |
| Throughput | 3 / 0 | -9.8% | -18.4% to -5.6% |
| p95 | Layer 4 / 100 | -14.4% | -24.6% to -13.7% |
| p99 | Layer 4 / 100 | -16.9% | -21.6% to -10.6% |
| Slowest | Layer 4 / 100 | -14.7% | -22.0% to -4.0% |

Against the throughput winner, 159 of 256 matched requests were slower. The p95 of individual latency ratios was 4.17× and the largest ratio was 6.02×. A small denominator can make an individual ratio large. The slowest absolute completion appears in the table.

Slowest adaptive request was task 9 in block 2, wave 4. It took 2,496.23 ms versus 1,439.06 ms with fixed-3-0. The largest added delay was 1,662.48 ms for task 11 in block 3, wave 1.

### Did the server react to the change?

Process read bytes in the first half were at least twice those in the second half in 72 of 72 trials. The adaptive width moved in both directions in 4 of 4 blocks. 4 of 4 blocks passed the full transition check. That requires grouped reads during early stalls, a later fast window, a final width of one and no wait calls in the final wave.

| Block | Wave | Process read MiB | Read batches | Groups | Final width | Wait calls | Wait ms | Slowest ms |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1 A | 8.07 | 54 | 37 | 1 | 0 | 0.00 | 1220.6 |
| 1 | 2 B | 7.50 | 56 | 40 | 4 | 0 | 0.00 | 1320.3 |
| 1 | 3 A | 0.92 | 78 | 43 | 1 | 0 | 0.00 | 2048.7 |
| 1 | 4 B | 0.00 | 69 | 33 | 1 | 0 | 0.00 | 2176.2 |
| 2 | 1 A | 8.86 | 49 | 38 | 4 | 1 | 7.71 | 1098.3 |
| 2 | 2 B | 8.38 | 51 | 39 | 4 | 0 | 0.00 | 853.7 |
| 2 | 3 A | 1.05 | 68 | 37 | 1 | 0 | 0.00 | 2055.0 |
| 2 | 4 B | 0.00 | 63 | 37 | 1 | 0 | 0.00 | 2496.2 |
| 3 | 1 A | 8.58 | 61 | 37 | 4 | 0 | 0.00 | 1993.9 |
| 3 | 2 B | 8.42 | 63 | 42 | 4 | 1 | 0.02 | 1275.6 |
| 3 | 3 A | 0.92 | 70 | 38 | 1 | 0 | 0.00 | 1440.2 |
| 3 | 4 B | 0.00 | 90 | 50 | 1 | 0 | 0.00 | 1412.4 |
| 4 | 1 A | 9.20 | 59 | 39 | 4 | 0 | 0.00 | 2262.7 |
| 4 | 2 B | 8.48 | 61 | 39 | 2 | 1 | 0.75 | 2112.0 |
| 4 | 3 A | 0.97 | 57 | 39 | 1 | 0 | 0.00 | 1810.3 |
| 4 | 4 B | 0.00 | 73 | 46 | 1 | 0 | 0.00 | 1963.7 |

## Direct engine at 16 lanes

| Width / grace in μs | Tasks/h | p95 ms | p99 ms | Slowest ms | Peak RSS MiB | Device reads/token | Expert loads/token | Batches/token |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 / 0 | 74,917 | 1,233.7 | 1,575.0 | 1,578.4 | 35.3 | 82.39 | 3.40 | 3.40 |
| 1 / 100 | 83,699 | 1,219.4 | 1,227.9 | 1,228.7 | 35.9 | 79.34 | 3.06 | 3.06 |
| 2 / 0 | 88,690 | 1,048.2 | 1,209.1 | 1,341.2 | 35.4 | 56.13 | 2.76 | 1.80 |
| 2 / 100 | 60,572 | 1,238.9 | 1,441.4 | 1,576.2 | 35.4 | 113.23 | 2.62 | 1.69 |
| 3 / 0 | 86,622 | 1,795.4 | 1,974.0 | 1,976.5 | 36.2 | 85.31 | 2.94 | 1.60 |
| 3 / 100 | 81,867 | 1,009.0 | 1,143.2 | 1,160.7 | 36.3 | 45.14 | 2.43 | 1.22 |
| 4 / 0 | 75,889 | 1,024.9 | 1,281.8 | 1,406.4 | 35.4 | 98.04 | 2.76 | 1.30 |
| 4 / 100 | 65,727 | 1,245.7 | 1,336.2 | 1,384.1 | 35.3 | 112.19 | 2.43 | 1.09 |
| Layer 1 / 0 | 76,199 | 1,143.8 | 1,287.3 | 1,480.7 | 35.6 | 106.83 | 2.62 | 2.62 |
| Layer 1 / 100 | 84,334 | 1,176.1 | 1,273.6 | 1,365.2 | 34.7 | 82.64 | 2.40 | 2.40 |
| Layer 2 / 0 | 75,903 | 1,121.1 | 1,271.8 | 1,301.6 | 35.3 | 90.09 | 2.24 | 1.45 |
| Layer 2 / 100 | 80,754 | 1,189.4 | 1,706.3 | 1,714.7 | 36.5 | 62.63 | 2.26 | 1.39 |
| Layer 3 / 0 | 74,401 | 1,263.1 | 1,593.3 | 1,638.9 | 35.8 | 66.73 | 2.52 | 1.36 |
| Layer 3 / 100 | 80,474 | 1,088.6 | 1,107.3 | 1,301.1 | 35.5 | 59.03 | 2.00 | 0.99 |
| Layer 4 / 0 | 95,864 | 1,437.0 | 1,578.2 | 1,645.2 | 35.8 | 80.11 | 2.47 | 1.17 |
| Layer 4 / 100 | 88,738 | 1,004.1 | 1,033.5 | 1,085.1 | 35.7 | 65.29 | 2.14 | 0.89 |
| Feedback only | 79,267 | 1,055.0 | 1,290.7 | 1,474.1 | 35.1 | 73.83 | 3.40 | 3.39 |
| **Adaptive** | 106,760 | 1,109.9 | 1,493.5 | 1,493.8 | 34.8 | 48.26 | 2.56 | 1.41 |

### Compared with feedback alone

Throughput +34.7%, p95 improvement -5.2%, slowest improvement -1.3%. The comparison changes layer preference, victim handling and immediate grouping together. It cannot isolate the contribution of one of these changes.

Dropping each matched block in turn put throughput change at +18.4% to +62.5%, p95 improvement at -33.6% to +28.9%, p99 improvement at -34.2% to +38.4% and slowest improvement at -32.0% to +35.5%.

Immediate groups contain more keys than the stall-based width at issue time. An extra key is one key above that width. Only observed, contiguous demand can qualify. Times sum all matching wave durations, or whole inboxes in the engine.

| Part | Policy | Time ms | Loads | Batches | Layer turns | Immediate groups | Extra keys | Wait calls |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Whole inbox | Feedback only | 11,626.5 | 5,228 | 5,205 | 48 | 0 | 0 | 1 |
| Whole inbox | Adaptive | 8,632.4 | 3,934 | 2,160 | 2,957 | 861 | 1,772 | 0 |

### Compared with the best fixed value for each measure

Positive numbers favor feedback. Each omission removes the same block for every arm, then selects the best fixed setting again.

| Measure | Winning fixed width / grace | Adaptive advantage | Range after dropping one block |
| --- | --- | ---: | ---: |
| Throughput | Layer 4 / 0 | +11.4% | +0.4% to +20.7% |
| p95 | Layer 4 / 100 | -10.5% | -55.1% to +18.5% |
| p99 | Layer 4 / 100 | -44.5% | -62.0% to +22.9% |
| Slowest | Layer 4 / 100 | -37.7% | -53.4% to +12.4% |

Against the throughput winner, 104 of 256 matched requests were slower. The p95 of individual latency ratios was 13.19× and the largest ratio was 26.66×. A small denominator can make an individual ratio large. The slowest absolute completion appears in the table.

Slowest adaptive request was task 4 in block 1, wave 1. It took 1,493.75 ms versus 1,116.71 ms with deadline-4-0. The largest added delay was 914.62 ms for task 2 in block 4, wave 4.
