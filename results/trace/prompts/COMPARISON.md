# How does immediate grouping handle prompt work?

The compiled scheduler and independent replay matched **18,773,431 events** in 376 runs, including 13,670,784 rank destinations across repeated workloads. Every scheduled request received service within one turn per lane. These are recorded expert selections and synthetic clocks. There is no token generation, hardware timing or physical read measurement here.

## All recorded positions

Each wave starts with eight empty slots. These four waves run the adaptive policy once under the cost-per-read clock. The last OLMoE wave has four requests and twelve vacant lanes.

| Source | Requests | Positions | Ranks | Loads | Shared | Two prompts | Two decoders | Mixed | Single repeat |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| olmoe | 16 | 2,318 | 296,704 | 154,838 | 46,149 | 1,013 | 45,136 | 0 | 60 |
| olmoe | 16 | 2,158 | 276,224 | 146,927 | 44,018 | 1,006 | 43,012 | 0 | 66 |
| olmoe | 4 | 591 | 75,648 | 60,490 | 5,218 | 585 | 4,630 | 3 | 1,138 |
| granite | 12 | 354 | 67,968 | 23,528 | 7,307 | 1,326 | 5,952 | 48 | 263 |

A shared load served at least two requests. Prompt, decoder and mixed columns can overlap. A single repeat served multiple positions of only one request. Two decoder consumers alone cannot establish distinct generated text.

## Prompt and first four decoder inputs

Use the entire prompt and exactly four recorded decoder inputs from each request. Compare cyclic and deadline order, widths one through four and grace of 0 or 100 μs. Each fixed column uses its own winner across the 16 settings. The other control uses stall feedback alone. All times start at the same simulated arrivals.

Negative differences favor immediate grouping. A win means a strictly shorter total time and no increase at p95 or the slowest request. Last prompt reports the separate maximum time to finish prompt ranks. It excludes sampling and HTTP delivery.

| Source | Price | Total vs fixed | p95 vs fixed | Slowest vs fixed | Last prompt vs fixed | Total vs feedback | Slowest vs feedback |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| olmoe | startup | +5.20% | +0.57% | +0.37% | +0.74% | -10.93% | -13.41% |
| granite | startup | +17.82% | +15.96% | +15.96% | +38.72% | +13.17% | +11.30% |
| olmoe | payload | +9.86% | +0.66% | +0.51% | +0.79% | -8.43% | -9.97% |
| granite | payload | +35.87% | +34.26% | +34.26% | +65.26% | +30.94% | +29.61% |
| olmoe | rotating | +19.15% | +0.57% | +0.37% | +0.74% | -42.03% | -41.09% |
| granite | rotating | +17.82% | +15.96% | +15.96% | +38.72% | -59.65% | -60.34% |
| olmoe | warm | +1.01% | +0.18% | +0.57% | +0.49% | -3.57% | -5.53% |
| granite | warm | +1.54% | +2.80% | +2.80% | +4.28% | -1.50% | +0.92% |

Immediate grouping won **0 of 8** comparisons against the fixed winners and **5 of 8** against stall feedback alone. The times are unrounded for this count.

## Concurrency

These are prefixes of the first wave with the cost-per-read clock. The fixed control uses deadline order, width four and zero grace. It need not be the strongest setting at a given concurrency. Differences compare immediate grouping with this one control.

| Source | Lanes | Ranks | Total | Slowest | Shared loads | Largest gap in turns |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| olmoe | 1 | 2,688 | +2.93% | +2.93% | 0 | 1 |
| olmoe | 2 | 6,272 | +6.58% | +6.24% | 0 | 2 |
| olmoe | 3 | 9,600 | +35.48% | +35.48% | 318 | 3 |
| olmoe | 4 | 12,928 | +11.03% | +11.31% | 690 | 4 |
| olmoe | 5 | 17,024 | -3.44% | -2.93% | 1,350 | 5 |
| olmoe | 6 | 21,120 | +14.23% | +14.59% | 1,168 | 6 |
| olmoe | 7 | 23,680 | -18.09% | -16.05% | 1,187 | 7 |
| olmoe | 8 | 26,368 | +34.56% | +31.87% | 1,791 | 8 |
| olmoe | 9 | 29,568 | +32.76% | +30.59% | 1,902 | 9 |
| olmoe | 10 | 32,128 | +22.94% | +20.49% | 1,679 | 10 |
| olmoe | 11 | 34,688 | +0.02% | +0.51% | 1,748 | 11 |
| olmoe | 12 | 37,248 | +0.87% | -0.26% | 1,862 | 12 |
| olmoe | 13 | 42,112 | +0.34% | +0.47% | 2,043 | 13 |
| olmoe | 14 | 45,184 | +0.37% | +0.37% | 2,246 | 14 |
| olmoe | 15 | 48,128 | +0.56% | +0.72% | 2,366 | 15 |
| olmoe | 16 | 51,328 | +0.30% | +0.37% | 2,464 | 16 |
| granite | 1 | 2,880 | +3.96% | +3.96% | 0 | 1 |
| granite | 2 | 5,568 | -21.09% | -20.71% | 274 | 2 |
| granite | 3 | 9,024 | +2.50% | +2.63% | 5 | 3 |
| granite | 4 | 12,096 | +49.15% | +49.30% | 229 | 4 |
| granite | 5 | 14,976 | -26.72% | -24.81% | 901 | 5 |
| granite | 6 | 17,472 | +56.36% | +52.97% | 1,665 | 6 |
| granite | 7 | 20,736 | +14.20% | +14.60% | 1,663 | 7 |
| granite | 8 | 23,616 | +9.97% | +10.25% | 1,450 | 8 |
| granite | 9 | 28,032 | +28.27% | +25.39% | 1,716 | 9 |
| granite | 10 | 32,640 | -1.22% | -1.25% | 2,271 | 10 |
| granite | 11 | 36,480 | +28.04% | +26.61% | 2,006 | 11 |
| granite | 12 | 40,320 | +17.82% | +15.96% | 2,468 | 12 |

See [the method and limitations](../../../docs/prompt-traces.md), [totals by policy](summary.csv), [fixed winners and controls](effects.csv) and the runs for [whole requests](whole.json), [starts](starts.json) and [concurrency](levels.json).
