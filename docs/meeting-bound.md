# Can two requests share an expert across token positions?

An overlap count alone can violate the graph's dependency order. Imagine one single-layer request selecting A then B, and a second selecting B then A. If each key is considered separately, two loads look sufficient. To use one load of A, the second request has to finish B first. To use one load of B, the first must finish A first. Both conditions cannot hold. Three loads suffice by running A, then sharing B, then running A for the second request. Four are needed if only equal token positions may meet.

The [offline optimizer](../bench/meeting_bound.py) measures that difference on recorded expert choices. It solves a restricted two-request problem exactly. It supplies bounds with more requests. The optimizer has access to the complete trace. The serving scheduler sees only the current parked rows.

## Rules of the experiment

Use the [pinned OLMoE and Granite suffixes](research.md), their original request order, disjoint complete groups and the same excluded prompt and early positions. A row refers to one generated position at one layer. Every rank must be computed once, and ranks in a row can be served in any order. A request can advance only after every rank in its current row has completed. Each load can serve a subset of the pending ranks selecting exactly that layer and expert. Each matching request retains its own rank and output.

**Cold dispatches only.** A load has no value after the dispatch. This removes persistent caching from the question. Keys cost one load each regardless of precision, neighboring IDs, batching, computation or device traffic. There are no stalls for simulated I/O, no wall-clock deadlines, no draft tokens and no route prediction. A lead W restricts the difference between the largest and smallest generated-position index **among the consumers of one load**. It does not limit the progress of unrelated lanes. A lead of one can join the third generated position of one request to the fourth of another.

The primary comparison is W of one against W of zero. Two and four test sensitivity. At zero, synchronizing every row realizes the exact minimum. Report all counts for 1, 2, 4, 8, 12 and, where available, 16 requests. Use the aligned cold load count as the denominator for the additional opportunity. The previous [arrival simulation](sweep.md) has a different denominator and includes cached weights.

## Lower bound from one key at a time

Ignore all ordering dependencies *between* keys. For one layer and expert, list each use as a token position and a lane. A group of uses is valid if its span is at most W and it contains at most one occurrence from any lane.

Start with the earliest uncovered occurrence at time t. Add the earliest remaining occurrence from every other lane in the interval from t through t + W. Repeat. This uses the fewest groups in the relaxation.

To see why, look at the group containing the earliest occurrence in any optimum. If this group omits an eligible lane, move its earliest eligible use into the group. If the group contains a later use from that lane, swap it for the earlier one. The displaced use can take the earlier one's place because it is no earlier than that use and no later than t + W. Every remaining occurrence is at least t. Neither operation violates the span or lane constraint. This yields an optimal solution with the greedy first group. Apply the same argument to what remains. The implementation assigns uses in time order to the earliest eligible group that has not served their lane, which realizes that construction.

The sum across keys is a lower bound on cold loads. Subtracting that count from aligned loads gives a ceiling on savings. The A/B example shows why the ceiling may be far too generous.

## Exact solution for two lanes

A meeting can only occur at equal layers. Encode each top-k row by a bit set of pending expert IDs. The dynamic program stores the best number of shared loads for each pair of row indices and residual bit sets. Each shared key saves exactly one load compared with independent cold execution.

**All currently common keys may be served together at an eligible meeting.** Consider a common key. If the two current uses do not share, at most one can share with a later use on the other side. To do so both ways would require each lane to advance before the other finishes its current row. Share the two current uses instead and, if needed, serve the displaced later use alone in its original position. This preserves or increases the number of shared keys. Repeat for the other common keys. Ordering within the row does not affect the original reduction order.

After those shared dispatches the optimizer takes one of three steps.

| Step | What happens |
| --- | --- |
| D | Finish the remaining ranks in both rows individually and advance each side by one layer. |
| A | Finish the left row and any intervening layers on the left. Advance exactly one token on that side, retaining unfinished ranks on the right. |
| B | Advance the right side by a token in the same way. |

These steps suffice. Two consecutive meetings have nondecreasing row indices on each side. Their advances differ by a multiple of the number of layers. Advance both by the smaller distance using D, then cover the remainder with A or B moves. The token difference stays within the allowed range along this path. Any intermediate common keys can be consumed without loss by the preceding argument. If one side has only partially completed its current row, the unconsumed ranks remain available. The optimizer must track them. A scheme that advances both sides after every match would miss cases where one row supplies two different matches with consecutive positions of the other lane.

Once no further sharing is useful, finish each remaining rank individually. Subtract the maximum number of matches from the two independent load counts. An explicit replay of the selected steps charges every skipped row and checks both the saved count and the total. The method is exact under these cold, fixed-route assumptions. It gives no service bound on the time a real request may wait.

## A feasible count for more lanes

Partition the requests into two groups. Within a group advance in lockstep and take the union of each row. A single dispatch serves every selected member of that group. A two-group match serves the corresponding members on both sides and remains valid for the original workload. Apply the exact two-side solver to these two sequences of unions. Also allow the fully aligned plan.

Try the first half against the second, alternating lanes and each single lane against all remaining lanes. Remove complementary duplicates. Keep the best feasible schedule per cohort. This count is an upper bound on the minimum number of loads. Its saving is a **lower bound** on the best possible saving. There is no claim of an optimal schedule for three or more independent lanes.

## Checks and context

[Independent enumeration](../tests/meetings.py) tries every compatible nonempty subset of current consumers for every key, including executing a matching key for one request alone. It does not assume the three-step recurrence. Tests also solve the one-key relaxation by exhaustive partitions, exercise partially completed rows, compare both lane orders and check the bounds with more than two requests.

```sh
python3 tests/meetings.py --algorithms-only
python3 bench/meeting_bound.py --out results/trace/meetings.csv
```

[Bevy](https://arxiv.org/abs/2611.04794) studies scheduling concurrent offloaded requests and batching available work. [XShare](https://arxiv.org/abs/2602.07265) studies batch-aware expert selection. The question here keeps the complete selected sets fixed and asks how far different token positions can align subject to the causal order. This is a model of read counts. It does not reproduce a GPU implementation or claim priority for a scheduling method.
