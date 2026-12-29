# The cost of keeping an interleaved schedule

The [shadow experiment](shadow.md) leaves some tags empty and loads weights only when a request still needs them on its own turn. Can the scheduler hit the lowest possible load count while preserving those same private turns? This additional test keeps the original three-way comparison and its decision rule intact. It adds a fourth policy and checks it against a lower bound.

## What stays fixed

Take the sequence of private interleaved references, including all row admissions, control hits, evictions and deadlines. A request's use of a key starts when that routed row is visible and is due by the private owner visit to that key. It covers every matching rank in the row. It must use a slot tagged with that exact key. A tag lives from insertion through the last opportunity to use its bytes before eviction. An evicted tag loses all access to those bytes. The slot can stay empty while the tag is present. No extra slot, saved copy or handoff across evictions is allowed. Multiple visible uses may share one dispatch.

This is a narrower problem than [paging with time windows](https://arxiv.org/abs/2006.09665). Here the tag schedule is given. Allowing different victims, different owner order or earlier release of the next layer changes the feasible set. The optimum below counts loaded experts. The best policy for elapsed time or physical I/O can be different.

## Online rule

Follow the original shadow policy. Before replacing a materialized tag, complete every remaining visible use of its bytes, including newly arrived work. The extra dispatch leaves the control order and LRU metadata unchanged. Do this even if the current owner's key was already served. Only an unserved owner can initiate a new load. A turn needs at most one eviction dispatch and one primary dispatch.

## Why the count is optimal

For one key, number its successive tag lifetimes. Each use can be served in a consecutive interval of these numbers. The first eligible lifetime overlaps or follows admission. The last contains the private deadline. A feasible schedule must materialize at least one lifetime in every interval. Different keys have independent constraints because the tags already fit together.

Whenever the online rule loads, take the triggering owner's interval as a witness. Its right endpoint is this lifetime. Consider the next load of the same key. Its triggering use must have arrived **after the previous loaded lifetime ended**. Otherwise that earlier load or its final eviction dispatch would have served the use. Therefore the two witness intervals are disjoint. The same argument applies to every consecutive pair. Any feasible schedule needs at least one load for each disjoint witness. The online rule spends one load per witness and serves all demands by their own deadlines. Its count attains this lower bound.

This is the interval piercing argument often attributed to [Gallai](https://publications.mfo.de/bitstream/handle/mfo/3583/OWR_2017_19.pdf?isAllowed=y&sequence=1#page=60), applied after mapping requests into the fixed tag lifetimes. No claim of general paging optimality follows. Per-key sizes may differ because the argument holds separately for each key. Changing admission timing in a live run changes the reference.

## Independent checks

Use the [same workloads and arrival scripts](shadow.md). Reconstruct lifetimes from private references with a separate LRU stack. Each owner turn has two instants. Newly visible work can use the old victim at the first. The inserted tag can be used at the second. A row finishing on this turn releases its successor no earlier than the next turn. Verify that every interval has a legal service point. Compute a disjoint family by taking the interval with earliest remaining right endpoint and discarding those it intersects. Compare that count with the online policy on every cohort. For small inputs also enumerate possible sets of paid lifetimes and check every delivered rank and timestamp.

Report the extra dispatches and avoided loads versus the plain shadow policy. The extra opportunity can be worthless. It can also change hit counts while leaving the amount read unchanged. Neither result overrides the original policy's predeclared gate.

## A counterexample from the capacity run

The [two recorded Qwen3 stress traces](../results/capacity/independent.json) supply a separate sensitivity check. Their prompts have different lengths and different numbers of distinct expert uses per row. Replay all 714 positions with the same two arrival scripts. They require 571 private uses. Within corresponding steps and layers, the two requests together need 450 distinct loads if each layer starts cold and both requests are aligned.

| Slots | Interleaved, together | Shadow | With eviction service | All three, staggered |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 566 | 566 | 566 | 571 |
| 4 | 564 | 564 | 562 | 571 |
| 8 | 560 | 560 | 560 | 571 |
| 32 | 494 | 494 | 492 | 526 |

At eight slots the fixed private schedule already cost 110 loads more than aligned layer unions, even when both first rows arrived together. Preserving the private schedule can leave too few opportunities to share. The [original live run](capacity.md) happened to use 451 loads with its own graph and I/O timing. It ran a different scheduler. Applying the replay percentages to the live timing or physical reads would be unjustified.

Run `python3 -B -E -S tests/shadow.py` to check the counts from the original route records. No weights or trace download are needed for this check.
