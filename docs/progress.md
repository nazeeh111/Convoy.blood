# Let a lagging request use the next available turn

```sh
./convoy replay --progress-order --ready-groups --include-prefill --explain
./convoy doctor --model "$MODEL" --progress-order --ready-groups --frontier --plan
./convoy serve --model "$MODEL" --progress-order --ready-groups
```

Remove `--plan` to run a local parity, dispatch and HTTP check. The [offline example](frontier.md) explains how much more progress skew would be needed for a proposed saving. Use `--progress-order` on its own to change only the service order. Add `--ready-groups` for immediate grouping and stall feedback. Neither option changes the default.

Two requests can be at the same layer and be far apart in the computation. The old layer preference cannot distinguish them. In the first two full OLMoE cohorts, [recorded service](../results/trace/frontier/whole.json) reached 45 and 68 rows of lead. In both [progress runs](../results/trace/frontier/advanced.json) it reached two. This is an observation. The live guarantee concerns **turns**, and does not impose a two-row lead limit.

## What the server can know

Each time a real graph parks with a valid expert selection, [Blood](../src/main.blood) stamps the pending row with the number of rows this request has already revealed. It increments once even when many prompt tokens share that row. The stamp is not a token count. No text, hidden activation, predicted route, sequence length, other request's KV or future work is needed.

The [scheduler](../src/schedule.blood) first protects due requests with the same [deadline test](service-model.md) as before. Only inside the eligible set does it prefer the smallest stamp, breaking ties cyclically. The choice is work-conserving apart from the existing explicitly selected wait policy. A running graph cannot block a ready one to catch up. An eligible hit takes precedence within the chosen request. The [existing feedback](adaptive.md) controls read width and the wait ceiling. Progress preference adds no new deliberate wait. It can change which work is present and therefore change actual waits.

A fresh request starts at zero. It can beat an older one with spare turns, but cannot displace the last eligible owner of a tight deadline. Shared service can renew multiple deadlines. A ready lane still gets service within the configured lane count in owner turns. A turn may include several keys. There is no bound here on OS scheduling or disk latency. An explicit relaxed sweep or a second fixed order conflicts with this option.

For a [dispatch audit](frontier.md), the analysis instead concatenates consecutive requests assigned to a physical lane. The measurement keeps the observed dependencies, including reuse of one lane by different requests. It does not reset the lane's row index at a request boundary. The policy's per-request stamp does reset.

## Compare like with like

The [route comparison](../results/trace/frontier/PROGRESS.md) uses full, uneven OLMoE and Granite histories and a second comparison on their prompts and first four decoder inputs. With progress priority, the default four-wide replay with immediate grouping checks **24 fixed settings** and two adaptive settings on five synthetic clocks. A progress-ordered fixed control uses the same preference. This separates an ordering improvement from evidence for adaptive reads. The archive comparison of short histories uses four of the five clocks. Full histories have a narrower fixed grid. A lower load count can coexist with more transfers or a worse last prompt.

```sh
./convoy replay --archive granite --lanes 12 --slots 8 --include-prefill --progress-order --ready-groups
./convoy doctor --model "$MODEL" --progress-order --ready-groups --compare --repeats 4 --plan
```

