# Which requests expose the fixed policy's worst trade-off?

```sh
./convoy report --explain
```

This reads the public [eight-lane](../results/adaptive/ready/mixed-8.json) and [sixteen-lane](../results/adaptive/ready/mixed-16.json) comparisons. It needs Python 3.11 or newer and no model or build. Use your own [comparison](adaptive.md#compare-the-same-requests-under-changing-conditions) with `./convoy report --explain trial.json`. Add `--out cases` for the full precision tables, then add `--check` to verify them against the receipt. The report never changes the active scheduler.

If a single policy has to serve everyone, a good average can still hide large delays on individual tasks. In the 16-lane HTTP run, three task IDs suffice to establish the best worst delay for the entire tested fixed grid. The following rows come from the [full proof table](../results/adaptive/ready/cases/proof.csv).

| Task | What it shows in the pooled 16-lane HTTP comparison |
| ---: | --- |
| 1 | This task accounts for six fixed policies in the proof. Each lost at least 405.64 ms to a fixed rival here, including the throughput winner. |
| 8 | Nine other policies lost at least that much here. |
| 15 | The last policy, deadline order with width two and zero grace, reached its worst delay here. |

The three rows describe one smallest set. Several choices may work. **Keep all the original requests in the workload.** Removing the other clients would change the opportunities to share expert reads. These IDs tell you where to look in the recorded runs. For a private workload each ID is the one-based position in the input array.

## What the measurement means

For every pair of policies, match the same task in the same block and submission position. Keep the first and second halves of HTTP separate. The direct engine has one inbox with its own admission clock. When the same task appears several times in the same block and condition, average the paired completion-time differences in that block first. Take the median of those signed block differences. For an even number of blocks, use the average of the two middle differences. Positive means slower.

For each policy, find its largest such delay over all tasks, conditions and fixed rivals. The rival can differ between tasks but must stay the same across the blocks of one comparison. The fixed limit is the smallest of those worst delays among the tested fixed policies. Every fixed policy can be compared with itself, so this limit is at least zero. The separate feedback policy cannot enter the fixed set. Adaptive is scored against exactly the same fixed rivals.

| Scope | Lanes | Best fixed delay | Adaptive delay | Adaptive advantage after dropping one block |
| --- | ---: | ---: | ---: | ---: |
| HTTP | 8 | 424.064 ms | 420.676 ms | −127.408 to +21.096 ms |
| Engine | 8 | 170.623 ms | 405.440 ms | −340.509 to −47.163 ms |
| HTTP | 16 | 405.642 ms | 596.451 ms | −219.769 to −65.639 ms |
| Engine | 16 | 86.853 ms | 48.952 ms | −60.281 to +64.300 ms |

The two pooled gains can reverse. In the 16-lane engine, adaptive had the smaller typical worst delay by this measure, but the actual [slowest completion](../results/adaptive/ready/REPORT.md) still took 37.7% longer than the best fixed maximum. For 16-lane HTTP, adaptive's largest median delay occurred on task 14 in the first half. That task is absent from the three-task fixed proof because the proof concerns only fixed candidates.

These are retrospective comparisons on the same tiny language checkpoint, hardware and four blocks with cache hints. Variation across trials includes host interference. A lower value does not establish a causal explanation, higher throughput or improved p95. The [promotion criteria](adaptive.md#what-would-justify-a-change) stay unchanged.

## How to check the minimum

1. Read [limits.csv](../results/adaptive/ready/cases/limits.csv). For a fixed policy to beat the reported limit, every one of its median paired delays must be strictly smaller. The selected policy actually attains the limit.
2. For each input, mark every fixed policy with at least one delay at or above that limit. A group of inputs rules out a smaller limit if their marks cover every fixed policy. Enumerate groups of one task, two tasks and so on, breaking ties by increasing task ID. The [implementation](../bench/task_tradeoffs.py) uses at most 16 task IDs. This is an exact search over at most 65,536 subsets.
3. Repeat with each block omitted in turn. Recompute all medians, fixed winners and limits from the retained observations. A task with no observations in a subset contributes nothing to that comparison. To find one group of tasks covering the pooled and omission results together, mark a separate target for each policy in each comparison. The associated CSV rows are labeled `all`. A zero bound follows from self-comparison and requires no supporting rows.
4. In [proof.csv](../results/adaptive/ready/cases/proof.csv), check the fixed policy, opposing fixed policy, input and phase in each supporting row. Durations in CSV are exact nanoseconds. A value such as `1622566083/4` means the average and median operations produced a quarter-nanosecond fraction. Displayed milliseconds are rounded.

```sh
./convoy report --explain --out results/adaptive/ready/cases --check
python3 -B -E -S tests/task_delays.py
```

The [independent checker](../tests/task_delays.py) recomputes differences directly from individual request pairs using scaled integers. It checks every supporting row and rules out all smaller sets, including those for all the block omissions together. It also checks sparse blocks, exact ties, altered inputs and an example where repeatedly taking the input covering the most remaining policies would require too many inputs.

Use [CPU replay](decision.md) to investigate a specific scheduling choice separately. The simulated clock cannot attribute a measured delay to a particular read.
