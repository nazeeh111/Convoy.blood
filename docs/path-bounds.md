# Bounds that keep each request on a continuous path

This is a follow-up to the [per-request work study](verification-budget.md). The first relaxation gave each layer of each wave its own choice of the requests' positions. Even one lane exposed the problem. Two consecutive waves could both take credit for the same cheap step. Here we keep a request's **complete path** through its greedy continuation while still allowing some impossible combinations across requests. A second search constructs feasible schedules. Together the two calculations bracket the best possible cold load count.

The input is the same [measured target tree](../results/language/branches.jsonl) of private suffix matches. The method assumes exact parity of retained predictions and ordered ranks across truncated passes. It cannot be applied after a failed prefix check. Everything in this analysis uses advance knowledge of accepted guesses. No part of the search can be used as an online speed estimate.

## What a valid schedule must pay

Use the same fixed groups, except that the new calculation focuses on four, eight and 16 agents. All requests have made their first prediction. Starting at position zero, an active request advances by one mandatory token plus a prefix of correct guesses in each wave. The limit is three guesses. Every active request must progress. A finished one stays at the terminal index and contributes nothing.

Consider one layer and one expert in one wave. Use one or zero for each of these indicators.

* **Aᵢ** means request i needs this expert for its mandatory input.
* **Bᵢ** means request i needs this expert for any retained input, mandatory or guessed.
* **Y** means this expert is in the group's mandatory union.

Every legal covered decision satisfies Bᵢ ≤ Y for each request. Also Y ≤ Σᵢ Aᵢ. Otherwise either an expert is missing for retained work or an unrequested expert has appeared. Because Bᵢ includes Aᵢ, these conditions characterize the required union exactly.

The original cost is the number of selected experts in each mandatory union, or the number of adjacent runs capped at four according to the objective. Charge a nonnegative integer price pᵢ on Bᵢ − Y and another nonnegative integer price q on Y − Σᵢ Aᵢ. Prices may vary by expert, layer and wave. Multiply the original cost by 256 before adding these charges. On every valid schedule, **the total can only decrease**.

## A checkable lower bound

Now omit the constraints linking one request to another. The minimum adjusted cost separates into small problems.

1. For each request independently, find the cheapest path of advances across all 31 waves. A transition pays pᵢ on each required expert and receives q back on each mandatory one. A dynamic program keeps the cheapest prefix ending at each reachable request position. Only paths reaching the terminal position count.
2. For each layer of each wave, choose a mask from the possible unions in the [earlier relaxation](verification-budget.md#lower-cost-bounds-for-larger-cohorts). Pay 256 times its cost, plus q minus the sum of the pᵢ values on each selected expert. Enumerate the full masks because an extra key can bridge two ranges.
3. Sum the independent minima, divide by 256 and round **up** to the nearest integer in each independent group. Then add across groups. A fractional lower bound on a whole number can be rounded up safely.

The original group schedule still occurs among these independent choices. Each real path visits indices retained by the earlier relaxation, and its actual unions remain available. The independent minimum is therefore at most its adjusted cost, which is at most its original scaled cost. The argument holds for **every nonnegative price vector**, including those from a poor search. Zero prices reproduce the earlier relaxation.

This is an application of [Lagrangian relaxation](https://doi.org/10.1287/mnsc.27.1.1). The independent request problems are acyclic shortest paths. They are small even when the Cartesian product of every request position is enormous. [Bevy](https://arxiv.org/abs/2611.04794) studies interleaving and running ahead during serving. [SP-MoE](https://arxiv.org/abs/2510.10302) studies expert offloading under speculation. The cost considered here counts the exact logical keys of an idealized, fully covered verifier with no cache between layers.

## A feasible upper bound

Start with the cheapest complete schedule in the group among the observed policies. Fix all requests except one. The other paths determine the mandatory union and all needed experts of those peers at every wave. Try every advance of the free request and reject it if the **combined** required set would exceed the combined mandatory set. This test protects guesses of the fixed peers as well as the free request. Use a shortest path to minimize the group cost over the free request's complete path. Accept only strict improvements.

Make at most four passes through the requests, alternating forward and reverse order. Stop after a pass with no improvement. A single path replacement can miss a better coordinated change to two or more requests. To certify the upper bound the checker only needs the final advance lengths. It reconstructs each complete schedule from scratch and tests every expert, every committed choice and the order of every retained rank against the original branches.

## Reproduction and limits

An optional C++ utility searches for good prices. The objective and all comparisons use integers. At each iteration it raises prices for violated constraints and decreases them for slack constraints, clipping at zero. It keeps the largest lower bound encountered. The executable is temporary. The Python verifier consumes the certificate without running the optimizer. It recomputes the path and mask minima and checks the feasible schedule independently. A tight bracket certifies the optimum of this particular objective. A gap indicates uncertainty, never an available speedup.

The analysis deliberately treats the cost of rejected or subsequently clipped guesses as zero. A decision maker with advance knowledge can omit that work without changing the current wave's mandatory union. The [measured online replay](../results/language/VERIFICATION.md) instead charges all such work. No bound here captures actual time, physical device traffic, fairness between arrival groups or model quality.

## Can the same path reduce both costs?

At 16 agents, the [single-objective searches](../results/language/PATHS.md) bound the best possible saving at 13.23% to 27.02% for loads, and 10.95% to 19.10% for ranges. Those intervals allow different verifying schedules. The load-optimized path reduced ranges by only 0.61%.

For a [joint check](../results/language/JOINT.md), give each cohort its two recorded feasible paths. Keep combinations with no other choice at least as good on both costs and strictly better on at least one. A later cohort adds the same potential costs to each possible prefix of choices. It therefore cannot make a discarded combination necessary. Use the combination that maximizes the smaller relative saving. This optimizes only over the two supplied paths for each cohort.

At eight agents, the selected paths used 4,061 loads and 1,614 ranges, compared with 4,461 and 1,773 for greedy. At 16 they used 2,314 loads and 753 ranges, compared with 2,517 and 822. Both savings exceed 8% at both counts. The [checker](../bench/joint_paths.py) reconstructs the complete decisions from the target outputs and original ordered rank lists. It ignores the price coefficients and does not trust the search's stored costs. This feasibility check was chosen after the individual searches, uses the same prompts and knows the answers. The online test remains a failure.

## Verify or rebuild

Run the tests and the price check with Python 3.11+. Verification needs no optimizer, training corpus, checkpoint or connection. To regenerate prices, first reproduce the [branch measurements](language.md#reproduce) into a local output directory. Use the final command with a C++17 compiler available.

```sh
python3 -B -E -S tests/path_bounds.py
python3 -B -E -S bench/path_bounds.py results/language
python3 -B -E -S tests/joint_paths.py results/language
python3 -B -E -S bench/path_bounds.py build/runs/language --search
python3 -B -E -S bench/joint_paths.py build/runs/language
```

Each group and objective has one entry in the certificate. The integer price vector runs in wave order. Each wave has one block of 24 prices per request followed by a shared block of 24. Each block has eight entries per layer in expert order. The advance vectors give the committed count for each request at each wave, using zero only after the request finished. The optimizer starts at zero and takes 384 updates. The initial step is the smaller of 32 and the integer part of 128 divided by the agent count. Halve it with integer rounding down every 64 steps, keeping a minimum of one. Prices are comparison coefficients. They have no connection to any trained parameter.
