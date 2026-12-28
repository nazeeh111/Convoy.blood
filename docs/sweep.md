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
python3 bench/sweep_report.py results/trace/sweep.csv --out results/trace/SWEEP.md
```

The [independent checks](../tests/sweep_replay.py) compare 20,250 choices against an explicit ordering, enumerate two-layer examples and audit the multiset of every request, position, rank, layer and expert in 600 seeded simulations. They include unequal completion lengths and three- and five-slot caches.

## What happened

The [162 configurations](../results/trace/SWEEP.md) met the [published decision rule](https://github.com/nazeeh111/Convoy.blood/blob/e376234e38ac350a7940e6181a8d926b0c09d52c/docs/sweep.md). Relative to cyclic owners on the staggered profile, payload fetches fell 51.1% for 16 OLMoE lanes and 58.8% for 12 Granite lanes. The maximum observed turn gap rose to 35 on each model. The service limits for those cells were 48 and 44 turns. The greater number of available cohorts in one cell than another affects the raw totals. The comparisons are within cells.

At **four lanes**, layer order increased fetches by 6.3% and 7.0% respectively. In each case every requested expert required a new load. A shorter threshold of eight turns helped at four lanes but yielded fewer savings at maximum concurrency. The 128-turn alternative gave only a small additional improvement on OLMoE and lost some savings on Granite. Its largest observed service gaps exceeded 100 turns. D of 32 remains the test setting.

Verify the stored results using the final report command above without fetching any trace files. It also checks the number of independent cohorts, conservation of rank work, separate transfer and compute costs, and the turn bound. Running the full event replay takes substantially longer than verifying the counters.

### Live test design

Compare cyclic ownership with D of 32. Fix four expert slots, four-key reads, tensor planes, synchronous computation and zero grace. The primary setting discourages OS caching on Darwin. Compare both the direct engine and streaming HTTP on Cues at every concurrency from one to 16. Use four matched repeats of the 24 evaluation prompts and alternate the first arm within each pair. Run ordinary caching separately at a smaller set of counts. Include the new maximum service gap and the maximum observed delay to first dispatch, as well as latency, throughput, peak memory and all I/O measures.

The primary statistic is the median change in expert loads across eight through 16 agents. A throughput recommendation also requires a higher median task rate, no median p95 regression and more than half the matched timing wins **in both scopes**. A result on this small model will not establish a larger-than-RAM speedup. Cyclic order remains the default.

## Live measurements

The [disk-oriented trial](../results/orders/disk/REPORT.md) and the [ordinary cache control](../results/orders/cache/REPORT.md) returned 8,064 exact answers on the same M4. Both changed just the owner selection in [Blood](../src/schedule.blood). These are measurements on Cues. The real router traces above and these timing runs concern different models.

| Median relative change | Expert loads | Positional calls/token | Process B/token | Task rate | p95 | Faster pairs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| F_NOCACHE engine | −12.9% | −17.9% | −13.4% | −5.0% | +8.5% | 15/36 |
| F_NOCACHE HTTP | −12.3% | −18.2% | −14.5% | +8.9% | +1.1% | 19/36 |
| Ordinary engine | −9.9% | −14.2% | — | +2.2% | +13.1% | 7/12 |
| Ordinary HTTP | −14.4% | −22.3% | — | +7.4% | −16.2% | 7/12 |

Disk medians cover 8 through 16. Ordinary medians cover 8, 12 and 16. At least one ordinary control cell had zero process disk bytes, so its relative change is undefined. The physical SSD counters include all processes. A file caching hint cannot guarantee a physical read. The [recorded decision rule](https://github.com/nazeeh111/Convoy.blood/blob/f050803af7dc139fcdc70caa248116f348f859a7/docs/sweep.md) **failed** for throughput and latency. Leave cyclic ownership enabled by default. The layer policy can reduce process bytes on this fixture. Measure it separately before using it on a latency-sensitive workload.

The longest observed sweep gap was 16 turns in the disk run and 19 in the ordinary-cache run. The 32-turn threshold never fired in those short trials. A separate [live stress test](../tests/scheduling.py) sets D to one, forces urgent turns and verifies all 32 answers, the limit of 17 turns and the interleaving control's rejection of the option. The turn limit applies to parked work, independent of time in the graph.

### Run the policy

```sh
./convoy serve --model examples/cues.gguf --lanes 16 --ctx 256 \
  --slots 4 --read-span 4 --cache-layout planes --sync --window-us 0 --sweep-turns 32
make verify-sweep
make sweep
python3 tests/order_results.py
```

The optional `--sweep-turns` accepts 1 through 4,096 owner turns. Omit the flag or use zero for cyclic service. This is distinct from `--window-us`, which limits intentional time spent waiting for arrivals. The matching runs use zero grace. A sweep can operate on single-expert reads too. `/metrics` includes `sweep_turns`, `urgent_turns`, `turn_gap_limit`, `max_turn_gap` and `max_first_dispatch_ns`.

The [full-precision record](../results/orders/parity.json), [five quantization cases](../results/orders/quantized.json), [conversation test](../results/orders/conversations.json), [Python](../results/orders/python.json) and [JavaScript](../results/orders/javascript.json) runs check the release build used for timing. The [read audit](../results/orders/reads.json) finds diverged consumers for 177 of the 179 shared fresh decode loads with grouping. The exact membership varies with arrival timing.

## Relation to existing work

[Bevy](https://arxiv.org/abs/2611.04794) studies runahead, batching and lagging requests. [SpecPrefetch](https://arxiv.org/abs/2607.24787) uses an auxiliary predictor for transfer scheduling. [Dong et al.](https://arxiv.org/abs/2612.13265) separate the information available at the present step from the routes of unsampled tokens. This experiment asks how much can be done using only already revealed choices. It uses no predictor, substitute expert or request text. The comparisons here do not reproduce those systems.

[Routing the Speculation](https://arxiv.org/abs/2612.32635) examines the distinct active expert count of a verification tree. [Lan](https://arxiv.org/abs/2610.34440) connects deduplication to effective kernel bandwidth. The [Granite proposal study](draft-bounds.md) exposes a separate effect for storage-backed inference. Fewer expert keys can occupy more disconnected file ranges. For that reason this experiment keeps separate counts for rank computations, expert payloads and file ranges.
