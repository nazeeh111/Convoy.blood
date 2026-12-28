# Replacement with arrivals on later OLMoE positions

One count per dispatch with most-recent tie breaking met both requirements in **2 of 4** primary comparisons. The predeclared test requires all four. Each comparison covers 32 requests, 1,024 generated positions and 131,072 ranked selections per policy. The same prompts supplied the earlier positions. This is a temporal holdout.

[Design](../../docs/held-out.md) · [Source selection](sources.json) · [Cohort records](holdout.csv)

## Primary comparison

16 requests per cohort, 64 slots, width four. Positive savings mean fewer loads. A positive duration change means a slower worst request. Times are simulation units.

| Starts | Sweep turns | LRU loads | Candidate loads | Saving | LRU slowest | Candidate slowest | Change | Pass |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| burst | 0 | 87,418 | 85,573 | +2.11% | 1,023,014 | 1,004,696 | -1.79% | No |
| burst | 32 | 49,706 | 46,903 | +5.64% | 538,808 | 514,872 | -4.44% | Yes |
| stagger | 0 | 87,838 | 86,281 | +1.77% | 1,028,059 | 1,016,545 | -1.12% | No |
| stagger | 32 | 54,736 | 49,064 | +10.36% | 619,075 | 542,413 | -12.38% | Yes |

## All settings

Loads, ranges and elapsed service units sum over disjoint cohorts. Slowest and turn gap are maxima. Each gap must be at most the number of lanes plus the sweep turns. Every configuration reuses the same set of positions.

| Lanes | Starts | Slots | Width | Sweep turns | Policy | Ranks | Loads | Ranges | Service units | Slowest | Turn gap |
| ---: | --- | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 16 | burst | 64 | 4 | 0 | LRU | 131,072 | 87,418 | 63,015 | 2,035,170 | 1,023,014 | 16 |
| 16 | burst | 64 | 4 | 0 | Frequency + MRU | 131,072 | 85,573 | 63,399 | 2,008,107 | 1,004,696 | 16 |
| 16 | burst | 64 | 4 | 32 | LRU | 131,072 | 49,706 | 18,474 | 1,074,160 | 538,808 | 18 |
| 16 | burst | 64 | 4 | 32 | Frequency + MRU | 131,072 | 46,903 | 18,173 | 1,026,904 | 514,872 | 31 |
| 16 | stagger | 64 | 4 | 0 | LRU | 131,072 | 87,838 | 64,615 | 2,055,141 | 1,028,059 | 16 |
| 16 | stagger | 64 | 4 | 0 | Frequency + MRU | 131,072 | 86,281 | 64,342 | 2,026,847 | 1,016,545 | 16 |
| 16 | stagger | 64 | 4 | 32 | LRU | 131,072 | 54,736 | 24,188 | 1,200,478 | 619,075 | 36 |
| 16 | stagger | 64 | 4 | 32 | Frequency + MRU | 131,072 | 49,064 | 20,336 | 1,079,050 | 542,413 | 36 |
| 1 | stagger | 64 | 4 | 0 | LRU | 131,072 | 131,072 | 117,741 | 3,932,936 | 123,301 | 1 |
| 1 | stagger | 64 | 4 | 0 | Frequency + MRU | 131,072 | 94,568 | 87,237 | 3,104,840 | 108,861 | 1 |
| 4 | stagger | 64 | 4 | 0 | LRU | 131,072 | 120,667 | 106,063 | 2,916,202 | 375,160 | 4 |
| 4 | stagger | 64 | 4 | 0 | Frequency + MRU | 131,072 | 99,873 | 88,378 | 2,441,220 | 308,992 | 4 |
| 8 | stagger | 64 | 4 | 0 | LRU | 131,072 | 105,716 | 85,958 | 2,512,607 | 630,190 | 8 |
| 8 | stagger | 64 | 4 | 0 | Frequency + MRU | 131,072 | 94,385 | 76,141 | 2,253,074 | 565,255 | 8 |
| 16 | stagger | 8 | 4 | 0 | LRU | 131,072 | 102,472 | 75,997 | 2,380,685 | 1,188,924 | 16 |
| 16 | stagger | 8 | 4 | 0 | Frequency + MRU | 131,072 | 100,725 | 74,744 | 2,341,169 | 1,184,408 | 16 |
| 16 | stagger | 64 | 1 | 0 | LRU | 131,072 | 90,845 | 90,845 | 2,312,733 | 1,159,574 | 16 |
| 16 | stagger | 64 | 1 | 0 | Frequency + MRU | 131,072 | 89,744 | 89,744 | 2,285,813 | 1,148,259 | 16 |

The replay checks every lane, layer, token position, rank and expert destination. It excludes wall-clock cache lookup cost, device activity and model evaluation.
