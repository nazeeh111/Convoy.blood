# Why six correct proposals still needed one more range

All six proposed tokens matched the recorded output. The count of distinct expert keys fell from 7,120 to 7,066. Yet the minimum number of four-expert file ranges **rose from 2,355 to 2,356 per matrix**.

That is the twelve-request result for the stricter history lookup on the [published Granite routes](../results/trace/draft-replay.csv). It is a small counterexample to choosing a verifier by acceptance alone. The extra range is an exact property of the replay. It is too small to justify a latency claim.

## Reproduce the experiment

```sh
python3 tests/draft_replay.py
python3 bench/draft_replay.py --out results/trace/draft-replay.csv
```

The first command checks the arithmetic offline. The second uses the pinned [MoE Cache Lab archive](https://github.com/dutch1710/moe-cache-lab/tree/33c4a17374c381b271c17f7f1ad92eaeb50708cc) from the [original CPU replay](research.md). Only aggregate counts are distributed. The Granite traces include per-position token IDs, expert selections and a greedy capture description. The pinned OLMoE archive has routes but no token IDs, so this test does not infer draft acceptance for OLMoE.

### What the proposal sees

Use the twelve first-repetition Granite streams. They contain sixteen generated positions per request. Keep the first four as history and take position four, counting from zero, as the already accepted next input. The final observed token is the last label. This leaves eleven next-token transitions per stream. For each concurrency use complete disjoint groups in recorded order. No prompt or continuation from another conversation enters a draft.

At each decision use only the prompt and the tokens already accepted in this lane. Find the most recent previous occurrence of the longest matching suffix in the last 2,048 tokens. Try lengths up to sixteen, with a minimum of either one or three. Propose up to three observed continuation tokens. Never read past the current history. A block processes the known current token plus the proposal. Every consecutive match advances one more position. The first mismatch is corrected by the observed greedy continuation. The replay omits the cost of finding a match, KV rollback, pipeline stalls and launch overhead.

Each group advances one block per active lane per round. Different accepted lengths move their individual cursors forward by different amounts. Layers are aligned within the round. Expert sets are united across lanes within the same layer. There is no retention between rounds or layers. The range count uses consecutive IDs, no payload overread and width four, the setting evaluated in the [live range study](range-experiment.md).

### Three policies

* **Single** takes one target step per active lane.
* **Full** evaluates the entire proposed block. It consumes the matching prefix and a target step. Proposals after the first error are still charged as work. Their routes are unknown.
* **Covered** asks how many matching draft positions could be advanced if every one of their selected experts had to be present in the current primary union at every layer. Stop extending at the first mismatch or uncovered position. This optimistic test allows all same-layer consumers to be ready together. It has no cache carried across layers. A correct but uncovered proposal is ineligible. The policy uses recorded routes to evaluate eligibility after the fact and is not enabled in the server.

## Results

| Lanes | Policy | Minimum suffix | Matched / proposed | Independent target steps | Expert keys | Four-ID ranges |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | Single | — | — | 132 | 25,344 | 20,172 |
| 1 | Full | 3 | 6 / 6 | 126 | 24,607 | 19,365 |
| 4 | Single | — | — | 132 | 14,387 | 7,212 |
| 4 | Full | 3 | 6 / 6 | 126 | 14,172 | 7,185 |
| 12 | Single | — | — | 132 | 7,120 | 2,355 |
| 12 | Full | 1 | 8 / 88 | 124 | 7,068–8,308 | 2,103–2,479 |
| 12 | Full | 3 | 6 / 6 | 126 | 7,066 | 2,356 |
| 12 | Covered | 1 | 0 / 109 | 132 | 7,120 | 2,355 |
| 12 | Covered | 3 | 0 / 23 | 132 | 7,120 | 2,355 |

Every row in the table accounts for 132 next-token transitions. With twelve lanes the stricter full policy still needed eleven rounds, the same as Single. Fewer primary steps per lane did not remove a whole round. Covered committed no speculative position in this group. Its proposed count differs from Full because its cursor never skips a matching suffix. The results are specific to short observed trajectories and the stated placement of verification blocks.

## What can be proved when the rejected routes are missing

The first wrong draft token produces no recorded input row on that branch. Substituting a later row from the correct continuation would fabricate an expert choice. Instead, count the possible unions at each layer.

Suppose the union of known inputs contains U distinct experts and R rejected proposal inputs remain unknown. Each input chooses K of E experts. Here K is eight, E is 32, and the current primary input ensures U is at least K. The number of distinct fetched keys must lie between U and the smaller of E and U plus R times K. Both ends are attainable under the relaxed assumption that each missing input may choose any valid top-k set. Any collection of up to R times K new IDs can be divided among the unknown inputs. The known union supplies enough distinct filler IDs to finish each set.

Counting ranges requires another step. Extra keys can bridge holes. For example, IDs 1 and 3 require two reads. Adding ID 2 permits a single three-key read. Computing only the smallest and largest union sizes cannot give safe extrema for range count.

The [dynamic program](../bench/draft_replay.py) scans IDs from low to high. It tracks how many new IDs it has spent and the length of the current uninterrupted run modulo the read width. Include each known ID. At an unknown ID, either skip it and end the current run, or include it and spend one unit of budget. Including an ID starts one more range only when the previous remainder was zero. Retain the smallest and largest cost for each state. Sum layer bounds to get the table intervals. The bounds are tight for independently chosen missing top-k sets in this relaxed model. Hidden-state correlations may narrow them for an actual network. [Exhaustive enumeration](../tests/draft_replay.py) checks 2,880 small instances, including the gap-bridging case.

## Implication for serving

[SuffixDecoding](https://arxiv.org/abs/2411.04975) and [SAM Decoding](https://arxiv.org/abs/2411.10666) show why matching a prior token sequence can provide a cheap proposal. [AgentSpec](https://arxiv.org/abs/2608.24004) studies how the payoff changes in batched agent workloads. [SpecFit](https://arxiv.org/abs/2610.15417) considers the cost of offloaded expert transfers during verification.

This experiment adds a storage-layout constraint to that decision. A match saves time only if the released work compensates for extra verification, reshaped unions and I/O. The short Granite sample supplies no reason to change the live decoder. A useful next measurement would require branch traces for rejected candidates and longer histories, under the same exact output checks.
