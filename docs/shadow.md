# Can sharing have a read budget?

The [first Swatch audit](swatch.md) exposed a problem. Serving several requests together can release graphs early, scatter their next layers and lose useful cache hits. The single-key policy needed 1,759 loads. Ordinary interleaving needed 1,016. A shared operation alone gives no upper bound on the total number of loads.

This experiment preserves the **order of a cyclic interleaved control** while sharing its work. It uses the control's misses as a budget. The comparison is conditional on admitting the same routed rows at the same turns. Live controls can see different arrivals as a result of their different run times.

## Algorithm

1. Keep two lists for each visible row. The first describes the keys a private interleaved execution would still request. The second records the actual destinations still awaiting computation. Each list starts with the router's original order. Repeated prefill positions for one key retire together.
2. Choose the next cyclic owner from the first lists. Prefer the first resident control key in router order, otherwise the first remaining key. Update ordinary least recently used (LRU) metadata and retire this key in the owner's first list. Do this even if the computation has already finished.
3. A slot contains a tag and a flag saying whether the tagged bytes have been loaded. Inserting a new tag clears the flag. If the owner was served earlier, leave the bytes alone. Otherwise materialize this key once if required and apply it to **all currently waiting destinations** for that layer and expert. Mark each destination done in its second list. The next layer stays hidden until the first list is empty.
4. Preserve original rank placement, graph isolation and the normal barrier before scratch reuse. Disconnects discard both lists. Skip speculative fetches, victim assistance, range grouping, intentional grace and layer reordering in this experiment.

Consider a tag's lifetime from insertion through eviction. Every such lifetime starts with exactly one control miss. A real load within that lifetime changes the flag from empty to full. It stays full until the tag is evicted. Every real load therefore belongs to a distinct control miss at or before that turn. **At every prefix the number of logical expert loads is at most the control miss count.** A load on a control hit is possible when an earlier skipped miss created an empty tag. Counters must account for this case.

This argument applies to an empty initial cache, including a one-slot cache, with the same slot count, visible-row schedule, cancellation events, ordering and victim rule. It also bounds logical expert payload bytes for a given key sequence, even if expert sizes differ across layers. It makes no promise about a different arrival sequence, CPU cost, disk operations or completion time. Empty tags can waste space.

An active row gets a control visit in at most N owner turns with N lanes. It can have at most K distinct keys where K is the smaller of the expert count per layer and the number of positions times the router width. Each visit clears a different key. The whole row therefore retires within N × K turns of admission. Earlier assistance can complete the numeric work before retirement. This bound concerns scheduler turns. It excludes graph execution, storage stalls and wall-clock time.

## CPU test before a live policy

Use the [same trace sources and decode suffixes](research.md) as the initial CPU replay. Add all 128 [Swatch histories](../results/swatch/recall.json) in their recorded order, including their multi-position prompt rows. Use complete, non-overlapping groups at 1, 2, 4, 8 and 16 lanes, substituting 12 for 16 on Granite. Begin each group with a cold cache of 1, 4, 8 or 32 slots.

Compare three policies. Run private cyclic interleaving and the shadow policy with identical visibility. Also report ordinary eager sharing, which releases a row as soon as its actual work is done and can therefore see a different sequence. Give each policy its own cache and make every choice using only visible keys. Run two arrival conditions.

* **Together** makes every first row ready at turn zero. The next row is visible immediately after the previous one retires.
* **Staggered** admits lane i after eight times the remainder of 5i divided by the model's layer count, in turns. After row j retires, delay the lane by the remainder of 3i + 7j + 1 divided by five turns. Indices start at zero. Advance the clock to the next due turn when no owner is ready. This is an input sensitivity test in abstract turns.

Require exact destination conservation, agreement on every control reference and miss, the bound at every prefix and finite service under both arrival conditions. Include small exhaustive cases, variable-length rows and at least one observed load on a control hit. Report the fractions of control loads saved and the counts of dispatches, skipped turns and materializations on control hits. No timing estimate follows from a turn count.

Advance to an opt-in Blood implementation if those checks pass and the shadow policy saves at least 10% of interleaved loads at eight slots and maximum concurrency on **both real trace sources under both arrival conditions**. Evaluate live parity, sharing and lost throughput separately before making any recommendation. Keep the default cyclic policy.

## Decision and reproduction

![Loads saved relative to interleaving and the largest savings possible at the same cache order](../results/trace/shadow.svg)

The [full replay](../results/trace/SHADOW.md) passed three of the four primary comparisons. OLMoE saved 20.4% of loads with simultaneous arrivals and 11.0% staggered. Granite saved 12.8% together and **2.0% staggered**. No live policy was added. The released cyclic and optional layer-ordered owners keep their existing behavior.

On staggered Granite at 12 agents, even [optimal service within those fixed tag lifetimes](shadow-windows.md) needed **19,323 loads**. Interleaving made 20,583. The most this schedule can save is 1,260 loads, or 6.1%. Hitting 10% would require a different schedule or a different constraint. The conclusion applies to this arrival script and cache size.

The 480 profiles cover 2,720 group executions per policy, with repeated requests across settings. The simulator matched 6,944,648 control references and their cache outcomes turn for turn. The shadow policy and its eviction variant earned exactly the original [cold union](../results/trace/waves.csv) on all 80 aligned comparisons from the two external trace sets. Each lane owns eight distinct keys per row there. In the aligned case the lanes retire rows in the same cycle. The varying prefill widths in the [capacity counterexample](shadow-windows.md) break that property.

Run the first two checks with only the checkout and Python 3.11+. They also reconstruct all 160 Swatch profiles. The third command replays both external data sources as well. It needs NumPy and the same small pinned files as the [first CPU replay](research.md). Missing sources are downloaded and verified. Existing results must match byte for byte.

```sh
python3 -B -E -S tests/shadow.py
python3 -B -E -S bench/shadow_report.py results/trace
python3 bench/shadow.py --out results/trace/shadow.csv
```

## Context

[Bevy](https://arxiv.org/abs/2611.04794) examines runahead with grouping to balance lagging requests. [Caching with Delayed Hits](https://www.microsoft.com/en-us/research/publication/caching-with-delayed-hits/) explains how service delay can diverge from miss counts. [Utility-based cache partitioning](https://www.eecs.northwestern.edu/~rjoseph/eecs453/papers/quereshi-micro2006.pdf) uses auxiliary tag information to estimate cache behavior. [CCAMoE](https://arxiv.org/abs/2611.28550) couples cache contents with draft generation and verification. Here the tag sequence is the actual control schedule, and a tag without bytes can never supply a numeric result. The design needs neither a draft model nor a prediction of the next token.
