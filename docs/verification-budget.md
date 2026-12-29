# How much speculative work can a request afford?

This secondary experiment uses the [measured target branches](verification.md). It is specified separately before evaluating the Shakespeare checkpoint. Its results cannot change the primary decision. The CPU replay makes no latency or physical disk prediction.

Recent work on [activation footprint](https://arxiv.org/abs/2612.32635) studies the effect of shared verification batches on expert cost. The [bandwidth study](https://arxiv.org/abs/2610.34440) explains why reading fewer bytes need not save time. [EVICT](https://arxiv.org/abs/2605.00342) uses a drafter's signals and a cost profile to prune its proposal. [MoE-Spec](https://arxiv.org/abs/2602.16052) limits the eligible expert set. In this experiment, a position demanding an unavailable expert stops with all its descendants. The model always gets every expert it selected for every position that continues.

We ask two questions. Can a verifier bound its extra work even when all guesses are wrong? And with advance knowledge of every correct answer, could choosing different proposal lengths improve the cold load count?

## A hard limit for each request

Each request has its own allowance. It cannot borrow from another request. In one wave every active request contributes one mandatory input. Each of three layers needs two expert ranks. The target produces one guaranteed token and one more for every accepted guess. Start accounting just after the prompt has produced the first token.

Write T for tokens committed since this point and R for all routed ranks spent so far on the request. Require **5R ≤ 36T** after every completed wave, including the last. This caps work at 120% of the ordinary six ranks per output. Use integers throughout.

1. Start with T = R = 0. Reserve six ranks for the mandatory input. Its guaranteed token makes another six units of allowance available, in fifths of a rank.
2. Permit at most floor((36T − 5R + 6) / 30) guesses. A guess reaching all three layers costs 30 fifths. The existing private lookup supplies at most three. Decide the width before examining target routes.
3. Apply the same layer-by-layer coverage rule as in the primary test. Only currently revealed mandatory keys can cover a guess. After the first failure, stop that position and its descendants. Account for two ranks per position that actually ran at each layer, including work on partially processed and incorrect guesses.
4. Verify the surviving prefix against the real target, commit exactly the ordinary greedy choices and update T and R. Check the inequality for each request, even when the cohort shrinks.

To see the guarantee, let g be the allowed guesses. After the wave the spent count is at most R + 6 + 6g. Multiply by five and use 30g ≤ 36T − 5R + 6. The result is at most 36(T + 1), which is at most 36 times the new committed count. The allowance starts nonnegative and remains nonnegative. This limit covers routed ranks. Draft generation, attention, graph execution, KV traffic and rollback have separate costs. A failed or cancelled pass that never commits its guaranteed input is outside the argument.

Compare these fixed rules at 1, 2, 4, 8 and 16 agents. Use the same 64 prompts and output counts as the [original study](verification.md).

* **Spend** uses as much available width as the allowance permits.
* **Save** also limits width to the private matching suffix length minus two. A three-token match qualifies for one guess, a four-token match for two, and longer matches for up to three. This is a heuristic with no guarantee on acceptance.
* **Private save** uses the same limits as save. Each guess must fit the mandatory keys of its own request, while mandatory work can still be shared across the group.

The main secondary comparison is save versus ordinary greedy. Show every rule, its load and range savings, the largest work ratio at any nonempty request prefix, total work and rejection costs. Also show the original unlimited covered policy. Require exact agreement on all outputs and retained routes. If the original prefix parity check fails, report the failure and withhold this replay.

## Perfect acceptance can still cost reads

Consider a pair of requests over three layers. At each layer let A, B and C each stand for two experts. The three sets do not overlap. Both requests first take four ordinary steps using A, with no guesses. The four shared steps cost 24 loads and allow each lane to attempt a guess on its next step.

| Request | Fifth input | Sixth input | Seventh input |
| --- | --- | --- | --- |
| First | A | B | C |
| Second | B | B | C |

At step five the first request has one correct guess. No other step has a guess. Its next input uses B, already covered by the second request. Without speculation the last three waves need 12, 6 and 6 loads. Taking the guess leaves the first request at C while the second is still at B. The last three waves now cost 12, 12 and 6. Every rank is useful and the guess was free in its own wave. Nevertheless the overall cost rose from **48 to 54 loads**. Thus perfect acceptance, unchanged mandatory sets within waves and a hard work cap do not guarantee fewer reads.

## A ceiling for every coverage rule in this experiment

Give an ideal decision maker the entire answer key, including all routes. Retain the existing proposal strings, fixed initial cohorts and one mandatory input per active request in every wave. No skipping an active request, waiting for a later group, changing experts or keeping weights between waves. An ideal choice can take any correct prefix of its proposal if all of its selected experts at every layer occur among that wave's mandatory keys. It can always choose zero guesses.

An incorrect suffix, or one cut in a later layer, cannot improve this ideal schedule. Removing it leaves exactly the same committed outputs and mandatory progress. It contributed no new expert keys under the coverage rule. The measured prefix check ensures that removing it preserves all remaining choices and destinations. Thus the ideal optimization can ignore rejected work and never spends more than greedy on routed ranks.

### Exact solution for up to four requests

A state specifies the next decision index of each request. Form the union of mandatory keys separately in each layer. Charge the cardinality of each union for loads and count runs of up to four adjacent selected IDs for ranges. For each request, find the longest correct prefix covered by those unions. Its possible advances are one through that length plus one. A finished request advances zero.

Try the Cartesian product of advances. Add the current cost to the least possible remaining cost, memoizing by state. The terminal state costs zero. Every nonterminal transition advances at least one index, so this recurrence terminates. Conversely every path is feasible for the ideal verifier. Minimize loads, ranges and waves separately. Their minima may use different paths.

### Lower cost bounds for larger cohorts

Keep a set of possible decision indices for each lane before each wave. Initially each contains just zero. Retain a finished index with an empty key set. Treat the possible indices of different lanes as independent, and allow the index chosen for a peer to differ across layers. This admits extra schedules and can only lower a minimum cost.

At each layer, enumerate the possible mandatory unions by successively adding one possible key set from each lane. There are at most 256 masks for eight experts. The smallest number of selected experts and the smallest number of ranges among these unions lower-bound their respective costs. Enumerate ranges on the full masks because adding a key can bridge a gap.

For a hypothetical advance of lane i, fix its own start index. At each layer ask if **some** union of the other lanes' possible mandatory keys together with its own mandatory keys covers every retained position. Discard an advance only when this necessary condition fails. Carry all other destinations into the next wave. Every actual path remains represented by induction. Add the per-wave minimum costs, and count waves during which at least one lane must remain active. Apply this bound at every agent count and verify it against the exact minima at the three smallest counts.

A lower bound on cost gives an **upper bound on savings** by subtracting the bound from greedy cost and dividing by greedy cost. At eight and 16 agents it can be loose. It may use mutually incompatible schedules in successive waves. Report the gap from the best observed feasible policy. At one lane the relaxation can count the same easy range in two successive waves. Even this case can leave an unattainable gap.

## Reproduce

The [driver](../bench/text_study.py) computes the [causal replay](../bench/verification_budget.py) and [ideal schedules](../bench/branch_oracle.py) after successful branch parity. The [independent tests](../tests/branch_budget.py) generate complete paths per request before combining them, an alternative to exploring joint states. They also check 34,440 width decisions, full rejection, late cuts, the perfect-acceptance counterexample and a four-step sequence where the relaxed range cost is 12 but the exact optimum is 15.

```sh
python3 -B -E -S tests/branch_budget.py
python3 -B -E -S tests/branch_budget.py --live build/llama-branches
python3 -B -E -S tests/branch_budget.py --stored build/runs/language
```

The first command needs only Python. The second uses the independent live target and the Cues fixture. The last checks every cumulative work ratio and all retained outputs of the stored language run. It needs the branch data and no model weights.

A [follow-up bound](path-bounds.md) keeps each request on one continuous path. It also verifies how much a single schedule can save across both cost measures. The search uses only the published branch records.
