# Recorded routes through the compiled Blood scheduler

The same executable used for serving processed **8,855,808 rank destinations** across 486 cohort runs. The test compared 22,197,855 ordered events with an independent CPU simulation. The events identify every logical transfer, consumer rank and dispatch boundary. Each job also passed a check of every symbolic source address in its slot.

All 45 comparable configurations in the [previous sweep](sweep.csv) reproduced every published aggregate field. The remaining settings fill in the intermediate agent counts. Repeated runs of a trace do not represent new prompts.

A separate 12-run check feeds all 64 [Shakespeare decoder sequences](../language/reference.json) through the same controller and four cache slots. Across four groups and three policies it checks 35,712 destinations. The offline verifier reconstructs each complete event digest from the published routes, including partial arrival groups.

[How the test works](../../docs/controller-replay.md) · [Cohort records](controller.json) · [Original schedule model](../../bench/sweep_replay.py)

## Staggered arrivals

Every policy has eight slots. The interleaved control serves one owner and one key. Cyclic and sweep both use four-key grouping and eviction assistance. Sweep makes a row urgent after 32 turns. Counts pool all complete disjoint groups at the specified concurrency.

| Model | Agents | Interleaved loads | Cyclic loads | Sweep loads | Cyclic ranges | Sweep ranges | Sweep gap / limit |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| olmoe | 1 | 147,456 | 147,456 | 147,456 | 132,773 | 132,773 | 1 / 33 |
| olmoe | 2 | 147,456 | 147,193 | 147,456 | 132,409 | 132,773 | 8 / 34 |
| olmoe | 3 | 147,456 | 141,903 | 147,456 | 124,464 | 132,773 | 16 / 35 |
| olmoe | 4 | 147,456 | 138,751 | 147,456 | 119,487 | 132,773 | 24 / 36 |
| olmoe | 5 | 138,862 | 127,527 | 101,383 | 106,381 | 64,653 | 34 / 37 |
| olmoe | 6 | 139,534 | 129,567 | 96,685 | 106,551 | 57,304 | 35 / 38 |
| olmoe | 7 | 133,162 | 123,835 | 88,335 | 100,341 | 48,554 | 35 / 39 |
| olmoe | 8 | 122,478 | 111,497 | 76,356 | 89,583 | 39,772 | 36 / 40 |
| olmoe | 9 | 132,435 | 124,781 | 81,303 | 98,931 | 40,197 | 36 / 41 |
| olmoe | 10 | 108,495 | 102,720 | 63,805 | 81,359 | 29,696 | 34 / 42 |
| olmoe | 11 | 116,058 | 110,635 | 67,556 | 85,436 | 30,707 | 36 / 43 |
| olmoe | 12 | 129,781 | 121,305 | 68,488 | 94,167 | 29,235 | 35 / 44 |
| olmoe | 13 | 92,180 | 86,514 | 47,627 | 66,339 | 20,011 | 35 / 45 |
| olmoe | 14 | 97,970 | 90,898 | 48,448 | 68,229 | 19,445 | 36 / 46 |
| olmoe | 15 | 104,466 | 96,293 | 49,287 | 72,122 | 19,463 | 35 / 47 |
| olmoe | 16 | 110,405 | 102,833 | 50,252 | 76,572 | 19,182 | 35 / 48 |
| granite | 1 | 27,648 | 27,648 | 27,648 | 21,999 | 21,999 | 1 / 33 |
| granite | 2 | 27,648 | 27,648 | 27,648 | 21,999 | 21,999 | 8 / 34 |
| granite | 3 | 27,648 | 25,009 | 27,648 | 19,171 | 21,999 | 16 / 35 |
| granite | 4 | 27,648 | 25,832 | 27,648 | 19,784 | 21,999 | 23 / 36 |
| granite | 5 | 23,038 | 18,626 | 18,111 | 12,686 | 12,322 | 33 / 37 |
| granite | 6 | 27,636 | 20,822 | 13,996 | 13,884 | 6,884 | 34 / 38 |
| granite | 7 | 15,225 | 12,557 | 7,137 | 8,920 | 3,078 | 33 / 39 |
| granite | 8 | 16,396 | 14,326 | 7,526 | 9,462 | 3,332 | 34 / 40 |
| granite | 9 | 18,210 | 14,989 | 7,315 | 9,892 | 3,013 | 33 / 41 |
| granite | 10 | 19,407 | 16,480 | 8,778 | 10,634 | 3,760 | 36 / 42 |
| granite | 11 | 20,845 | 17,909 | 8,718 | 11,826 | 3,638 | 34 / 43 |
| granite | 12 | 22,523 | 19,783 | 8,156 | 12,868 | 2,987 | 35 / 44 |

## Transfers and failures

On the cheap-transfer profile the test returned 1,912,404 interrupted calls and 1,089,582 short reads. The scheduler still emitted the expected event streams. Additional small cases repeated identical schedules with and without interruptions. Thirty-two deliberately failed runs stopped during the second matrix stripe. None dispatched a rank using the incomplete weights.

The external input contains only reported expert choices. A deterministic test host supplies graph arrivals, a clock, symbolic bytes and token markers. No model or disk is accessed to compute an expert. These comparisons test the controller and loader. They cannot show answer quality, physical SSD savings or wall-clock speed.
