# What did online feedback add beyond fixed ordering?

**Recorded routes, simulated prices.** Before each launch, a separate Python model predicted the full sequence of waits, reads, original ranks, dispatches and releases. All 23,840,281 events matched the compiled Blood executable byte for byte, across 612 runs and 8,778,120 rank destinations. This replay uses no weights or real I/O.

Feedback finished sooner than the fastest fixed policy and matched or improved the best fixed maximum in **1 of 36** comparisons. Each comparison now includes eight cyclic and eight deadline-constrained fixed settings. The two winners are chosen independently. Each label gives order, width and grace in microseconds.

Width increased and returned to one in 27 of 27 cases with corroborated delays, including 9 of 9 when the same matrix incurred the entire delay. Rotating the cost to a different matrix on every read never earned a wider read or a deliberate wait. This is a failure mode when the rotating delays represent real bottlenecks.

Positive changes favor feedback. Cold groups count multi-key loads in each expensive band. Final waits count deliberate wait calls in the last inexpensive band. Gap is the largest observed number of owner turns between services for one parked request.

| Model | Lanes | Price | Best rate | Best maximum | Rate change | Slowest change | Cold groups | Final width | Final waits | Gap |
| --- | ---: | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| olmoe | 1 | startup | cyclic 4 / 0 | cyclic 4 / 0 | -0.11% | -0.11% | 71 / 69 | 1 | 0 | 1 |
| olmoe | 1 | payload | cyclic 2 / 0 | cyclic 2 / 0 | -0.13% | -0.13% | 71 / 69 | 1 | 0 | 1 |
| olmoe | 1 | one-stripe | cyclic 4 / 0 | cyclic 4 / 0 | -0.11% | -0.11% | 71 / 69 | 1 | 0 | 1 |
| olmoe | 1 | rotating | cyclic 4 / 0 | cyclic 4 / 0 | -6.46% | -6.91% | 0 / 0 | 1 | 0 | 1 |
| olmoe | 4 | startup | layer 3 / 0 | layer 3 / 0 | -3.98% | -4.04% | 414 / 514 | 1 | 0 | 4 |
| olmoe | 4 | payload | layer 4 / 0 | cyclic 2 / 0 | -0.54% | -0.46% | 410 / 429 | 1 | 0 | 4 |
| olmoe | 4 | one-stripe | layer 3 / 0 | layer 3 / 0 | -5.83% | -6.20% | 432 / 480 | 1 | 0 | 4 |
| olmoe | 4 | rotating | layer 3 / 0 | layer 3 / 0 | -27.80% | -38.60% | 0 / 0 | 1 | 0 | 4 |
| olmoe | 16 | startup | layer 3 / 100 | layer 3 / 100 | -17.17% | -20.68% | 1692 / 1538 | 1 | 0 | 16 |
| olmoe | 16 | payload | layer 3 / 0 | layer 3 / 0 | -29.61% | -41.96% | 1978 / 1650 | 1 | 0 | 16 |
| olmoe | 16 | one-stripe | layer 3 / 100 | layer 3 / 100 | -17.17% | -20.68% | 1692 / 1538 | 1 | 0 | 16 |
| olmoe | 16 | rotating | layer 3 / 100 | layer 3 / 100 | -69.76% | -231.10% | 0 / 0 | 1 | 0 | 16 |
| granite | 1 | startup | cyclic 4 / 0 | cyclic 4 / 0 | -0.30% | -0.30% | 90 / 89 | 1 | 0 | 1 |
| granite | 1 | payload | cyclic 4 / 0 | cyclic 4 / 0 | -0.03% | -0.03% | 90 / 89 | 1 | 0 | 1 |
| granite | 1 | one-stripe | cyclic 4 / 0 | cyclic 4 / 0 | -0.30% | -0.30% | 90 / 89 | 1 | 0 | 1 |
| granite | 1 | rotating | cyclic 4 / 0 | cyclic 4 / 0 | -16.11% | -19.20% | 0 / 0 | 1 | 0 | 1 |
| granite | 4 | startup | cyclic 4 / 100 | cyclic 4 / 100 | -24.75% | -32.50% | 313 / 302 | 1 | 0 | 4 |
| granite | 4 | payload | cyclic 4 / 100 | cyclic 4 / 100 | -14.78% | -17.05% | 314 / 303 | 1 | 0 | 4 |
| granite | 4 | one-stripe | cyclic 4 / 100 | cyclic 4 / 100 | -24.76% | -32.52% | 313 / 301 | 1 | 0 | 4 |
| granite | 4 | rotating | cyclic 4 / 100 | cyclic 4 / 100 | -38.15% | -61.56% | 0 / 0 | 1 | 0 | 4 |
| granite | 12 | startup | layer 4 / 0 | layer 4 / 0 | -46.37% | -86.00% | 589 / 931 | 1 | 0 | 12 |
| granite | 12 | payload | layer 4 / 100 | layer 4 / 100 | -13.52% | -15.61% | 605 / 749 | 1 | 0 | 12 |
| granite | 12 | one-stripe | layer 4 / 0 | layer 4 / 0 | -35.76% | -55.61% | 824 / 444 | 1 | 0 | 12 |
| granite | 12 | rotating | layer 4 / 0 | layer 4 / 0 | -77.30% | -340.35% | 0 / 0 | 1 | 0 | 12 |
| language | 1 | startup | cyclic 2 / 0 | cyclic 2 / 0 | -0.64% | -0.65% | 2 / 3 | 1 | 0 | 1 |
| language | 1 | payload | cyclic 2 / 0 | cyclic 2 / 0 | -0.02% | -0.02% | 2 / 3 | 1 | 0 | 1 |
| language | 1 | one-stripe | cyclic 2 / 0 | cyclic 2 / 0 | -2.51% | -2.57% | 1 / 1 | 1 | 0 | 1 |
| language | 1 | rotating | cyclic 2 / 0 | cyclic 2 / 0 | -3.71% | -3.86% | 0 / 0 | 1 | 0 | 1 |
| language | 4 | startup | layer 4 / 0 | layer 4 / 0 | -3.82% | -3.98% | 16 / 2 | 1 | 0 | 4 |
| language | 4 | payload | layer 4 / 0 | layer 4 / 0 | +1.14% | +1.12% | 16 / 0 | 1 | 0 | 4 |
| language | 4 | one-stripe | layer 4 / 0 | layer 4 / 0 | -7.46% | -8.06% | 12 / 0 | 1 | 0 | 4 |
| language | 4 | rotating | layer 4 / 0 | layer 4 / 0 | -14.69% | -17.22% | 0 / 0 | 1 | 0 | 4 |
| language | 16 | startup | layer 4 / 0 | layer 4 / 0 | -8.71% | -9.63% | 39 / 37 | 1 | 0 | 15 |
| language | 16 | payload | layer 2 / 0 | layer 2 / 0 | -2.57% | -2.17% | 42 / 36 | 1 | 0 | 12 |
| language | 16 | one-stripe | layer 4 / 0 | layer 4 / 0 | -21.64% | -28.35% | 41 / 37 | 1 | 0 | 16 |
| language | 16 | rotating | layer 4 / 0 | layer 4 / 0 | -53.93% | -118.18% | 0 / 0 | 1 | 0 | 16 |

[All runs](feedback.json) · [Controller and clocks](../../../docs/controller-replay.md#changes-at-equal-progress) · [Original filtered controller](../FEEDBACK.md)
