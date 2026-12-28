# Recovering overlap after the layers drift apart

The [fixed wave replay](research.md) found that many unrelated conversations requested common experts when they arrived together. Under a fixed offset between requests, the extra reuse almost disappeared. A live server can change the order in which it advances already routed jobs. Can it restore useful overlap without waiting for a future token?

## A bounded scheduling rule

The baseline chooses a cyclic owner. The alternative remembers the layer selected by the last owner, initially layer zero. Among parked lanes, take the one with the smallest forward distance from that layer, wrapping at the last layer. Distance zero lets the current layer finish. Break ties in cyclic lane order. A new arrival can join an existing group. Never consult a future route, and never wait solely for a missing layer.

After D owner turns without service, a parked row becomes urgent. If any row is urgent, serve the one with the oldest last-service turn, again breaking ties by cyclic order. A row counts as served when it contributes at least one real rank, including through another lane's read. Its initial service stamp is the current turn when its route is captured. D equal to zero selects the original cyclic policy.

**Service bound.** Let N be the number of lanes. Once a continuously parked row becomes urgent, only rows with an earlier or equal service stamp may be chosen before it. Each such selection serves its owner and makes its stamp strictly newer. A later admission also starts with a newer stamp for positive D. At most N minus one other rows can be in front. Each pending row therefore receives service within D plus N turns. Ordinary cyclic ownership gives the tighter bound N. The argument can restart after every dispatch to a row. A finite row must drain. With a maximum read width of W, at most twice W expert dispatches are possible per turn, including eviction assistance.

A turn bound concerns scheduler decisions. It cannot bound seconds spent in a disk request, native code or a stalled OS. The experiment records the largest turn gap and the largest delay from a graph becoming ready until its first service. Extra waiting can hurt even when total bytes go down.

## CPU experiment

The [simulator](../bench/sweep_replay.py) reads the original OLMoE and Granite traces after removing the prompts and first four generated steps. It retains 32 generated steps for OLMoE and 12 for Granite. Groups are disjoint within each concurrency in the pinned [request order](../results/trace/sources.json). Incomplete tails are excluded identically for both policies. No request is repeated to enlarge a group.

Within each lane a route remains hidden until its preceding layer has finished and a graph delay has elapsed. A ready row exposes its original ordered top-k. For each owner choose its first resident rank, otherwise its first unfinished rank. Use one shared LRU with eight slots. A miss can take at most four consecutive *requested* cold experts, drain any pending hits on the victims and serve arrivals at the same layer during the read. Release graphs only after the current turn finishes. There is no intentional grace interval or concurrent compute and read in this simulation. The interleaved reference issues a single key for one owner. The matched cyclic and layer-ordered arms share the same range planner, eviction assistance and cache.

### Sensitivity, in arbitrary units

One routed rank costs one unit. A transfer costs a fixed setup plus a per-expert charge. Dense work runs independently for each lane. During a transfer the current layer may acquire additional consumers. When no lane is ready the clock jumps to the next ready event.

| Profile | Setup | Per expert | Graph delay | Arrivals |
| --- | ---: | ---: | ---: | --- |
| burst | 8 | 16 | 40 | Simultaneous, constant graph time |
| stagger | 8 | 16 | 40 | Staggered with deterministic jitter |
| cheap | 1 | 0 | 40 | Same pattern, low transfer cost |
| slow_graph | 8 | 16 | 400 | Same pattern, longer graph delay |

For the staggered workloads, lane i starts after `(5 × i) mod layers` times the single-lane cost of an ungrouped cold layer plus its graph delay. After p completed layers its graph delay is multiplied by `(50 + (37 × i + 19 × p) mod 101) / 100`, rounded down. Every seventeenth transition with lane-specific phase adds three more graph delays. The same lane sees the same delay sequence under each policy, regardless of its chosen execution order.

The primary decision compares D of 32 to cyclic ownership on the stagger profile at each model's maximum available concurrency. A reduction in both expert payload fetches and elapsed service units on both models, with exact work conservation and zero bound violations, warrants an opt-in implementation test. Retain the other profiles, smaller groups, D of 8 and 128, single-key reads and a 64-slot control even if they disagree. The schedule remains experimental until tested separately on the actual engine. These timings are sensitivity assumptions. There is no mapping from the units to a particular SSD or CPU.

### Checks and reproduction

```sh
python3 tests/sweep_replay.py
python3 bench/sweep_replay.py --out results/trace/sweep.csv
```

The [independent checks](../tests/sweep_replay.py) compare 20,250 choices against an explicit ordering, enumerate two-layer examples and audit the multiset of every request, position, rank, layer and expert in 600 seeded simulations. They include unequal completion lengths and three- and five-slot caches.

## Relation to existing work

[Bevy](https://arxiv.org/abs/2611.04794) studies runahead, batching and lagging requests. [SpecPrefetch](https://arxiv.org/abs/2607.24787) uses an auxiliary predictor for transfer scheduling. [Dong et al.](https://arxiv.org/abs/2612.13265) separate the information available at the present step from the routes of unsampled tokens. This experiment asks how much can be done using only already revealed choices. It uses no predictor, substitute expert or request text. The comparisons here do not reproduce those systems.

[Routing the Speculation](https://arxiv.org/abs/2612.32635) examines the distinct active expert count of a verification tree. [Lan](https://arxiv.org/abs/2610.34440) connects deduplication to effective kernel bandwidth. The [Granite proposal study](draft-bounds.md) exposes a separate effect for storage-backed inference. Fewer expert keys can occupy more disconnected file ranges. For that reason this experiment keeps separate counts for rank computations, expert payloads and file ranges.
