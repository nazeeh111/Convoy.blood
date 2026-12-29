# How much sharing can a timed run certify?

A tracing run can identify individual consumers of a fresh expert load. A timing run omits those callbacks to avoid measuring the audit itself. The counters still constrain what must have happened. This **post hoc diagnostic** uses the reply bytes, the known Swatch graph and the counters already recorded during timing. It has no role in choosing a configuration.

The calculation needs neither an assumed order of arrivals nor a prediction that the timed run routed every token identically to the reference. It relies on the runtime counting each selected rank exactly once, the reported output text representing the accepted tokens, and the fixed graph shape. Those conditions are tested separately in the [instrumented audit](swatch.md). The analysis cannot detect a faulty counter by itself.

## 1. Bound the number of consumers of fresh shared loads

A decoder is a request that has already generated at least one token. A dispatch applies one expert in one layer. Each decoder in that dispatch contributes exactly one rank because top-k IDs within a position are distinct. A prefill lane can supply several positions. A **shared decoder load** is a fresh expert load used by at least two decoders. It can also have prefill consumers. A grouped read may contain several separate expert loads.

These symbols name per-trial counters from the [Blood scheduler](../src/schedule.blood). An extra lane is a participating lane after the first, counted independently for each dispatch.

| Symbol | Counter | Meaning |
| --- | --- | --- |
| D | `decode_rank_outputs` | All decoder rank destinations |
| X | `decode_additional_lanes` | Sum of the number of decoders beyond the first in each dispatch |
| U | `additional_lanes` | All extra lanes, including prefill |
| A | `additional_lanes_on_miss` | Extra lanes on loads |
| M | `decode_misses` | Loads used by at least one decoder |
| S | `decode_shared_reads` | Loads used by at least two decoders |
| H | `max_decoders_on_miss` | Largest decoder count on any load |
| N | configured agents | Upper bound on simultaneous consumers |

There are D − X dispatches with a decoder. Of these, B = D − X − M are hits. Let F count the extra decoders on fresh loads. The following lower and upper bounds come from counting spare places on the two sides.

* Each of the S shared loads has at least one extra decoder. When S is positive, one load attains H. Thus F is at least S + max(0, H − 2).
* At most U − A extra lanes are available on hits. At most B × (N − 1) extra decoders can fit on those hits. Subtract either cap from X to get another lower bound on F.
* F is at most X, at most A, and at most S × max(0, H − 1).

Take the greatest lower bound L and the smallest upper bound R from this list. The number of decoder destinations on shared loads lies between **S + L and S + R**. When a receipt lacks the all-lane counters the implementation omits their constraints. A zero upper bound on F leaves no fresh joint decoder work.

To include hits, let J count all dispatches with two or more decoders. A joint hit accounts for one to N − 1 extra decoders. At least X − R and at most X − L extras occurred on hits. Thus J lies between S + ceil((X − R)/(N − 1)) and S + min(B, X − L). The ceiling gives zero when there is no remaining work, including N = 1. Add X to either endpoint to count joint decoder destinations.

## 2. Require disagreement in an already generated position

One block has 32 distinct six-character answers in a byte vocabulary. Each accepted character is followed by a forward pass to choose either the next character or EOS. There are three layers with two selected experts each. Each emitted prefix therefore gives six decoder rank destinations.

Call a prefix ambiguous if **any other answer in this block starts with it**. Count its six rank destinations in Q. Count each occurrence separately. This deliberately overestimates opportunities for agreement because it ignores whether the peers could be on the same layer at the same time.

Two unambiguous prefixes from different requests must disagree somewhere in their common length. Otherwise the shorter is also a prefix of the other answer. Thus a load with two unambiguous consumers certifies divergence, even without knowing which requests they were.

Among the S shared loads there are at least W = max(0, S + L − Q) unambiguous decoder destinations. Let Z = max(0, L − Q). At least the following number G of loads must have two or more unambiguous consumers.

* At most Q loads can have fewer than two, since each such load must consume at least one ambiguous destination. This gives G ≥ S − Q.
* Allow one unambiguous consumer on every shared load. The remaining Z need at least ceil(Z/(H − 1)) loads. A load has at most H decoders.

Use the larger of those bounds and zero. At most S − G unambiguous destinations can fall outside these certified loads. Consequently **at least Z + G decoder destinations** were served on a fresh load alongside an already-diverged peer. The zero case uses the same convention as above. These are rank destinations. One generated token contributes six of them.

A separate lower bound counts pairs of differing consumers. Distribute W unambiguous destinations over S loads. The sum of pair counts is minimized when group sizes differ by at most one. Moving an item from the larger of two groups to the smaller decreases the sum whenever their sizes differ by two or more. For W = kS + r with 0 ≤ r < S, the bound is S × k × (k − 1) / 2 + r × k. With no shared loads it is zero. Repeated meetings of the same requests at different experts count separately.

## 3. Separate prefill tiling from decoder tiling

For this particular F32 model all three matrices of a routed destination meet the [kernel shape requirements](neon.md). A set of inputs either takes all three tiled projections or none. Divide `neon_vectors` by three to obtain V, the tiled destinations. Let P be the number of prefill destinations.

* At least V − P tiled destinations were decoders. Also, every dispatch is broken into groups of eight with at most one singleton tail on the ordinary path. A dispatch with d decoders therefore tiles at least d − 1 of them. Summing gives a second lower bound X.
* At most min(D, V) tiled destinations were decoders. A lone decoder needs a prefill lane in the same dispatch to be tiled. At most U − X such mixed dispatches can occur. Add that to the upper bound for joint decoder destinations to get a second cap.
* If at least T decoder destinations used the tile and at least Z + G had a diverged peer on a fresh load, at least max(0, T + Z + G − D) met both conditions. The two consumers may be in different register tiles of the same dispatch.

These bounds are conservative. They do not claim that the extremes can always be achieved simultaneously. The calculation must be redone for another routing width, tokenizer, early-stop behavior or tile policy.

The [crossed kernel study](../results/runtime/CONSUMERS.md) applies these bounds to six policies under the same task blocks. In the 16-agent grouped NEON server, at least 2,062 decoder destinations shared fresh weights with a diverged peer. At least 1,477 of them also used the tiled projections.

## Verify

The [implementation](../bench/consumer_bounds.py) bounds each trial before summing counts. Across the original 16-agent HTTP runs, single-key sharing recorded 884 shared decoder loads. At least 180 had already-diverged consumers, covering at least 2,099 decoder rank destinations with a differing peer. [The full table](../results/swatch/performance/CONSUMERS.md) reports the grouped case and the controls.

```sh
python3 -B -E -S tests/consumer_bounds.py
python3 -B -E -S bench/consumer_bounds.py results/swatch/performance --check
python3 -B -E -S bench/consumer_bounds.py results/runtime --kernel --check
```

The [independent tests](../tests/consumer_bounds.py) enumerate 5,312 combinations of small partitions, hit assignments and prefixes. Another 512 seeded schedules mix prefill and decoder positions, including singleton tile tails. Each test computes the actual recipients, differing prefixes, pairs and tiled jobs before checking the bounds. The tests also compare with the recorded members of every shared decode miss in the two earlier Swatch audit arms. With Cues and the independent engine built, `python3 -B -E -S tests/consumer_bounds.py --live` checks fresh-load bounds against actual decoded prefixes and reader lists on three live policies.
