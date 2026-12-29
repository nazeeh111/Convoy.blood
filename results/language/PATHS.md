# How much room is left for an ideal verifier?

This is an offline optimization with full knowledge of the correct target decisions. Every retained input must fit that wave's mandatory expert union in every layer. The lower end of each savings interval comes from complete feasible schedules. The upper end comes from a price certificate. No online algorithm is assumed to know which guesses will succeed.

[Derivation](../../docs/path-bounds.md) · [Certificate](prices.json) · [Totals](paths.csv) · [Every group](path-groups.csv) · [Original replay](BUDGET.md)

| Agents | Objective | Greedy | Old floor | New floor | Feasible cost | Exact | Best fixed rule | Savings interval |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 4 | loads | 7,154 | 5,010 | 5,798 | 6,452 | 6,268 | 6,601 | 9.81% to 18.95% |
| 4 | ranges | 3,697 | 2,682 | 3,024 | 3,473 | 3,373 | 3,552 | 6.06% to 18.20% |
| 8 | loads | 4,461 | 2,720 | 3,258 | 3,870 | — | 3,928 | 13.25% to 26.97% |
| 8 | ranges | 1,773 | 1,210 | 1,355 | 1,585 | — | 1,696 | 10.60% to 23.58% |
| 16 | loads | 2,517 | 1,586 | 1,837 | 2,184 | — | 2,217 | 13.23% to 27.02% |
| 16 | ranges | 822 | 622 | 665 | 732 | — | 801 | 10.95% to 19.10% |

The exact four-agent search is a cross-check. Its answer must lie inside the independently computed interval for each group. At eight and 16 agents the larger search leaves uncertainty. The fixed rule column takes the best of the same five rules in the [work study](BUDGET.md) over all groups for that count and objective. A feasible schedule may use a different initial rule in each group before improving one request at a time.

Minimize logical loads and ranges separately. One schedule need not attain both minima. The measured drafts, original cohort order, no-idling rule and lack of cache retention limit the result. No claim about physical reads or throughput follows.
