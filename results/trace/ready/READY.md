# Immediate groups on recorded routes

**Synthetic time, real routing choices.** The production executable first reproduced every field of the 612 [earlier runs](../ordered/feedback.json) in matched blocks. Each block also ran one new policy. Independent Python predictions matched 25,130,376 ordered events for 9,294,480 rank destinations across all 648 runs.

At multiple lanes, immediate grouping improved simulated rate without a longer slowest completion against ordinary feedback in **18 of 24** cases. Across all lane counts it beat the best fixed rate while matching or improving the best fixed maximum in **7 of 36**. The fixed winners are selected separately for the two measures. The new policy also uses layer preference throughout and drains parked hits before eviction. These results cannot isolate the effect of one change.

Positive percentages favor the new policy. Immediate counts transfers wider than the current stall-based width. Batches include all expert reads. Waits count deliberate calls and gap counts owner turns. One-lane controls cannot create an immediate group. The four prices vary how much time a transfer takes and which matrix pays it. They do not model a particular storage device.

| Model | Lanes | Price | Immediate | Batches | Waits | Gap | Rate vs feedback | Slowest vs feedback | Rate vs fixed | Slowest vs fixed |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| olmoe | 1 | startup | 0 | 3,942 | 0 | 1 | +0.00% | +0.00% | -0.11% | -0.11% |
| olmoe | 1 | payload | 0 | 3,942 | 0 | 1 | +0.00% | +0.00% | -0.13% | -0.13% |
| olmoe | 1 | one-stripe | 0 | 3,942 | 0 | 1 | +0.00% | +0.00% | -0.11% | -0.11% |
| olmoe | 1 | rotating | 0 | 4,096 | 0 | 1 | +0.00% | +0.00% | -6.46% | -6.91% |
| olmoe | 4 | startup | 91 | 14,319 | 1 | 4 | -5.78% | -6.30% | -9.53% | -10.60% |
| olmoe | 4 | payload | 63 | 14,478 | 0 | 4 | -1.62% | -1.77% | -2.16% | -2.24% |
| olmoe | 4 | one-stripe | 91 | 14,319 | 0 | 4 | -3.93% | -4.13% | -9.53% | -10.59% |
| olmoe | 4 | rotating | 846 | 14,459 | 0 | 4 | +25.32% | +20.15% | -9.52% | -10.66% |
| olmoe | 16 | startup | 4,326 | 30,264 | 0 | 16 | +29.44% | +22.67% | +7.22% | +6.68% |
| olmoe | 16 | payload | 4,301 | 31,657 | 0 | 16 | +14.33% | +12.49% | -19.52% | -24.23% |
| olmoe | 16 | one-stripe | 4,326 | 30,264 | 0 | 16 | +29.44% | +22.67% | +7.22% | +6.68% |
| olmoe | 16 | rotating | 7,476 | 29,308 | 0 | 16 | +276.01% | +73.44% | +13.71% | +12.06% |
| granite | 1 | startup | 0 | 2,089 | 0 | 1 | +0.00% | +0.00% | -0.30% | -0.30% |
| granite | 1 | payload | 0 | 2,089 | 0 | 1 | +0.00% | +0.00% | -0.03% | -0.03% |
| granite | 1 | one-stripe | 0 | 2,089 | 0 | 1 | +0.00% | +0.00% | -0.30% | -0.30% |
| granite | 1 | rotating | 0 | 2,304 | 0 | 1 | +0.00% | +0.00% | -16.11% | -19.20% |
| granite | 4 | startup | 1 | 8,417 | 0 | 4 | +1.74% | +1.65% | -23.44% | -30.32% |
| granite | 4 | payload | 6 | 8,463 | 0 | 4 | -0.05% | -0.05% | -14.82% | -17.10% |
| granite | 4 | one-stripe | 1 | 8,417 | 0 | 4 | +1.75% | +1.66% | -23.44% | -30.32% |
| granite | 4 | rotating | 4 | 9,184 | 0 | 4 | +0.04% | +0.03% | -38.12% | -61.51% |
| granite | 12 | startup | 1,182 | 13,327 | 2 | 12 | +81.42% | +45.19% | -2.71% | -1.95% |
| granite | 12 | payload | 1,267 | 13,048 | 1 | 12 | +25.65% | +20.79% | +8.67% | +8.42% |
| granite | 12 | one-stripe | 1,324 | 13,572 | 0 | 12 | +14.57% | +12.73% | -26.39% | -35.80% |
| granite | 12 | rotating | 2,458 | 14,422 | 0 | 12 | +211.94% | +67.97% | -29.18% | -41.06% |
| language | 1 | startup | 0 | 133 | 0 | 1 | +0.00% | +0.00% | -0.64% | -0.65% |
| language | 1 | payload | 0 | 133 | 0 | 1 | +0.00% | +0.00% | -0.02% | -0.02% |
| language | 1 | one-stripe | 0 | 137 | 0 | 1 | +0.00% | +0.00% | -2.51% | -2.57% |
| language | 1 | rotating | 0 | 139 | 0 | 1 | +0.00% | +0.00% | -3.71% | -3.86% |
| language | 4 | startup | 2 | 328 | 2 | 4 | +2.83% | +2.75% | -1.10% | -1.11% |
| language | 4 | payload | 4 | 326 | 6 | 4 | -2.34% | -2.40% | -1.23% | -1.25% |
| language | 4 | one-stripe | 10 | 379 | 0 | 4 | -2.81% | -1.86% | -10.06% | -10.07% |
| language | 4 | rotating | 24 | 380 | 0 | 4 | +4.93% | +5.64% | -10.49% | -10.61% |
| language | 16 | startup | 48 | 916 | 0 | 14 | +9.57% | +8.81% | +0.03% | +0.03% |
| language | 16 | payload | 29 | 841 | 4 | 9 | +1.18% | +0.60% | -1.42% | -1.56% |
| language | 16 | one-stripe | 104 | 918 | 0 | 14 | +27.64% | +22.11% | +0.03% | +0.03% |
| language | 16 | rotating | 106 | 918 | 0 | 14 | +117.12% | +54.18% | +0.03% | +0.03% |

[Additional runs](ready.json) · [Controls](../ordered/FEEDBACK.md) · [Clocks](../../../docs/controller-replay.md) · [Live results](../../adaptive/ready/REPORT.md)
