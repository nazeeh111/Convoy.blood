# Which scheduling choice cost time?

```sh
./convoy replay --ready-groups --explain
```

This command needs Python 3.11 or newer. It takes the same recorded routes through several schedules. It finds a decision that contributed to a slowdown, changes **only that choice**, and reports who gained time and who lost it. All times are simulated. The command opens no model and changes no serving settings.

The first result on the bundled language sample illustrates why the second test matters. In wave two, three lanes are ready. One policy combines three selected experts. A fixed setting takes one. Switching permanently to the fixed rule one decision earlier saves **7.814 ms**. Taking just its first action and returning to feedback saves **0.294 ms**. Five of eight requests get slower. The largest cost falls on task 16, which finishes **1.827 ms later**.

| Time through the end of that wave | Saved by changing one choice |
| --- | ---: |
| Expert reads | −610.4 μs |
| Rank computation | 0 μs |
| Deliberate waits | −37.0 μs |
| Idle time until graph work becomes available | +941.4 μs |
| **Net** | **+294.0 μs** |

The other result concerns task four. Decision 62 belongs to lane five. Replacing a read with a wait of up to 100 μs saves **3.890 ms** for task four in this simulation. No task finishes later. Later reads and graph arrivals change when this one choice changes. These results are specific to the [synthetic prices](route-lab.md#what-the-clock-models). They do not justify introducing a wait on a warm server.

## Replay a saved run

```sh
./convoy replay --example capacity --explain --ready-groups
./convoy replay --audit-log results/capacity/first.jsonl --experts 224 --explain --ready-groups
```

Both use [two recorded responses](../results/capacity/first.jsonl) from a generated 36.23 GB [capacity test](capacity.md). The model is unnecessary. The input includes 714 selections. Removing prompt evaluation leaves 224 decoder ranks. The default replay here uses two lanes and four slots. Under the cost-per-expert clock, changing the 70th choice from a 38 μs wait to an immediate transfer saves 38 μs. The original capacity run used a different policy and eight slots. Its measured times do not enter this calculation.

For a local engine log, pass the **total number of experts per layer**, which can exceed the largest ID in your sample. The original engine audit records actual choices but omits this dimension. Use the value from the matching `./convoy inspect --model "$MODEL"` output. Match the effective read span, slot count, wait ceiling and lane count you want to study. For example, to pipe a Cues run directly into replay with no audit file on disk, use the following after building.

```sh
./convoy engine --model examples/cues.gguf --audit --ready-groups --lanes 2 --slots 4 \
  < results/capacity/requests.jsonl | ./convoy replay --audit-log - --experts 8 \
  --lanes 2 --slots 4 --ready-groups --explain
```

The [reader](../bench/audit_log.py) accepts up to 8 MiB of Convoy engine JSON Lines from one run with up to 16 requests. It groups interleaved records by request number and restores submission order. Each observed request must end successfully, exactly once. It checks contiguous IDs starting at one, consistent model labels, expert counts per token, bounds, distinct choices, chunk sizes, layer order and decoder lengths. It infers the layer count and effective prompt batch from the actual rows. A partial final wave retains its empty positions. An immediate stop can leave a task with no decoder graph at all.

A log alone cannot establish the identity of the model, independent greedy parity, or the absence of a completely missing final request. A wrong expert count larger than all recorded IDs may still be plausible. Use the live diagnostic to check a trusted model.

```sh
./convoy doctor --model "$MODEL" --prompts examples/workload.json --lanes 2 --explain --plan
./convoy doctor --model "$MODEL" --prompts examples/workload.json --lanes 2 --explain
```

The diagnostic runs its [ordinary audit](adaptive.md#start-with-a-file-you-already-have). Explanation adds CPU replays using the same selected decoder rows. Build the stock reference for the independent rank check. The analysis uses the intended wave layout and synthetic arrivals. Add [`--include-prefill`](route-lab.md#include-the-prompt) to include prompt selections and the longest time to complete a prompt. The default skips prompt rows. Neither mode reproduces the original process clocks, network delays or operating system interference.

**Keep logs private.** Raw audit output contains generated text, token IDs and selections. The diagnostic output excludes these values and local paths. It does include request positions, layer and lane numbers, group sizes, queue ages, work counts and timing differences. A distinctive workload might still be recognizable. Do not publish a private receipt.

## What the comparisons mean

* **Total** uses the price profile with the largest positive relative increase in total wave time over the fastest fixed policy at that price. Within that profile it examines the wave with the largest absolute increase.
* **Slowest** uses the price profile with the largest relative increase in maximum request latency over its best fixed maximum. It follows the same slow adaptive request under both schedules, even when another request becomes the slowest one.
* **Largest added delay** compares every task against one [fixed candidate](route-lab.md#how-to-read-the-result) selected across all five prices. It takes the largest absolute increase in a matched request. A better aggregate result can hide an individual loss.

With `--include-prefill`, **Last prefill** follows the task whose prompt ranks finish last relative to its arrival. It compares against the fixed rule minimizing that maximum. The separate `impact.prefill` object includes every task's contribution to the counts of earlier and later prompt completions. Finishing the last prompt rank precedes token sampling and HTTP delivery.

Each comparison can report no loss. When several comparisons identify the same decision and policy, the text groups their findings. Use `--json` for full precision. A positive `isolated_saving_ns` means the single edit helped its target. The `impact` object recomputes the total, the new slowest task and the largest individual delay across all waves. `isolated_delta` gives the signed time and work saved up to the target completion. A negative entry means extra work or time. The read, compute, wait and idle terms include all lanes. The same arrival time cancels when comparing one task.

## Isolate one choice without assuming a smooth response

Count each owner turn and deliberate wait in the original adaptive wave as one decision. Idle polls do not count. Let **H(k)** be the target time when the first *k* choices use feedback and all subsequent choices use the fixed rule. The picker can only observe the current queue, selected ranks and earlier timings. It never sees the experiment label. A fixed cyclic suffix must honor outstanding turn deadlines from the adaptive prefix. Both endpoints are checked against the original schedules.

If the all-adaptive endpoint takes longer than the all-fixed endpoint, some adjacent pair must have a positive difference. Split the interval at its midpoint. The signed changes on the two halves add up to the original positive difference, so at least one half still has a positive difference. Keep the half with the larger change. Repeat until the endpoints are consecutive. This needs at most the ceiling of the base-two logarithm of the decision count in additional midpoint runs. Each run can still cost a full simulated wave. The method finds **one** contributing decision. It need not be the first or the largest.

The two resulting schedules share their entire prefix. At the selected decision the checker compares queue ages, pending ranks, cache order, feedback state, arrivals, progress and completion clocks. It reruns the same fixed action at that position, then returns to adaptive decisions using the stall actually incurred. It checks the single change independently because a different suffix can reverse the result. The schedule recomputes later requests from graph progress. Reusing the old sequence of disk calls would suppress this effect.

## Check it independently

```sh
python3 -B -E -S tests/decision_examples.py
python3 -B -E -S tests/decision_graphs.py
python3 -B -E -S tests/audit_input.py
# After building, with the pinned Blood compiler and C++17
python3 -B -E -S tests/decision_native.py
# With the local Cues checkpoint
python3 -B -E -S tests/audit_input.py --live
python3 -B -E -S tests/route_lab.py --live
```

The [offline tests](../tests/decision_examples.py) check 131,070 small sequences with positive endpoint differences, including nonmonotone paths. They independently parse 38,742 ordered events across 60 branches, reconstruct every completion and check the time deltas. They also check 270 matching prefixes on uneven workloads. The [broader test](../tests/decision_graphs.py) repeats all three comparisons on 15 recorded [GGUF fixtures](model-coverage.md) covering three graph families and one to 16 selected ranks per token. On 6,345 decoder ranks, all 45 comparisons exposed a contributing decision. In isolation, seven of those changes made the target slower and one left it unchanged. A positive boundary comparison alone would have led to eight misleading recommendations.

The [compiled test](../tests/decision_native.py) builds a temporary program with a switch between the existing policies. The scheduler, loader, grouping and feedback source files stay byte-identical. The test compares the endpoints with the original executable and the intervening schedules with the independent simulator. It checked **256 compiled runs, 139,699 events and 45,888 rank destinations** with the symbolic host. The four prompt-inclusive objectives added **28 compiled runs, 66,975 events and 43,232 rank destinations**. No such test switch is installed in the server.
