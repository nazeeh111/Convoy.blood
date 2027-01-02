# Why share an expert read?

A router selects *K* experts per token and layer. Two prompts can have unrelated tokens, KV caches, outputs and router probabilities yet require the same immutable `(model, layer, expert)` weights. That is the only equivalence Convoy uses.

## Which gains need more freedom to reorder?

[BigRabbit](https://arxiv.org/html/2612.22935v2#S9) studies throughput as the number of active requests changes. Its online controller models routing statistically. [Appendix D.2](https://arxiv.org/html/2612.22935v2#A4.SS2) includes a route-aware offline formulation. Its routing-known comparison on hardware fixes LRU replacement. [Layered paging](https://arxiv.org/abs/2509.02408) studies online replacement with a layered stream. [Zhang's replay study](https://arxiv.org/abs/2608.07911v4) shows how access semantics and duplicate prefixes can change conclusions. [EcoSpec](https://arxiv.org/abs/2607.12696) considers the added experts of a draft path when building a verification tree. Here the target routes are fixed. Even the offline alternatives cannot change a selected expert or token.

The [progress analysis](frontier.md) asks a narrower question. For these particular independent lane histories, how far out of order would useful work have to run to meet a proposed load budget? The dispatch audit also prices requiring every key in a recorded transfer to be resident together. A single hit-rate figure hides the order of those accesses. These offline calculations allow future knowledge and do not reproduce the other systems' experiments.

## Relevant work and design choices

* [FlashMoE](https://arxiv.org/abs/2601.17063) studies SSD traffic through expert cache replacement. The [Transformers expert-streaming implementation](https://huggingface.co/blog/moe-expert-streaming) also treats weight residency as a first-class resource. Convoy holds the replacement policy fixed across its two offload arms so a better eviction algorithm cannot masquerade as cross-request sharing.
* [Bevy, Yu et al., revision 2](https://arxiv.org/html/2611.04794v2) lets ready requests run ahead as other requests wait for weights, then groups requests and gives priority to laggards. It is the closest comparison here. Convoy's unit of joint execution is one already selected expert, even if that expert has different top-k ranks for the waiting requests. The interleaved control shares the cache, allows independent progress and overlaps one compute with the next transfer when pipelining is enabled. It issues one request's work per dispatch. It is an ablation, not a reproduction of Bevy's GPU system or its scheduling results.
* [Expert-aware batching](https://github.com/aeilot/expert-aware-batching) also studies the union of selected experts across requests. The CPU replay below deliberately includes a global cache and misaligned layers. Counting overlaps without a realistic control overstates the benefit.
* [Exact speculative decoding](https://arxiv.org/abs/2211.17192) verifies proposals against a target. For an offloaded MoE, a rejected branch can still require its own expert reads. [SpecFit](https://arxiv.org/abs/2610.15417) treats transfer cost as a reason to choose the verification subtree carefully. [MoE-Spec](https://arxiv.org/abs/2602.16052) budgets experts during verification. Convoy has no draft model, router prediction, expert substitution or pruning. Every decoded token comes from the original target's greedy decision. Speculation is a research comparison. There is no claim of a speculative decoding speedup.
* The [llama.cpp MoE cache](https://github.com/ggml-org/llama.cpp/blob/master/docs/moe-cache.md) addresses CPU/GPU placement. A page-cache hit, a resident CPU slot, a shared device transfer and an avoided SSD operation are different events. This study records them separately where observable.

[APRO-MoE](https://arxiv.org/abs/2612.16084) stores a low-precision base in memory and fetches selected refinements. That is a different numerical contract. The [feedback policy](adaptive.md) changes transfer width and intentional waiting while using the original GGUF bytes for every selected rank. It treats time overlapped with a previous multiply separately from exposed stalls.

Two related approaches illustrate why the admissible inputs matter. [CECAR](https://arxiv.org/abs/2611.20119) uses predicted reuse distance to guide both routing and cache management. [SpecPrefetch](https://arxiv.org/abs/2607.24787) separates the predictor for transfers from the original router for execution. Convoy keeps the original routing **and** requires a pending destination for every key before the transfer begins. It uses future keys only after inference to [bound what replacement could save](wave-optimum.md).

[CCAMoE](https://arxiv.org/abs/2611.28550) drafts with experts already resident, uses those proposals to guide transfers and adjusts draft length to account for verification costs. One question for a non-speculative system is how much of the observed stall can be avoided by changing a single choice over already selected work. The [decision analysis](decision.md) tests that narrower question on the original decoder paths. It makes no estimate of draft acceptance.

[Zeno](https://www.usenix.org/conference/nsdi19/presentation/wu) studies delays that originate outside a request's own path. In Convoy's language replay the slowest request changes when a different lane waits. The test follows the same delayed request across schedules and recomputes every lane's completion to detect a cost shifted to another client. This is a comparison under the replay clock. It cannot explain an arbitrary wall-clock stall on a live machine.

The [compiled controller replay](controller-replay.md) checks the fixed scheduler against the independent CPU model at every transfer, destination and dispatch boundary. The [486-run receipt](../results/trace/CONTROLLER.md) covers two external trace sets. It also checks short reads and partial-transfer failures without model weights.

## Serving requests that begin at different times

[Efficient Serving of LLM Agents on MoE Models](https://arxiv.org/abs/2612.44757) groups work by known roles in an agent workflow and assigns the groups to GPU pools. Convoy has neither a role label nor knowledge of a future request. The question here is whether sharing survives on unrelated prompts using only decisions that have already arrived.

[Tideway](https://arxiv.org/abs/2611.14848) manages host and GPU memory together with different layouts for prompt processing and decoding. [SSD-LLaMA](https://arxiv.org/abs/2609.18110) studies SSD, RAM and VRAM placement with CPU and GPU execution of the selected experts. Convoy's [prompt replay](prompt-traces.md) keeps one cache across both phases. Its comparison counts repeated positions in one prompt separately from distinct requests. Replay cannot measure the performance of either tiered system.

[DraftExpert](https://arxiv.org/abs/2607.24434) studies how a longer proposed block can require more target experts at verification time. Here the decoder route file contains only the realized path. Joining the expert sets from adjacent accepted positions cannot tell us which additional experts a rejected proposal would have needed. The [verification study](#verification-sensitivity) distinguishes these quantities.

## Replay before native expert execution

The first CPU replay used route traces from two independent collection efforts. No model was invoked by the replay. Exact upstream revisions, input SHA-256s, request order, available decode lengths and dimensions are in [sources.json](../results/trace/sources.json).

| Source | Requests | Layers | Routing | Suffix per request |
| --- | ---: | ---: | ---: | ---: |
| [OLMoE-1B-7B-0924](https://github.com/yodablocks/moe-expert-locality/tree/f5e051748a6c5d60f72d6ebc33695b3ce88e8e53) | 36 code, math and chat prompts | 16 | 8 of 64 | 32 generated steps |
| [Granite 3.1 1B-A400M Instruct](https://github.com/dutch1710/moe-cache-lab/tree/33c4a17374c381b271c17f7f1ad92eaeb50708cc) | 12 distinct prompts, first repetition only | 24 | 8 of 32 | 12 generated steps |

Drop all prompt steps and four early generated steps. Never duplicate a request to reach a larger batch. At each concurrency take disjoint complete groups in the recorded order and drop the incomplete tail. Aligned replay presents the same decode step and layer for each request. Skew replay offsets each request by `(5 × index) mod layers` waves, then drains the entire trace. The sequences and counts of requested keys per agent are unchanged. These are generated-token selections after distinct prompts. Textual divergence at every position is not assumed.

For the ready set at one wave, let D count all demanded ranks and U count distinct layer/expert keys. With no retained slots, the largest possible saving **within those waves** is `1 − ΣU / ΣD`. This is conditional on alignment and equal-size weights. It is not a universal upper bound on a scheduler allowed to rearrange time. With a cache compare two LRU traversals, one visiting all ranks in request order and one retaining the first occurrence of each key per wave. The offline floor knows the next use of every key, consumes resident hits first, and allows bypass. Keeping the earliest future uses is optimal in this simplified model by the usual exchange argument. It ignores deadlines, compute, prefetch opportunities, unequal byte sizes, read amplification and per-request completion times.

The [compulsory admission study](../results/trace/MANDATORY.md) fixes the same waves but requires a real slot for every access. The earlier bypass floor was strictly lower in 378 of 918 positive-capacity cases. At eight slots with aligned traffic, even perfect replacement could eliminate only 0.94% of deduplicated LRU loads over the two 16-agent OLMoE cohorts and 1.08% on the 12-agent Granite cohort. At 64 slots the corresponding figures were 8.01% and 9.02%. These figures apply to replacement and ordering **within** each wave. They place no limit on the separate gains available from changing which requests meet.

### Aligned CPU results

Ratios pool counts across complete groups. Each percentage after the cold column uses *interleaved LRU misses* at that capacity as its own denominator.

| Dataset | Agents | Cold union saving | Extra with 8 slots | Offline ceiling, 8 slots | Extra with 64 slots |
| --- | ---: | ---: | ---: | ---: | ---: |
| OLMoE | 1 | 0% | 0% | 6.04% | 0% |
| OLMoE | 4 | 24.34% | 18.48% | 20.11% | 0% |
| OLMoE | 8 | 43.35% | 37.09% | 37.93% | 0% |
| OLMoE | 16 | 62.20% | 57.36% | 57.79% | 0% |
| Granite | 4 | 42.91% | 26.05% | 27.29% | 0% |
| Granite | 8 | 62.34% | 46.33% | 47.01% | 0% |
| Granite | 12 | 71.77% | 61.39% | 61.83% | 0% |

64 slots can cover every key within one aligned layer on these models. A large cold-union saving therefore coexists with **zero extra fetch reduction** over the shared LRU. The fixed skew case largely removes same-layer coincidence. A scheduler that waits for distant future routes risks spending latency for no realized gain. These findings justified a short, bounded opportunity for reuse, rank-preserving grouped execution and a separate interleaved baseline. They did not justify an approximate router or a custom GPU path.

Run `python3 bench/replay.py` with NumPy installed. The script downloads only pinned public trace files, verifies them before parsing, and emits [all wave counts](../results/trace/waves.csv). No network is needed once `.local/traces` contains the matching files. The live engine has independent, asynchronous frontiers and uses cache hits first within a chosen request. These replay policies estimate an opportunity, not event-for-event live execution.

## Change the order of work after the layers drift

The fixed waves above cannot change when another lane reaches a matching layer. The [event replay](sweep.md) instead allows an online owner policy to advance different ready rows. It keeps the original recorded routes and introduces explicit timing assumptions. At maximum concurrency, the number of expert payload loads fell by about half against cyclic ownership. At four agents it increased for both models. The [counter table](../results/trace/SWEEP.md) includes the costs of urgency overrides, lighter transfers and slower dense work. This comparison concerns the order in which actual selections are served. It needs no draft tokens.

### After requests already line up

With a one-position limit, the [cold offline optimizer](meeting-bound.md) finds the exact best sharing schedule for two requests. The savings beyond aligned grouping are 2.17% on OLMoE and 2.25% on Granite. They are much smaller than the benefit of regaining alignment under the staggered timing assumptions above. The [bounds for more requests](../results/trace/MEETINGS.md) separate a schedule that actually works from a ceiling that ignores some ordering constraints. The two comparisons use different controls and cannot be added.

## Does one shared load predict another?

The [replacement experiment](retention.md) holds each wave and the order of demands fixed. With a 64-slot cache at the maximum concurrency, one count per shared dispatch helps both models after their layers drift. In aligned waves that counter gets no hits. Counting every consumer instead saves a small fraction of loads there. See the [capacity sweep and losses](../results/trace/RETENTION.md). The [counter-precision follow-up](../results/trace/AGING.md) and [time holdout](held-out.md) expose an interaction between eviction order and scheduling. A promising control from the fixed waves missed its threshold when the order of demands could change. The main server comparisons use the original LRU in both offload arms.

## Verification sensitivity

A follow-up [CPU experiment](../bench/lookahead.py) asks how many additional transfers speculative verification could afford. It uses the same generated suffixes and same disjoint request groups. The first replay above preceded native expert execution. This follow-up came after the live runs.

For a block of two or four consecutive target positions, put all those positions at the same layer in one ready set. Keep the original expert IDs and ranks, retain the global LRU between sets, and use each distinct fetched key once in a set. Every step and layer is still charged. This assumes a perfect draft path whose routes are the observed target routes. It grants information that the current server does not have. The experiment creates no draft tokens and measures no acceptance probability.

| Model | Agents | Reads with two positions | Reads with four positions |
| --- | ---: | ---: | ---: |
| OLMoE | 1 | 77.07% | 59.20% |
| OLMoE | 8 | 64.05% | 37.57% |
| OLMoE | 16 | 57.69% | 31.06% |
| Granite | 1 | 76.43% | 54.22% |
| Granite | 8 | 57.91% | 31.33% |
| Granite | 12 | 54.68% | 28.64% |

Each percentage divides the idealized grouped **read count** by the single-position read count with cross-request sharing already enabled. Both use eight slots. Lower is better. At 16 agents, the four-position OLMoE grouping needs about 31 reads for every 100 reads of the one-position schedule. If candidate routes and read cost stayed fixed while some positions were discarded, more than 31.06% of candidate positions would have to yield committed output to improve reads per committed position. A real verifier also spends work on the draft and on rejected continuations. Rejected routes, KV rollback, attention, storage amplification and synchronization can all change the ratio. This conditional threshold is neither an acceptance estimate nor a speedup prediction.

The [Shakespeare branch study](verification.md) ran an independent CPU target on speculative inputs, including incorrect ones. It compared 5,583 passes with exact retained choices and route checks. The [measured results](../results/language/VERIFICATION.md) failed the requirement on grouped read ranges and computation. The [ideal schedule analysis](path-bounds.md) shows that a verifier with knowledge of the answers could reduce both costs. Neither analysis changes the production scheduler.

[EVICT](https://arxiv.org/abs/2605.00342) limits the candidate prefix before target verification. [RIVET](https://arxiv.org/abs/2612.01990) uses feedback to simplify the draft path and verifies with the full target. Both motivate separating draft cost from verification cost. [An analysis of offload energy](https://arxiv.org/abs/2508.06978) also makes a case for reporting traffic independently of elapsed time. Convoy takes the conservative route here. It never speculates in the serving path. A future comparison would need accepted IDs, attempted and discarded positions, all transfers for both models, and the same per-request parity checks.

Run `python3 bench/lookahead.py --out results/trace/lookahead.csv` with NumPy to regenerate and compare [the 168 recorded counts](../results/trace/lookahead.csv). Run `python3 tests/lookahead.py` offline to check every denominator against the separate single-position replay and a hand-checkable example.

## Preserving the interleaved cache order

The [private-turn experiment](shadow.md) asks how many logical loads joint dispatch can avoid if it must preserve every interleaved owner decision. It tests that each real load is covered by a distinct control miss and derives a [tight lower bound for a fixed cache order](shadow-windows.md). With 12 staggered Granite requests and eight slots, even that conditional optimum saves only 6.1%. The policy missed its predeclared test. [Every measured setting](../results/trace/SHADOW.md) is available, including where eager release costs fewer loads.

## Partial evidence about rejected proposals

The [history-only verification study](draft-bounds.md) uses Granite's recorded greedy token IDs to evaluate proposals without an extra model. It computes best and worst possible read counts for the unobserved suffix after a rejection. At twelve lanes, six correct proposals still required one extra four-key range. A complete proposal could not be served solely with expert keys already in the primary union in this sample.

[Layered paging](https://arxiv.org/abs/2509.02408) makes layer order part of cache replacement. [A comparison with kernel-managed tiering](https://arxiv.org/abs/2608.12103) reports that the way memory pressure is induced can change the observed storage traffic. This is why Convoy distinguishes submitted reads, OS process accounting and machine-wide device operations. The cache-bypass comparison is a sensitivity experiment on a small model. It does not emulate physical memory exhaustion.

[Dynamic HBM repartitioning](https://arxiv.org/abs/2609.13537) treats KV and expert residency as competing allocations. Convoy currently has fixed per-lane KV contexts. The expert byte limit leaves KV, graph scratch, tokenizer and dense tensors outside its scope. [ExpertFlow](https://arxiv.org/abs/2510.26730) explores predictive loading and cache-aware routing. The experiments here keep the target routing fixed and admit reads only in response to observed demand.
