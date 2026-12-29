# What did the rejected guesses cost?

The target evaluated 5,583 passes for 1,984 decode decisions. At 1,255 decisions a private suffix match supplied a draft. Across all proposal widths, the verifier removed 3,599 tentative KV suffixes and recorded 76,026 ordered rank destinations.

[Design and limitations](../../docs/verification.md) · [All measured branches](branches.jsonl) · [Prefix checks](branches.json)

The canonical pass disagreed with the independent run 0 times. There were 0 truncated passes differing from the corresponding prefix of the widest pass and 0 passes with a disagreement on retained work.

## Cold replay from real target branches

Each setting emits 1,984 new tokens after the first token of each prompt. Loads count distinct expert groups per layer and wave with a cold start. Ranges count runs of up to four adjacent groups per matrix. Ranks count all required expert computations. Rejected-only loads are the difference from the union of the actually committed positions within the same waves. They include any work spent on prefixes later cut by the budget.

[All 25 profiles and counters](verification.csv)

| Agents | Policy | Waves | Accepted guesses | Cut | Rejected | Loads | Rejected-only loads | Ranges | Ranks |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | greedy | 1,984 | 0 | 0 | 0 | 11,904 | 0 | 10,363 | 11,904 |
| 1 | full | 1,377 | 607 | 0 | 1,376 | 14,613 | 4,035 | 8,770 | 20,160 |
| 1 | private | 1,978 | 6 | 3,575 | 2 | 11,868 | 0 | 10,327 | 12,060 |
| 1 | covered | 1,978 | 6 | 3,575 | 2 | 11,868 | 0 | 10,327 | 12,060 |
| 1 | one_extra | 1,934 | 50 | 3,322 | 90 | 12,467 | 778 | 10,409 | 13,760 |
| 2 | greedy | 992 | 0 | 0 | 0 | 9,857 | 0 | 6,802 | 11,904 |
| 2 | full | 746 | 607 | 0 | 1,376 | 10,938 | 2,351 | 5,311 | 20,160 |
| 2 | private | 992 | 6 | 3,575 | 2 | 9,903 | 0 | 6,814 | 12,060 |
| 2 | covered | 986 | 37 | 3,443 | 18 | 9,585 | 0 | 6,671 | 12,698 |
| 2 | one_extra | 931 | 206 | 2,616 | 211 | 9,432 | 630 | 6,214 | 14,524 |
| 4 | greedy | 496 | 0 | 0 | 0 | 7,154 | 0 | 3,697 | 11,904 |
| 4 | full | 408 | 607 | 0 | 1,376 | 7,189 | 1,114 | 2,790 | 20,160 |
| 4 | private | 496 | 6 | 3,575 | 2 | 7,177 | 0 | 3,692 | 12,060 |
| 4 | covered | 488 | 142 | 2,956 | 122 | 6,601 | 0 | 3,558 | 14,144 |
| 4 | one_extra | 461 | 361 | 1,680 | 575 | 6,668 | 477 | 3,249 | 16,690 |
| 8 | greedy | 248 | 0 | 0 | 0 | 4,461 | 0 | 1,773 | 11,904 |
| 8 | full | 220 | 607 | 0 | 1,376 | 4,284 | 445 | 1,411 | 20,160 |
| 8 | private | 248 | 6 | 3,575 | 2 | 4,461 | 0 | 1,768 | 12,060 |
| 8 | covered | 239 | 292 | 2,142 | 379 | 3,928 | 0 | 1,696 | 15,868 |
| 8 | one_extra | 232 | 523 | 751 | 934 | 4,096 | 251 | 1,564 | 18,450 |
| 16 | greedy | 124 | 0 | 0 | 0 | 2,517 | 0 | 822 | 11,904 |
| 16 | full | 114 | 607 | 0 | 1,376 | 2,373 | 162 | 704 | 20,160 |
| 16 | private | 124 | 6 | 3,575 | 2 | 2,522 | 0 | 819 | 12,060 |
| 16 | covered | 119 | 477 | 1,099 | 737 | 2,217 | 0 | 807 | 17,738 |
| 16 | one_extra | 116 | 592 | 150 | 1,270 | 2,327 | 125 | 729 | 19,802 |

## Decision

The covered policy lets speculative positions use only the experts already selected by the active requests' mandatory tokens. The wave schedule itself changes. Private coverage allows only the mandatory keys of the same request. One extra permits one additional expert per layer across the active requests. A cut stops the suffix even if a later guess would have been correct.

| Agents | Loads saved | Ranges saved | Extra ranks | Passed |
| ---: | ---: | ---: | ---: | --- |
| 8 | +11.95% | +4.34% | +33.30% | no |
| 16 | +11.92% | +1.82% | +49.01% | no |

The replay missed the predeclared gate. The coverage rule stays in the research code. The pass criteria require at least 5% fewer loads and ranges, no additional keys within a layer and at most 20% more rank work at both counts. This is a cold logical I/O test. It makes no claim about a change in wall time, cache misses or SSD reads.
