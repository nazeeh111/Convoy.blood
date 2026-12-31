# Which requests force a trade-off?

This is an analysis of recorded completion times. No model runs during this check. The same fixed policy must handle every input in a comparison. A positive advantage means adaptive had a smaller worst median paired delay. Raw slowest completions appear below.

| Scope | Lanes | Best fixed for delay | Fixed ms | Adaptive ms | Advantage ms | Advantage after omitting one block, ms |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| HTTP | 8 | fixed-2-0 | 424.064 | 420.676 | 3.388 | -127.408 to 21.096 |
| Engine | 8 | deadline-2-0 | 170.623 | 405.440 | -234.817 | -340.509 to -47.163 |
| HTTP | 16 | deadline-2-0 | 405.642 | 596.451 | -190.810 | -219.769 to -65.639 |
| Engine | 16 | deadline-4-0 | 86.853 | 48.952 | 37.900 | -60.281 to 64.300 |

For each input, compare two policies at matching positions in each block. Average repeated visits within a block and take the median of the signed differences between blocks. Keep HTTP halves separate. The engine has one inbox. For each policy take its largest median delay over inputs, conditions and individual fixed rivals. The fixed limit is the lowest such value across all tested fixed policies. Recompute it after omitting each block. When a task disappears entirely after an omission, exclude it from that comparison.

This exploratory measure does not replace throughput, p95, p99 or the maximum, and cannot qualify a policy for promotion. The observed differences can include host interference. They say nothing about untested fixed settings.

Fixed names give the order, width and allowed wait in microseconds. The fixed prefix means cyclic order, or the explicit sweep if configured. The deadline prefix means layer preference within the original lane limit. Task and block IDs start at one. Omitted block zero means the pooled comparison. CSV times are exact nanoseconds, written as fractions where needed.

In proof.csv, `pooled` covers the full comparison. Rows marked `all` cover the full comparison and its omissions. Each row shows one task where a fixed policy lost at least the displayed limit to another fixed control. A zero limit follows from comparison with the policy itself. It needs no witness rows.

[Limits and omissions](limits.csv) · [One witness per fixed policy and comparison](proof.csv)

## HTTP at 8 lanes

Task **2** in the second half had the largest adaptive delay. It took 420.676 ms longer than with fixed-3-100 at the median over 4 matched blocks.

Smallest set of task numbers proving the pooled fixed limit · **2, 4, 6, 7, 9**. Across the full comparison and every block omission together, the smallest set is **2, 4, 5, 6, 8, 9, 12**. The pooled data contain 16 distinct tasks and 32 task conditions. Minimum block count per condition · 4.

Keep the full workload. These task numbers identify observations to inspect in context. Submitting just these tasks would change which requests compete for the same experts.

| Policy | Tasks/h | p95 ms | Slowest ms |
| --- | ---: | ---: | ---: |
| adaptive | 32,093.0 | 1,284.733 | 1,383.988 |
| fixed-2-0 | 32,112.7 | 1,315.174 | 1,494.764 |
| deadline-3-0 | 35,320.7 | 1,381.450 | 1,430.515 |

## Engine at 8 lanes

Task **8** in the engine inbox had the largest adaptive delay. It took 405.440 ms longer than with fixed-3-0 at the median over 4 matched blocks.

Smallest set of task numbers proving the pooled fixed limit · **15, 16**. Across the full comparison and every block omission together, the smallest set is **1, 4, 5, 6, 7, 9, 15**. The pooled data contain 16 distinct tasks and 16 task conditions. Minimum block count per condition · 4.

Keep the full workload. These task numbers identify observations to inspect in context. Submitting just these tasks would change which requests compete for the same experts.

| Policy | Tasks/h | p95 ms | Slowest ms |
| --- | ---: | ---: | ---: |
| adaptive | 68,188.8 | 869.668 | 958.091 |
| deadline-2-0 | 79,928.4 | 727.284 | 987.680 |
| fixed-3-0 | 84,219.7 | 756.484 | 1,011.703 |

## HTTP at 16 lanes

Task **14** in the first half had the largest adaptive delay. It took 596.451 ms longer than with fixed-3-0 at the median over 4 matched blocks.

Smallest set of task numbers proving the pooled fixed limit · **1, 8, 15**. Across the full comparison and every block omission together, the smallest set is **3, 4, 7, 8, 10, 13, 15**. The pooled data contain 16 distinct tasks and 32 task conditions. Minimum block count per condition · 4.

Keep the full workload. These task numbers identify observations to inspect in context. Submitting just these tasks would change which requests compete for the same experts.

| Policy | Tasks/h | p95 ms | Slowest ms |
| --- | ---: | ---: | ---: |
| adaptive | 33,464.0 | 2,260.642 | 2,496.230 |
| deadline-2-0 | 35,079.7 | 2,199.082 | 2,593.618 |
| fixed-3-0 | 37,084.6 | 2,268.298 | 2,536.824 |

## Engine at 16 lanes

Task **10** in the engine inbox had the largest adaptive delay. It took 48.952 ms longer than with fixed-2-0 at the median over 4 matched blocks.

Smallest set of task numbers proving the pooled fixed limit · **10, 13**. Across the full comparison and every block omission together, the smallest set is **1, 3, 7, 11, 13, 15**. The pooled data contain 16 distinct tasks and 16 task conditions. Minimum block count per condition · 4.

Keep the full workload. These task numbers identify observations to inspect in context. Submitting just these tasks would change which requests compete for the same experts.

| Policy | Tasks/h | p95 ms | Slowest ms |
| --- | ---: | ---: | ---: |
| adaptive | 106,760.2 | 1,109.939 | 1,493.750 |
| deadline-4-0 | 95,863.6 | 1,436.979 | 1,645.240 |