For live work remove `--plan` and save a new receipt with `--out`. Use the [hard-cap protocol](adaptive.md#what-would-justify-a-change) for claims under memory pressure. Changing the order adds matching fixed controls to the reported winners. The earlier stall-only control remains a separate reference. It changes both grouping and order, so that live comparison cannot isolate progress priority. The model-level acceptance gate and fixed serving defaults stay in force.

## Live parity on every lane count

[The read-only test](../tests/progress_live.py) used two existing 1.5 MB checkpoints and the same 16 public task definitions as the [independent reference](../results/graphs/ready-feedback.json). It alternates raw prompts and chat histories. The new rule matched **94,816 selected ranks, 2,576 token IDs and 512 HTTP streams** across the 32 configurations. Of 2,239 fresh loads that served multiple decoders, **1,603 served a pair with differing generated prefixes**. The maximum service gap was 15 and never exceeded the configured lane count. Layout and compute overlap vary with that count. These are correctness checks.

The [aggregate receipt](../results/trace/frontier/live.json) preserves counts, input fingerprints and order costs. The driver checks per-rank selection and decoder membership during collection. Replaying the summary alone cannot establish the original membership or recheck HTTP text. The checkpoints were trained locally. A repeatable tail-latency win under an enforced RAM cap on pretrained weights remains open.

## A live loss on Cues

The [two-lane smoke run](../results/trace/frontier/pilot.json) tested 28 combinations of policy and transport. The tiny public checkpoint used two slots and a two-token cap. One paired block supplied eight tasks per combination, for 224 total. The wide control allowed two adjacent experts and the nonzero wait ceiling was 32 μs. HTTP used inherited connected sockets and natural caching. None of the servers showed the required I/O contrast. This busy host was also running correctness checks. These measurements test the comparison path and illustrate a loss. They cannot rank policies reliably.

| Transport | Policy | Tasks/h | p95 and max ms | Peak MiB | Drive reads/token |
| --- | --- | ---: | ---: | ---: | ---: |
| Engine | Adaptive progress | 43,616 | 407.29 | 15.73 | 1,349.50 |
| Engine | Fastest fixed, nearby 1/0 | 78,306 | 237.10 | 15.64 | 748.12 |
| Engine | Best tail, progress 1/32 | 76,799 | 145.59 | 15.77 | 888.50 |
| HTTP | Adaptive progress | 35,834 | 381.31 | 16.30 | 2,183.00 |
| HTTP | Fastest fixed, nearby 1/32 | 84,142 | 324.81 | 16.38 | 626.50 |
| HTTP | Best tail, nearby 2/32 | 62,495 | 158.28 | 16.23 | 923.38 |

The two numbers after a policy give maximum keys per read and maximum grace in microseconds. With only eight observations p95 is the maximum. Drive counts include other applications. The OS reported zero process disk bytes for the adaptive HTTP arm despite the high whole-drive counter. It would be incorrect to attribute those operations to Convoy.

## Reproduce

```sh
python3 -B -E -S tests/progress.py
python3 -B -E -S tests/progress_live.py
# With the locally trained Shakespeare model, print fresh counts without saving prompts
python3 -B -E -S tests/progress_live.py --language "$SHAKESPEARE_GGUF"
./convoy report results/trace/frontier/pilot.json --explain
# After a CPU build with the stock reference and Cues
./convoy doctor --model examples/cues.gguf --progress-order --ready-groups --frontier \
  --compare --lanes 2 --slots 2 --tokens 2 --window-us 32 --cache-control natural --out pilot.json
# With the pinned local archives
python3 -B -E -S tests/order_traces.py
python3 -B -E -S tests/order_traces.py --progress-order
python3 -B -E -S bench/progress_study.py --out build/runs/progress.json
```

The recording host paused for its disk reserve at trial 103. All 12 full-history runs and the first 91 short controls were checked in Blood. The final 53 short controls are predictions from the independent scheduler, including all warm cases. The receipt marks the boundary with `native_prefix`. The verifier initially applied the warm no-wait rule to fixed policies, which may deliberately wait. The corrected verifier applies it to adaptive and zero-grace controls. No completed trial was changed. The first 103 trials retain the original collector hash. A fresh collection uses the corrected source.

The first full-history replay checks the pre-index command's event digests. The second reconstructs the new work order from those same source selections. The [collector](../bench/progress_study.py) checks the new binary against a separate scheduler model with original rank destinations, batch boundaries, waits and releases. It uses private append-only checkpoints. Rerun with the same destination after a pause. A changed executable, source, trace or completed row fails the resume check. The [report generator](../bench/progress_report.py) reuses the earlier fixed controls on the same deterministic clocks. Hardware timings do not enter that comparison. The [prediction check](../tests/progress_predict.py) runs the short histories without a compiler.
