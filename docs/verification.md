# Which speculative positions can share a read?

A next-token verifier can pay for expert traffic on an incorrect continuation. Earlier [Granite bounds](draft-bounds.md) could only constrain the routes taken after a wrong guess. This study can run the small [Shakespeare target](language.md) on the wrong guesses themselves. The method has two parts. The first runs real target inference on the CPU. The second replays its actual selected IDs under several possible policies. Neither changes the serving defaults.

## Motivation

[Prompt lookup decoding](https://github.com/apoorvumang/prompt-lookup-decoding) looks for a suffix that has occurred before in the request. [DraftExpert](https://arxiv.org/abs/2607.24434) and [EcoSpec](https://arxiv.org/abs/2607.12696) address the extra experts activated by verification. [SpecFit](https://arxiv.org/abs/2610.15417) models both the number of positions and the experts their routes cover. [AcceptMoE](https://arxiv.org/abs/2608.02989) accounts for the likelihood that a position will survive verification.

Our question is narrower. If a group is already paying for confirmed tokens, how many guessed positions could proceed using those same selected weights? A speculative position either gets all its original experts at a layer or stops there, together with its descendants. Every retained rank and its order must stay unchanged. Conditioning a draft on another conversation's tokens is out of scope.

## Measure the branches

Use the 64 fixed 96-byte evaluation prompts and 32-token greedy continuations. Generate the first token from the prompt. For each of the remaining 31 decisions per request, start from its actual greedy prefix. The last emitted token is the one mandatory input. In this request only, find the longest suffix of length two through eight with an earlier occurrence followed by at least one known token. Prefer the most recent occurrence on ties. Copy at most three already observed tokens after it, stopping before the end of the known history and leaving room for one target output. Matching occurrences may overlap. Do not use training counts, another lane's history or an answer key for drafting.

For every available proposal length, run a fresh target pass from the same private KV prefix using the mandatory input followed by that many guesses. Request logits for **every** position. Record every router choice, including guesses after a rejection. Discard all tentative KV rows after the pass and check the last retained position. Advance the permanent history only by an ordinary one-token target evaluation. Compare its route and its selected token with the independent greedy run. Check whether all shorter branch evaluations match the corresponding prefixes of the widest evaluation in both IDs and routes. Reject any claim of exact clipping if this check fails.

With w guesses, accept the longest initial run matching the target's predictions. At the first mismatch emit the target's correction. If all w guesses match, emit the next target selection too. A pass therefore produces between one and w + 1 new tokens. Require the ordered routes for every retained position and all the produced IDs to agree with the unmodified greedy reference. Report missing proposals, rejection cost and numerical discrepancies.

## Replay without looking at future decisions

Use full disjoint groups at 1, 2, 4, 8 and 16 agents. Keep their initial order fixed. All start after their first generated token. Each wave processes one mandatory input per still-active request, along with any surviving proposals. There is no barrier *between* cohorts. A request that consumes more guesses advances further in the same wave. Stop after every request has produced its original 32 tokens.

* **Greedy** uses one position per request. **Full** verifies all proposals. Both use the target's actual routing.
* **Covered** considers only the revealed layer. Keep a proposed position if every expert it requests is already in the union for the mandatory inputs of the active group. Cut at the first failure and keep that cut for all later layers. Count work spent on earlier layers before a cut.
* **One extra** permits one extra expert per layer across the group. Test all possible additions to the mandatory union and keep the option that enables the most speculative positions at that layer. Prefer fewer added keys, then the lowest expert ID. No acceptance information or future route participates. This local objective can spend a read on positions that fail later.
* **Private coverage** uses the same clipping rule but requires each proposal to fit its own request's mandatory keys. All inter-request sharing of mandatory work remains enabled. This isolates the effect of other agents' already selected experts on speculation.

A discarded position cannot affect the earlier ones through causal attention. This justifies truncating a prefix in the model. The explicit prefix parity test checks whether that conclusion also holds for the tested floating-point implementation.

Assume each layer starts cold and equal-size expert groups. Count one logical load for each distinct selected expert per layer and wave. Price adjacent IDs at up to four demanded experts per range with no holes. Count routed positions, completed guesses, rejected and clipped work separately. The covered policy must use exactly the mandatory union **in each wave**. This gives no global guarantee: progress at different rates changes which requests meet next. The replay models no duration, retention, KV copies, queueing, physical reads or batching costs. It is not a live server speed test.

## Decision rule

The primary comparison is covered versus greedy on the full 64 requests. Require exact output and retained route parity, no extra keys at any layer, at least 5% fewer cold loads and at least 5% fewer ranges at both 8 and 16 agents, and no more than 20% additional routed rank work at either count. A failure leaves this mechanism in the research code. A pass warrants an experimental implementation and a separate timing decision. Continue to report the full and one-extra alternatives even if they win a different objective.

The [separate work-budget experiment](verification-budget.md) investigates per-request rank limits and the best possible cold schedule given advance knowledge of all correct prefixes. It has no role in the primary decision.

## Inspect the implementation

The [C++ target probe](../bench/llama_branches.cpp) runs with an unmodified llama.cpp library. It requests one output for each candidate input and rolls the KV cache back after every tentative pass. It shares the [router capture callback](../bench/llama_tap.hpp) with the independent engine. The [CPU simulator](../bench/verification.py) separately reconstructs the donor choice and checks every shorter pass against the longest branch. A position cut at a later layer still pays for its earlier multiplications.

After `make baseline`, run `make branches` to reuse the same verified static build. The following checks need no Shakespeare training. The second one uses Cues to exercise the live library and requires `make example`.

```sh
python3 -B -E -S tests/verification.py
python3 -B -E -S tests/verification.py --live build/llama-branches
```

To record the real branches, follow the [language reproduction steps](language.md#reproduce) through `make compare-language LANGUAGE_FLAGS="--until branches"`. A successful parity check produces `verification.csv` alongside the individual target choices in `branches.jsonl`. A numerical disagreement preserves the branch records and the failure counts and suppresses exact replay. Use `python3 -B -E -S tests/verification.py --stored build/runs/language` to visit every committed output in every successful replay.

The hand tests include a fully rejected proposal, a late cut and another lane supplying every missing key. The independent search tries every vector of admissible prefix lengths on small random frontiers. The live fixture places a request before and after other continuations to detect history leakage. These checks include corrupted donor and prediction records.
