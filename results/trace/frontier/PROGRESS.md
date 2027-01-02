# What if the least advanced eligible request goes first?

Replay every prompt and generated input from the two pinned pretrained route sources. Each wave starts with eight empty slots. The compiled Blood scheduler matched its independent model on **8,599,673 events** in 103 additional runs. The disk reserve stopped collection after row 103. The final 53 short runs are CPU predictions only. All full histories were verified in Blood. These are synthetic clocks with actual expert selections. No weights, logits, SSD or HTTP times enter this table.

## Full uneven histories

Compare the previous immediate grouping policy (Nearby) with the same feedback and progress priority (Progress). The two fixed controls use width four and zero grace. The full-history comparison uses the cost-per-read scenario and does not search for the best fixed width. Lower is better for all times. The total sums waves. Request latencies start at each request's own arrival.

| Model | Policy | Loads | Batches | Total ms | p95 ms | Worst ms | Last prompt ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| olmoe | Nearby | 362,255 | 257,485 | 21,946.72 | 7,900.45 | 7,902.62 | 217.58 |
| olmoe | Progress | 307,720 | 188,535 | 19,360.01 | 7,072.41 | 7,072.78 | 217.58 |
| olmoe | Fixed nearby | 362,497 | 247,086 | 21,883.97 | 8,230.28 | 8,235.94 | 217.27 |
| olmoe | Fixed progress | 307,482 | 181,939 | 19,358.31 | 7,072.86 | 7,072.90 | 217.27 |
| granite | Nearby | 23,528 | 16,537 | 1,170.16 | 1,162.89 | 1,162.89 | 204.57 |
| granite | Progress | 17,944 | 11,333 | 829.16 | 828.69 | 828.69 | 190.19 |
| granite | Fixed nearby | 21,472 | 13,169 | 979.40 | 978.71 | 978.71 | 188.64 |
| granite | Fixed progress | 18,088 | 10,237 | 826.91 | 826.48 | 826.48 | 188.79 |

### How the dispatches changed

The [order audit](../../../docs/frontier.md) rescored the exact dispatch streams. Each pair below shows Nearby → Progress. Perfect group replacement keeps simultaneous residency. Perfect scalar replacement keeps the key order alone. Alignment is the same for both.

| Model and first request | Peak lead | Prefixes over three | Grouped optimum | Scalar optimum | Aligned |
| --- | ---: | ---: | ---: | ---: | ---: |
| olmoe 1 | 45 → 2 | 1,977 → 0 | 145,816 → 116,670 | 144,384 → 114,546 | 94,875 |
| olmoe 17 | 68 → 2 | 2,007 → 0 | 137,691 → 115,883 | 136,217 → 114,019 | 94,485 |
| olmoe 33 | 66 → 3 | 2,041 → 0 | 56,411 → 51,919 | 56,176 → 51,759 | 48,966 |
| granite 1 | 51 → 2 | 402 → 0 | 21,490 → 15,844 | 21,202 → 15,554 | 10,502 |

## Prompt and first four decoder inputs

Compare adaptive progress with cyclic, nearby and progress fixed orders at widths one through four and wait ceilings of 0 and 100 μs. Each metric uses its own best of 24 fixed controls. The final column compares total time with the earlier immediate grouping policy. Negative is better.

| Model | Price | Total vs fixed | p95 vs fixed | Worst vs fixed | Last prompt vs fixed | Total vs Nearby |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| olmoe | startup | +0.60% | +0.57% | +0.59% | +0.74% | -8.05% |
| granite | startup | +1.20% | +1.73% | +1.73% | +1.29% | -14.15% |
| olmoe | payload | +0.42% | +0.67% | +0.68% | +0.79% | -12.06% |
| granite | payload | +0.05% | +0.25% | +0.25% | +0.42% | -26.36% |
| olmoe | rotating | +0.71% | +0.57% | +0.59% | +0.74% | -18.73% |
| granite | rotating | +1.20% | +1.73% | +1.73% | +1.29% | -14.15% |
| olmoe | warm | +0.31% | +0.24% | +0.30% | +0.65% | -0.78% |
| granite | warm | +0.59% | +1.73% | +1.73% | +1.09% | -1.20% |

Progress won **0 of 8** comparisons against the fixed winners on total time without a p95 or maximum regression. The short and full studies share input positions. Do not pool them. These traces informed the policy design. Independent replication remains open.

[Protocol and losses](../../../docs/progress.md) · [New controls](progress.json) · [Earlier controls](../prompts/COMPARISON.md) · [Earlier order](whole.json) · [New order](advanced.json)
