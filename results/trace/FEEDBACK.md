# Can feedback follow a changing transfer cost?

**Recorded routes, synthetic time.** This CPU experiment runs the compiled Blood scheduler with a test host. No inference or storage device is timed. Use the [live measurements](../../docs/adaptive.md) for actual request times.

Across 243 controller runs, the host and an independent event reader accounted for 3,485,430 original rank destinations. In 1 of 27 comparisons, feedback finished the cohort sooner than the fastest fixed setting and matched or beat the best fixed slowest lane. In 18 of 18 cases with delays spread across three matrices it widened and ended at one. A single delayed matrix is a deliberate failure case for this policy. Its entire stall is excluded from voting and the controller stays at one, even when grouping would pay.

The two fixed columns show width / grace in microseconds. Winners are chosen separately for cohort rate and the slowest lane. Positive percentages favor feedback. Ties choose the earliest setting in the grid. Cold groups count multi-key reads in each expensive band. Final waits count deliberate wait calls in the last inexpensive band. Gap is the largest observed number of owner turns between services for a parked request.

| Model | Lanes | Price | Best rate | Best tail | Rate change | Slowest change | Cold groups | Final width | Final waits | Gap |
| --- | ---: | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| olmoe | 1 | startup | 4 / 0 | 4 / 0 | -0.11% | -0.11% | 71 / 69 | 1 | 0 | 1 |
| olmoe | 1 | payload | 2 / 0 | 2 / 0 | -0.13% | -0.13% | 71 / 69 | 1 | 0 | 1 |
| olmoe | 1 | one-stripe | 4 / 0 | 4 / 0 | -6.46% | -6.91% | 0 / 0 | 1 | 0 | 1 |
| olmoe | 4 | startup | 3 / 100 | 3 / 100 | -2.91% | -3.11% | 339 / 421 | 1 | 0 | 4 |
| olmoe | 4 | payload | 2 / 0 | 2 / 0 | -2.94% | -3.11% | 353 / 379 | 1 | 0 | 4 |
| olmoe | 4 | one-stripe | 3 / 100 | 3 / 100 | -18.05% | -22.19% | 0 / 0 | 1 | 0 | 4 |
| olmoe | 16 | startup | 4 / 0 | 4 / 0 | -4.38% | -4.58% | 1979 / 1747 | 1 | 0 | 16 |
| olmoe | 16 | payload | 4 / 100 | 4 / 100 | -6.48% | -6.91% | 1983 / 1933 | 1 | 0 | 16 |
| olmoe | 16 | one-stripe | 4 / 0 | 4 / 0 | -29.25% | -41.43% | 0 / 0 | 1 | 0 | 16 |
| granite | 1 | startup | 4 / 0 | 4 / 0 | -0.30% | -0.30% | 90 / 89 | 1 | 0 | 1 |
| granite | 1 | payload | 4 / 0 | 4 / 0 | -0.03% | -0.03% | 90 / 89 | 1 | 0 | 1 |
| granite | 1 | one-stripe | 4 / 0 | 4 / 0 | -16.11% | -19.20% | 0 / 0 | 1 | 0 | 1 |
| granite | 4 | startup | 4 / 100 | 4 / 100 | -24.78% | -32.57% | 314 / 301 | 1 | 0 | 4 |
| granite | 4 | payload | 4 / 100 | 4 / 100 | -14.78% | -17.09% | 314 / 301 | 1 | 0 | 4 |
| granite | 4 | one-stripe | 4 / 100 | 4 / 100 | -38.15% | -61.56% | 0 / 0 | 1 | 0 | 4 |
| granite | 12 | startup | 4 / 100 | 4 / 100 | -6.38% | -6.84% | 974 / 868 | 1 | 0 | 12 |
| granite | 12 | payload | 3 / 100 | 3 / 100 | -9.08% | -10.11% | 933 / 945 | 1 | 0 | 12 |
| granite | 12 | one-stripe | 4 / 100 | 4 / 100 | -47.76% | -91.90% | 0 / 0 | 1 | 0 | 12 |
| language | 1 | startup | 2 / 0 | 2 / 0 | -0.64% | -0.65% | 2 / 3 | 1 | 0 | 1 |
| language | 1 | payload | 2 / 0 | 2 / 0 | -0.02% | -0.02% | 2 / 3 | 1 | 0 | 1 |
| language | 1 | one-stripe | 2 / 0 | 2 / 0 | -3.71% | -3.86% | 0 / 0 | 1 | 0 | 1 |
| language | 4 | startup | 2 / 0 | 2 / 0 | -7.23% | -7.79% | 3 / 0 | 1 | 0 | 4 |
| language | 4 | payload | 2 / 0 | 2 / 0 | +3.69% | +3.56% | 3 / 0 | 1 | 0 | 4 |
| language | 4 | one-stripe | 2 / 0 | 2 / 0 | -13.09% | -15.06% | 0 / 0 | 1 | 0 | 4 |
| language | 16 | startup | 4 / 0 | 4 / 0 | -8.04% | -7.91% | 52 / 43 | 1 | 0 | 12 |
| language | 16 | payload | 4 / 0 | 4 / 0 | -7.02% | -8.07% | 43 / 37 | 1 | 0 | 12 |
| language | 16 | one-stripe | 4 / 0 | 4 / 0 | -47.69% | -90.33% | 0 / 0 | 1 | 0 | 16 |

[Every lane and band](feedback.json) · [Protocol and limitations](../../docs/controller-replay.md#changes-at-equal-progress)
