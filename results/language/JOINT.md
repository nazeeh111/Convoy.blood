# Can a single schedule save both loads and ranges?

The two [schedule searches](PATHS.md) minimize different costs. Taking the best number from each column would combine two different executions. Here each complete cohort takes one recorded path. Every count on a given row is for that same choice.

**These are feasible schedules with perfect foresight.** They know which guesses will succeed. The [online verifier](VERIFICATION.md) has no such knowledge. The result does not change the decision against a live speculative path.

| Agents | Path choice | Loads | Ranges | Loads saved | Ranges saved | Waves | Accepted guesses |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 4 | Greedy | 7,154 | 3,697 | +0.00% | +0.00% | 496 | 0 |
| 4 | Load search | 6,452 | 3,547 | +9.81% | +4.06% | 485 | 117 |
| 4 | Range search | 6,668 | 3,473 | +6.79% | +6.06% | 481 | 132 |
| 4 | Balanced | 6,668 | 3,473 | +6.79% | +6.06% | 481 | 132 |
| 8 | Greedy | 4,461 | 1,773 | +0.00% | +0.00% | 248 | 0 |
| 8 | Load search | 3,870 | 1,702 | +13.25% | +4.00% | 239 | 259 |
| 8 | Range search | 4,225 | 1,585 | +5.29% | +10.60% | 235 | 197 |
| 8 | Balanced | 4,061 | 1,614 | +8.97% | +8.97% | 235 | 248 |
| 16 | Greedy | 2,517 | 822 | +0.00% | +0.00% | 124 | 0 |
| 16 | Load search | 2,184 | 817 | +13.23% | +0.61% | 120 | 422 |
| 16 | Range search | 2,361 | 732 | +6.20% | +10.95% | 119 | 319 |
| 16 | Balanced | 2,314 | 753 | +8.07% | +8.39% | 119 | 329 |

[All table values](joint.csv) · [All nondominated combinations](frontier.csv) · [Advance paths](prices.json) · [Verifier](../../bench/joint_paths.py)

Each group has two candidate schedules, one from the load search and one from the range search. In a choice string after the letter p, 0 selects the former and 1 the latter. Digits follow ascending first request index. A balanced selection maximizes the smaller relative saving, breaking ties by load count, range count and choice string. After each group we discard paths with costs at least as high in both columns as another retained path. Adding the same remaining groups cannot undo that dominance.

The independent checker revisits every request, projection rank and committed output directly in the real target observations. Every selected path uses 11,904 decoder ranks. None pays for guesses known in advance to be wrong. This is a favorable feasibility test for the original cohort order and lookup strings. It is neither an optimality claim over all possible paths nor a timing or SSD measurement.
