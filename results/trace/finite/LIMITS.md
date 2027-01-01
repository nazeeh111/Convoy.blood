# How many expert loads can reordering still save?

The pair calculation tightened the previous floor in **93 of 112 cohorts**. It evaluated 1,108 pair grids with 195,016,004 cells, including repeated pairs at different concurrency levels. These are offline bounds on real routes with eight empty slots per cohort. They contain no timings or physical disk measurements.

With two OLMoE requests at a time, **at most 235 loads** can be saved over the aligned optimum across the prompt and first four decoder inputs. The same argument leaves 26,623 loads open on the 16-lane decoder suffixes. Pairwise constraints can be loose with many simultaneous consumers.

Each line sums disjoint complete cohorts at the given concurrency. The new floor takes the strongest bound separately for each cohort before adding. The aligned value is an attainable upper bound with optimal cache replacement while the requests advance by row. LRU uses the same aligned order with least-recently-used replacement. The last column is the largest possible further reduction from the aligned optimum, divided by that optimum.

| Inputs | Model | Lanes | Tighter | Earlier floor | New floor | Aligned | LRU | Still open |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| starts | olmoe | 2 | 18/18 | 27,359 | 28,214 | 28,449 | 29,025 | 0.83% |
| starts | olmoe | 4 | 0/9 | 15,853 | 15,853 | 17,361 | 17,649 | 8.69% |
| starts | olmoe | 8 | 0/4 | 7,683 | 7,683 | 8,966 | 9,094 | 14.31% |
| starts | olmoe | 16 | 0/2 | 4,056 | 4,056 | 5,023 | 5,087 | 19.25% |
| starts | granite | 2 | 6/6 | 9,774 | 10,368 | 10,495 | 10,687 | 1.21% |
| starts | granite | 4 | 1/3 | 5,484 | 5,560 | 6,398 | 6,494 | 13.10% |
| starts | granite | 8 | 0/1 | 1,862 | 1,862 | 2,261 | 2,293 | 17.65% |
| starts | granite | 12 | 0/1 | 2,129 | 2,129 | 2,783 | 2,815 | 23.50% |
| suffix | olmoe | 2 | 18/18 | 104,225 | 120,743 | 129,914 | 134,090 | 7.06% |
| suffix | olmoe | 4 | 9/9 | 68,832 | 78,848 | 109,480 | 111,568 | 27.98% |
| suffix | olmoe | 8 | 4/4 | 35,492 | 40,965 | 73,328 | 74,256 | 44.13% |
| suffix | olmoe | 16 | 2/2 | 19,496 | 22,453 | 49,076 | 49,540 | 54.25% |
| suffix | granite | 2 | 6/6 | 17,370 | 20,292 | 21,295 | 21,799 | 4.71% |
| suffix | granite | 4 | 3/3 | 10,294 | 11,922 | 15,531 | 15,783 | 23.24% |
| suffix | granite | 8 | 1/1 | 3,626 | 4,247 | 6,858 | 6,942 | 38.07% |
| suffix | granite | 12 | 1/1 | 4,034 | 4,595 | 7,722 | 7,806 | 40.49% |
| whole | olmoe | 2 | 18/18 | 393,998 | 465,229 | 500,749 | 517,863 | 7.09% |
| whole | granite | 2 | 6/6 | 26,246 | 30,284 | 31,772 | 32,486 | 4.68% |

Starts includes all prompt rows followed by the first four recorded decoder inputs. Suffix skips those positions, then uses 32 inputs for OLMoE or 12 for Granite. Whole uses every recorded row, including unequal endings. Each study keeps the recorded order and the full final prompt layer. Rows from separate studies overlap. Do not add them together.

The earlier floor was already stronger for many prompt cohorts. All 16 first-wave OLMoE lanes include repeated early expert choices. A credit for every pair touching one load does not require all the choices that maximized those credits to be simultaneously possible.

[Definitions and proof](../../../docs/load-limits.md) · [Cohort totals](summary.csv) · [Individual bounds](runs.json) · [Archive revisions](../sources.json)
