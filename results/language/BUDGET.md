# Can a verifier limit wasted work?

Each profile emits 1,984 greedy tokens after prefill. Every request gets the same mandatory progress as a one-token call and can accept up to three guesses. A saved load is one fewer distinct expert needed in a cold layer and wave. Ranges group up to four adjacent experts. Only the experts selected by mandatory inputs in that wave are allowed.

[Design and derivation](../../docs/verification-budget.md) · [Measured branches](VERIFICATION.md) · [Policy totals](budget.csv) · [Cost bounds](ceilings.csv) · [All cohorts](cohorts.csv)

## Work at every request prefix

Spend makes the largest offer the work allowance permits. Save also requires longer matches for longer offers. Private save admits only experts already present in the same request. Covered has no work cap. All four use exactly the target's original ordered ranks for retained positions.

| Agents | Rule | Accepted | Rejected | Cut | Loads saved | Ranges saved | Extra ranks | Worst prefix overhead |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | covered | 6 | 2 | 3575 | +0.30% | +0.35% | +1.31% | 16.67% |
| 1 | spend | 6 | 2 | 2628 | +0.30% | +0.35% | +1.18% | 11.11% |
| 1 | save | 6 | 1 | 1470 | +0.30% | +0.35% | +0.60% | 11.11% |
| 1 | private_save | 6 | 1 | 1470 | +0.30% | +0.35% | +0.60% | 11.11% |
| 2 | covered | 37 | 18 | 3443 | +2.76% | +1.93% | +6.67% | 100.00% |
| 2 | spend | 32 | 15 | 2195 | +2.65% | +1.87% | +5.09% | 17.95% |
| 2 | save | 27 | 7 | 1311 | +2.10% | +1.56% | +3.39% | 14.29% |
| 2 | private_save | 6 | 1 | 1470 | -0.47% | -0.18% | +0.60% | 11.11% |
| 4 | covered | 142 | 122 | 2956 | +7.73% | +3.76% | +18.82% | 200.00% |
| 4 | spend | 125 | 69 | 1332 | +7.45% | +3.92% | +10.18% | 20.00% |
| 4 | save | 112 | 30 | 890 | +5.72% | +3.33% | +6.64% | 20.00% |
| 4 | private_save | 6 | 1 | 1470 | -0.32% | +0.14% | +0.60% | 11.11% |
| 8 | covered | 292 | 379 | 2142 | +11.95% | +4.34% | +33.30% | 300.00% |
| 8 | spend | 224 | 149 | 637 | +8.41% | +2.37% | +12.87% | 20.00% |
| 8 | save | 209 | 77 | 527 | +8.11% | +2.26% | +8.84% | 20.00% |
| 8 | private_save | 6 | 1 | 1470 | +0.00% | +0.28% | +0.60% | 11.11% |
| 16 | covered | 477 | 737 | 1099 | +11.92% | +1.82% | +49.01% | 300.00% |
| 16 | spend | 306 | 195 | 255 | +6.28% | +0.97% | +12.95% | 20.00% |
| 16 | save | 312 | 118 | 225 | +7.43% | +2.55% | +8.20% | 20.00% |
| 16 | private_save | 6 | 1 | 1470 | -0.20% | +0.36% | +0.60% | 11.11% |

All 28,371 completed request steps under the capped rules stayed within the 20% rank limit. This count includes repeated inputs across policies and agent counts. The worst prefix uses each request's own cumulative work divided by six times its own committed tokens. A negative saving means higher cost. Withheld guesses were never offered. Cuts include work partially executed before a layer veto. Rejections include every position in a verified suffix discarded after a wrong guess.

## Cold cost with perfect foresight

The exact search evaluated 19,785 nonterminal cohort states at one, two and four agents. At eight and 16, the relaxation permits incompatible choices across layers and waves. Its lower cost bound is an upper bound on savings. A gap is room left by a bound, with no guarantee that a better policy exists.

| Agents | Metric | Greedy | Lowest observed | Rule | Cost floor | Method | Savings ceiling | Gap |
| ---: | --- | ---: | ---: | --- | ---: | --- | ---: | ---: |
| 1 | loads | 11,904 | 11,868 | covered | 11,868 | exact | 0.30% | 0 |
| 1 | ranges | 10,363 | 10,327 | covered | 10,327 | exact | 0.35% | 0 |
| 1 | waves | 1,984 | 1,978 | covered | 1,978 | exact | 0.30% | 0 |
| 2 | loads | 9,857 | 9,585 | covered | 9,503 | exact | 3.59% | 82 |
| 2 | ranges | 6,802 | 6,671 | covered | 6,649 | exact | 2.25% | 22 |
| 2 | waves | 992 | 986 | covered | 984 | exact | 0.81% | 2 |
| 4 | loads | 7,154 | 6,601 | covered | 6,268 | exact | 12.38% | 333 |
| 4 | ranges | 3,697 | 3,552 | spend | 3,373 | exact | 8.76% | 179 |
| 4 | waves | 496 | 487 | spend | 463 | exact | 6.65% | 24 |
| 8 | loads | 4,461 | 3,928 | covered | 2,720 | relaxed | 39.03% | 1,208 |
| 8 | ranges | 1,773 | 1,696 | covered | 1,210 | relaxed | 31.75% | 486 |
| 8 | waves | 248 | 239 | covered | 221 | relaxed | 10.89% | 18 |
| 16 | loads | 2,517 | 2,217 | covered | 1,586 | relaxed | 36.99% | 631 |
| 16 | ranges | 822 | 801 | save | 622 | relaxed | 24.33% | 179 |
| 16 | waves | 124 | 119 | covered | 114 | relaxed | 8.06% | 5 |

The lowest observed cost uses one fixed rule over all cohorts at a given agent count. Ties keep the first rule in the CSV. Each cost is minimized separately. The ideal verifier can discard every failed proposal before spending ranks because it already knows the answers. An online implementation has no such information.

This is a secondary CPU replay. It leaves the original decision on live implementation unchanged. The calculation excludes drafting, attention, KV operations, cache retention, queueing and physical I/O. Fewer cold loads can still take longer.
