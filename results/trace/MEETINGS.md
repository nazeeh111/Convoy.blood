# Sharing across generated positions

A cold load serves only ranks that are ready at the same time. No weights survive the load. The position limit applies to consumers of that load. The optimizer can see the future. See the [rules and proof](../../docs/meeting-bound.md), [all windows](meetings.csv) and [pair calculations by cohort](pairs.csv).

## One position of separation

The denominator is the number of loads with all requests aligned. Lower counts are better. The schedule column gives a verified feasible count. The floor combines independent key counts with pairwise order constraints. Savings fall between the two percentages in the interval column. At two requests the endpoints agree. The last column shows the looser savings ceiling when keys are considered in isolation.

| Model | Requests | Cohorts | Aligned | Schedule | Floor | Possible additional saving | Keys alone |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| OLMoE | 1 | 36 | 147,456 | 147,456 | 147,456 | 0.00% | 0.00% |
| OLMoE | 2 | 18 | 134,090 | 131,181 | 131,181 | 2.17% | 5.10% |
| OLMoE | 4 | 9 | 111,568 | 109,260 | 101,315 | 2.07% to 9.19% | 11.91% |
| OLMoE | 8 | 4 | 74,256 | 73,295 | 60,059 | 1.29% to 19.12% | 19.12% |
| OLMoE | 12 | 3 | 67,449 | 66,700 | 52,063 | 1.11% to 22.81% | 22.81% |
| OLMoE | 16 | 2 | 49,540 | 49,379 | 37,655 | 0.32% to 23.99% | 23.99% |
| Granite | 1 | 12 | 27,648 | 27,648 | 27,648 | 0.00% | 0.00% |
| Granite | 2 | 6 | 21,799 | 21,308 | 21,308 | 2.25% | 7.93% |
| Granite | 4 | 3 | 15,783 | 15,542 | 13,619 | 1.53% to 13.71% | 16.01% |
| Granite | 8 | 1 | 6,942 | 6,878 | 5,402 | 0.92% to 22.18% | 22.18% |
| Granite | 12 | 1 | 7,806 | 7,806 | 6,083 | 0.00% to 22.07% | 22.07% |

Counts are summed before computing percentages. Cohorts are disjoint at each concurrency. Different concurrencies can exclude different incomplete tails. A zero in the schedule column's implied saving does not exclude a better schedule with three or more lanes.

## Wider offsets

The following are savings attained by the selected offline schedule. The two-request solution is exact. Larger groups use the same menu of two-way partitions for all windows. Only the primary window above uses the extra pairwise floor.

| Model | Requests | Same position only | Within 1 | Within 2 | Within 4 |
| --- | ---: | ---: | ---: | ---: | ---: |
| OLMoE | 1 | 0.00% | 0.00% | 0.00% | 0.00% |
| OLMoE | 2 | 0.00% | 2.17% | 3.17% | 4.29% |
| OLMoE | 4 | 0.00% | 2.07% | 2.84% | 3.56% |
| OLMoE | 8 | 0.00% | 1.29% | 1.58% | 2.05% |
| OLMoE | 12 | 0.00% | 1.11% | 1.12% | 1.12% |
| OLMoE | 16 | 0.00% | 0.32% | 0.32% | 0.32% |
| Granite | 1 | 0.00% | 0.00% | 0.00% | 0.00% |
| Granite | 2 | 0.00% | 2.25% | 3.06% | 3.17% |
| Granite | 4 | 0.00% | 1.53% | 1.53% | 1.53% |
| Granite | 8 | 0.00% | 0.92% | 0.92% | 0.92% |
| Granite | 12 | 0.00% | 0.00% | 0.00% | 0.00% |

These are logical expert loads. There is no time model, retained cache, speculation, range merging, engine measurement or physical device counter in these results.
