# Does the Q4_0 HTTP win come from sharing?

The [calibrated comparison](../results/q4/REPORT.md) selected a compute worker for interleaving, synchronous execution for Convoy, and pre-eviction work only for Convoy. Even one agent was faster on the latter configuration. At one agent no two requests can share a load. A difference in that cell must have another explanation.

## Four matched configurations

Hold the model, four 6,912-byte slots, input order, context, single-key reads, zero grace, CPU graph threads, HTTP transport and file caching fixed. All arms use the same executable. The comparison adds one change at each step.

| Arm | Owner and compute rule | Change from previous row |
| --- | --- | --- |
| worker | Interleaved, separate compute worker | Selected interleaved HTTP configuration |
| sync | Interleaved, synchronous | Remove the worker and its overlap with reads |
| share | Convoy, synchronous | Allow every actual matching request to consume a selected key |
| drain | Convoy, synchronous, service before eviction | Also serve currently pending hits before overwriting a slot |

Within each concurrency, pool four matched trials per arm. Each trial uses 24 evaluation prompts. Balance the arm order so every configuration appears once in each position and follows every other configuration once. Use every concurrency from one through 16. The 256-trial run uses a fresh randomization relative to tuning. No settings are reselected.

The primary contrast is **share versus sync**. Report the median within-concurrency relative changes in expert loads, task rate and p95 at eight through 16 agents, along with individual matched rate wins. A recommendation for sharing on this workload requires fewer loads, a higher rate, no median p95 increase and more than 18 of 36 matched rate wins. Show worker removal and eviction assistance separately. At one agent, require zero cross-request consumers. Retain timing losses at every scale.

For a given concurrency the ratio of drain to worker throughput is the product of three ratios, one for each transition above. This identity is exact for the pooled cell. It does not imply that the median ratios multiply, that effects are independent or that a different ordering of interventions would give the same decomposition.

```sh
python3 bench/q4_control.py build/runs/q4-control --reserve-gib 40 --min-free-percent 16
python3 bench/control_report.py build/runs/q4-control
python3 tests/control_results.py
```

## Measured effects

[All 6,144 answers](../results/q4-control/REPORT.md) matched. The [decision rule](https://github.com/nazeeh111/Convoy.blood/blob/8731d34056437a466afab67afe9f686f031d27d0/docs/q4-control.md) passed by a narrow margin. At eight through 16 lanes, sharing reduced expert loads at all nine counts. The median reduction was 15.6%. The median task rate rose 7.3% and the median p95 change was −0.003%, effectively unchanged. Sharing won only 20 of 36 matched timing pairs. Pooled throughput fell at 12 and 13 agents.

Turning off the worker gave the largest observed median throughput change, +65.5%, and won 36 of 36 matched pairs. Eviction assistance on top of sharing reduced loads a further 10.4% but cost 1.5% throughput in the median. This explains why a comparison between two independently tuned configurations cannot establish a large gain from sharing by itself. With one agent every arm loaded exactly 3,656 groups across four repeats and no read had multiple decoding consumers. Their completion rates still differed.

This study uses a small working set on a busy host. It gives no general reason to turn off I/O and computation overlap on a larger checkpoint. Use `--sync` for a direct comparison on the intended workload. The [per-level differences](../results/q4-control/changes.csv) are signed fractions relative to the base.

Use the [same build and Cues fixture](benchmark.md) as the four-way comparison. The memory check is Darwin-only. This follow-up measures the HTTP configuration difference under ordinary file caching. It does not estimate large-model throughput or isolate physical SSD operations.
