# Should this model group reads?

A wide read can save three system calls per extra expert. It can also keep an older request behind a larger transfer. A warm page cache can change the answer inside a single process. Convoy offers a local check, a live controller and a paired comparison. **The server still defaults to fixed single reads and a 100 μs maximum grace period.**

Add [`--progress-order`](progress.md) to prefer the least advanced request inside the eligible set. In a comparison this adds the same order to the fixed controls. Use [`--frontier`](frontier.md) to explain the engine's logical loads from recorded slot assignments.

## Start with a file you already have

After the [normal build](../README.md#run-the-server), use Python 3.11 or later. The launcher resolves the project tools relative to its own directory. The probe never downloads weights, starts a public listener or rewrites a model.

```sh
MODEL=/path/to/local.gguf
./convoy doctor --model "$MODEL" --plan
./convoy doctor --model "$MODEL"
./convoy doctor --model "$MODEL" --fit
./convoy doctor --model "$MODEL" --replay
```

[Route replay](route-lab.md) checks candidate policies on the actual decoder selections from the probe. It performs no additional model reads. Use `./convoy replay` to try it before building. With `--explain`, the [decision analysis](decision.md) reruns individual choices in memory and checks the effect on every other task.

The plan reads metadata only. It reports slots, rounded private KV, the number of planned requests and worst-case logical expert bytes over those requests. That byte count allows every layer to miss again on the next row. It is neither space allocated on disk nor a prediction of drive traffic. The [payload budget](preflight.md) leaves runtime scratch and OS caches outside the estimate. By default the diagnostic uses up to four lanes, a 256-token context, eight slots and half the estimated available memory for payload. A smaller fit may reduce an *implicit* lane count. An explicit `--lanes` or `--ctx` stays fixed. Inspect the proposed values before transferring them to serving.

Without `--plan`, the [diagnostic](../bench/doctor.py) runs these checks in order.

1. Get a single-sequence greedy answer for each rendered prompt. When `build/llama-batch` exists, the independent stock llama.cpp callback also records every selected rank. Otherwise the same build's unhooked graph supplies a token-only reference. Run `make baseline` to add the independent callback.
2. Audit concurrent Blood execution. Check input length, token IDs, end condition, prefill chunk boundaries, layer order, top-k cardinality and uniqueness. Only the empty final-layer callback of a non-final prompt chunk can be omitted. On a mismatch, the diagnostic locates the first differing position without printing the token values.
3. Reconcile fresh reads with the exact consuming requests and their original ranks. Two generated prefixes qualify as divergent only if a token differs at a position both have reached. Reaching a different length alone cannot qualify. A result of zero is valid. See [the verifier](../bench/read_audit.py).
4. Exercise streaming chat and raw generation through one server over preconnected HTTP sockets. Render the same ChatML input for the oracle. Check text, accepted counts, prompt counts and the terminal record. The ordinary HTTP API exposes no private token IDs. The exact ID and route comparison belongs to the separate engine audit.

For prompts with several chunks, add [`--include-prefill`](route-lab.md#include-the-prompt) to replay the entire selection history, with no extra inference runs. The diagnostic checks the number of prompt and decoder ranks against the live audit. This also includes requests with no decoder work.

The [cache bound](cache-bound.md) uses the observed order of layers and the configured capacity. It limits how many logical loads a better schedule could remove. A separate [exact calculation](wave-optimum.md) aligns each cohort by graph row, permits any within-row order and replays the actual slot choices of a future-aware optimum. Use `--fit` to check the full working set or the largest partial fit in fresh processes under the same byte limits. This optional confirmation is separate from the matched comparison.

The aligned count in the output is a what-if calculation on the actual selected decoder rows. Within each client wave, put the same decode step and layer together. Count one load per distinct expert, then split each consecutive run at the configured width. Assume a cold cache at each layer. This deliberately ignores real arrival skew and cross-step reuse. The engine witnesses and live HTTP counters describe what actually happened.

For a private workload, use `--prompts` with a [local JSON file](../examples/workload.json). The built-in sample spans both endpoints, multiline code and several languages. Use `--json` for machine-readable output or `--out` for a new private file. `--max-audit-ranks` bounds the route comparison before inference. Lower the context or number of inputs if needed.

## Find the requests that got slower

Use this sequence to check one file and one workload. Start with the supplied example or replace it with 2–16 tasks. A string is an exact raw prompt for `/api/generate`. An object with only `messages` is a chat for `/api/chat`. Each message needs a text `content` field and role `system`, `user` or `assistant`. The reference gets the same bytes that Convoy's default ChatML template renders, including every prior answer. Use at most 512 UTF-8 bytes per rendered input. Set `--ctx` high enough for the tokenized input plus the requested continuation. The loader rejects duplicate fields, extra options and unsupported message types.

```sh
./convoy doctor --model "$MODEL" --prompts examples/workload.json --lanes 2 --compare --plan
./convoy doctor --model "$MODEL" --prompts examples/workload.json --lanes 2 --compare --out local.json
./convoy report local.json --out local-report
./convoy report local.json --out local-report --check
```

With two lanes, the example has waves of two, two and one request. Each policy sees every task in the same shuffled order on four passes, twice per cache condition. The short wave stays in the comparison. This gives 20 requests per trial, even if you change the lane count. The built-in comparison retains its original four waves of full occupancy. Implicit concurrency can shrink to fit a smaller local sample. An explicit lane count larger than the sample is an error.

Open `local-report/index.html` with a browser. The [offline example](../results/adaptive/first/index.html) uses the first controller. Each bar shows the time difference between a pair of requests in launch order. A bar above zero means the adaptive request took longer. Select a bar or use the slider and arrow keys. Keep the request selected while switching scope, comparing a different fixed setting or changing from completion to first response. The adjacent process counters cover the entire HTTP wave or engine inbox. They cannot attribute an individual delay to disk activity.

The [text report](../results/adaptive/first/REPORT.md) is also available as `local-report/REPORT.md`. It identifies the slowest adaptive task and the task with the largest additional delay compared to the fastest fixed setting. These can differ. For exact times open `pairs.csv`. Match the task number to the original input array, starting at one. Block, wave and position locate that appearance within the run. In the engine, wave and position identify the same input order in a single inbox. Each row records first response and completion on both policies. Positive `extra_ns` means feedback took more nanoseconds. The flag for reduced caching records the requested hint. Check `waves.csv` for actual process and device counters.

The receipt leaves out prompts, generated text, token IDs, route sequences and local paths. It includes workload and route digests, endpoint choices, lengths, task positions and timings. Digests can confirm guesses about a small known set of prompts. Keep the receipt, its partial file and reports private. Resume with the same inputs and settings. The comparison refuses to append when the workload changes. Report regeneration needs Python 3.11 or newer and the receipt alone.

## What ran on the release build

The [first audit](../results/graphs/live-feedback.json), [filtered build](../results/graphs/filtered-feedback.json), [deadline build](../results/graphs/deadline-feedback.json) and [immediate grouping build](../results/graphs/ready-feedback.json) share the same model digests, native library, prompts, stock executable and ordered reference rows. Each covers every lane count from one to 16. Each of two checkpoints received the same 16 prompts per lane count, eight as chat and eight as generation. Independent stock llama.cpp supplied the reference once per model. Across 32 engine runs per revision, Convoy matched **94,816 ordered rank destinations and 2,576 accepted IDs**. All **512 HTTP replies** per revision matched their corresponding audited output and counts.

| Revision and checkpoint | Shared decoder loads | Already diverged | Different decode steps | Different ranks | Extra decoder consumers |
| --- | ---: | ---: | ---: | ---: | ---: |
| First · Cues | 460 | 451 | 236 | 204 | 626 |
| First · Shakespeare | 1,910 | 1,410 | 908 | 594 | 3,903 |
| Filtered · Cues | 450 | 424 | 199 | 192 | 628 |
| Filtered · Shakespeare | 1,910 | 1,351 | 887 | 581 | 3,966 |
| Deadline · Cues | 422 | 399 | 180 | 183 | 527 |
| Deadline · Shakespeare | 1,904 | 1,210 | 698 | 514 | 3,785 |
| Immediate · Cues | 456 | 441 | 207 | 215 | 696 |
| Immediate · Shakespeare | 1,921 | 1,419 | 801 | 608 | 4,106 |

The middle columns can overlap. They require a pair with different tokens at a common generated position. A one-lane check cannot claim any shared decoder load. Every run stayed within the configured service gap. The largest observed engine groups had 14, 11, 13 and 14 decoding consumers respectively. Across the 32 HTTP probes the first controller called the grace wait 16 times and grouped 543 reads. The filtered controller waited 4 times and grouped 172 reads. The deadline build waited twice and grouped 351. That build kept the original gap limit at all 16 lane counts, with 1,074 of 13,495 HTTP owner choices restricted by a full horizon. Immediate grouping combined 1,747 HTTP reads with no deliberate wait calls and a maximum observed gap of 10 turns. The timing grid below tests the trade-off with fresh controls.

These checks exercise correctness and the existence of cross-request sharing. They reuse small public prompts and two locally trained 1.5 MB checkpoints. They provide no evidence of a throughput win on a large pretrained model. All four runs alternate layouts and exercise synchronous and pipelined computation. The first two runs alternate cyclic order with an explicit sweep. The last two keep the strict lane limit throughout. Each audit records per-read destinations for offline inspection while the ordinary diagnostic emits aggregates only.

```sh
python3 -B -E -S tests/live_feedback.py --check results/graphs/live-feedback.json
python3 -B -E -S tests/live_feedback.py --check results/graphs/filtered-feedback.json
python3 -B -E -S tests/live_feedback.py --check results/graphs/deadline-feedback.json
python3 -B -E -S tests/live_feedback.py --check results/graphs/ready-feedback.json
# With the pinned Cues and Shakespeare checkpoints and make baseline
python3 -B -E -S tests/live_feedback.py --language /path/to/shakespeare.gguf \
  --ready-groups --out build/new-feedback.json
```

See [Cues](../README.md#small-reproducible-example) and the [language workload](language.md) for training and provenance.

## Enable feedback explicitly

```sh
./convoy serve --model "$MODEL" --lanes 4 --ctx 256 --slots 8 --adaptive-reads
curl -s http://127.0.0.1:11435/metrics
```

Use `--ready-groups` in place of `--adaptive-reads` to also [combine work already waiting](#group-work-that-is-already-waiting) during fast periods. Both options work in `engine` mode and require `--mode convoy`. The normal `--read-span` becomes a ceiling, four when omitted. A ceiling of one keeps single reads and disables intentional waiting. `--window-us 0` disables deliberate waiting even when grouping is active. Cache capacity, experts per layer and a 128 MiB limit per multi-expert extent can reduce the effective ceiling.

The [Blood controller](../src/adaptive.blood) starts at width one with no intentional wait. A transfer may overlap the previous worker's multiply. The worker records its finish time. After joining, Blood subtracts the intersection of that multiply with the read interval. A cache hit contributes zero exposed read time. The denominator covers an owner turn, including dispatch and the required joins. Idle time, admission and deliberate waiting are excluded. These elapsed times can include OS scheduling delays. They cannot identify physical media by themselves.

* Time the three matrix transfers separately. The filtered controller limits the vote to the smaller of exposed time and three times the median matrix time. One interruption on a single matrix has little effect on the vote. This also missed real delays concentrated on one matrix in the [first controlled replay](controller-replay.md#changes-at-equal-progress).
* The deadline build restores a bounded width vote when the same matrix dominates two consecutive turns. Both turns must have exposed at least 16 μs per key and at least half of their service time to reads, with the ordinary vote below half of exposed time. Restore at most the current exposed time or twice the previous exposed time, whichever is smaller. A hit, short read time, low stall fraction or different dominant matrix breaks the streak. This signal alone never grants a wait. A true bottleneck that keeps moving between matrices can still be missed.
* Every four owner turns, consider the filtered share of service time. Use at least 32 μs per fetched key as the denominator, with a one-key minimum. Very long turns are repeatedly halved along with their exposed duration until the denominator is at most 4 ms. Unclipped totals remain available.
* Double the width, up to its ceiling, only if at least three turns and the window as a whole spent at least half their measured time waiting for reads. Halve it, rounding up, when three turns or the whole window spent at most one quarter. Between those bands keep the width and disable intentional waiting. One slow outlier among three fast turns cannot widen the window.
* Only the high-stall band offers grace. At least three turns must individually qualify as slow without relying on a single dominant matrix. A current one-matrix signal disables waiting. Bound it by the configured window, one eighth of the latest filtered time per key and one eighth of the clipped mean filtered time per turn. A hit or a filtered read below 16 μs per key cancels grace immediately. Require a running peer, a fresh row and no ready hit or useful group. Subtract the age of every parked row and time spent scanning. Round the remaining time down to whole microseconds. A wakeup never resets a row's original arrival time.
* If a wait takes more than twice the requested time plus 1 μs, suspend intentional waits for 128 owner turns. A late wake can include time descheduled by the OS. Grouping already present work remains possible.
* Each group contains already selected, absent, contiguous expert IDs in one layer. Never fill a hole by reading an unselected expert. A shared hit or adjacent demand needs no waiting. When the previous multiply owns a different slot, a group can be read while that multiply runs. Join first if any destination is pinned or a parked victim must be served.

With `--adaptive-reads`, the [owner rule](../src/schedule.blood) now uses each pending row's remaining turns. When h rows need service within the next h turns, the next owner comes from that set. Use the earliest such horizon. Among eligible rows, prefer the nearest ready layer in forward order while the controller is wide, or the next cyclic lane while narrow. Shared work can free turns for other requests. The deadline test stays active even through a switch back to cyclic preference. `--deadline-order` uses the same check with a fixed layer preference, without feedback. Explicit `--sweep-turns D` above zero keeps the separate relaxed sweep rule instead. The [service model](service-model.md) checks cancellation, late arrivals and bounded grace, including a separate enumeration of all reachable three-lane states. With N lanes, cyclic service leaves at most N owner turns between opportunities for any continuously parked lane. With `--sweep-turns D`, the limit is N + D. Once urgent, at most N − 1 other owners can precede that lane because serving one renews its age. Group members never generate recursive owner turns. These bounds count scheduling decisions. A blocked system call or late OS wakeup can still increase wall time.

The controller reads no prompts, predicted experts, phase labels, OS memory levels or benchmark counters. Every conversation retains private KV and rank destinations. Storage feedback is aggregate state local to one loaded model.

### Reading the counters

| Field on `GET /metrics` | Interpretation |
| --- | --- |
| `adaptive_reads`, `adaptive_span`, `adaptive_peak_span` | Enabled state, current stall-based width and its peak. `widest_read` is the actual widest transfer and can exceed that peak with immediate grouping. |
| `ready_groups`, `adaptive_ready_groups`, `adaptive_ready_keys` | Immediate grouping enabled, transfers exceeding the stall-based width, and total keys above that width at issue time. A width-four transfer during a width-two vote counts as one such transfer and two extra keys. |
| `adaptive_slow_windows`, `adaptive_fast_windows`, `adaptive_increases`, `adaptive_decreases` | Windows classified and actual changes. Counts can differ at the ceiling and floor. |
| `adaptive_stall_ns`, `overlapped_read_ns`, `read_ns` | Exposed plus covered read time equals total read time in a successful adaptive run. |
| `adaptive_active_ns`, `adaptive_stall_permille` | Cumulative dispatch duration and last filtered, clipped fraction in thousandths. |
| `adaptive_filtered_ns` | Exposed time removed from voting. The full value remains in `adaptive_stall_ns`. |
| `adaptive_recovered_ns` | Time included in the width vote because a single matrix repeatedly dominated. |
| `deadline_order`, `tight_turns`, `layer_turns` | Deadline checks enabled, turns restricted by a full horizon shorter than the lane count, and turns that favored nearby layers. The two counts can overlap. |
| `adaptive_late_wakes`, `adaptive_wait_cooldown` | Late wake count and remaining turns with intentional waits suspended. |
| `adaptive_grace_ns`, `adaptive_wait_calls`, `adaptive_wait_ns` | Current upper bound, calls made and measured wall time inside those waits. |
| `adaptive_grouped_reads`, `adaptive_overlapped_groups`, `merged_fetches` | Wide transfers, those with measured overlap and the number of extra keys they carried. |
| `max_turn_gap`, `turn_gap_limit`, `max_first_dispatch_ns` | Observed service gap, permitted turn gap and observed maximum first-service delay. |

## Mixed workload on a small language model

The first two revisions ran eight and 16 lanes with four matched blocks at each setting. The [first](../results/adaptive/first/REPORT.md) and [filtered](../results/adaptive/filtered/REPORT.md) reports contain 6,912 replies each. All 13,824 matched. Each comparison is against the best fixed result **within that build and lane count**, selected independently per measure. Machine load varied between runs. Comparing raw speeds across the two builds would confound the revision with the time of measurement.

| Revision | Lanes | Scope | Adaptive tasks/h | Best fixed tasks/h | Rate change | p95 improvement | Slowest improvement |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| First | 8 | HTTP | 20,969 | 26,571 | −21.1% | −35.8% | −54.2% |
| First | 16 | HTTP | 31,622 | 36,034 | −12.2% | −8.3% | −18.8% |
| Filtered | 8 | HTTP | 28,489 | 29,845 | −4.5% | −36.4% | −22.9% |
| Filtered | 16 | HTTP | 42,989 | 43,321 | −0.8% | +12.3% | +7.0% |
| First | 8 | Engine | 53,094 | 48,841 | +8.7% | +5.2% | −11.6% |
| First | 16 | Engine | 79,739 | 86,772 | −8.1% | −24.4% | −20.1% |
| Filtered | 8 | Engine | 53,918 | 78,690 | −31.5% | −31.3% | −25.6% |
| Filtered | 16 | Engine | 106,696 | 120,433 | −11.4% | −1.7% | −6.0% |

In each of the 144 HTTP trials, the first half incurred at least twice as many process read bytes as the second half. All 16 adaptive servers switched widths both ways. The [first build](../results/adaptive/first/waves.csv) passed the full transition check in **0 of 8** trials. The [filtered build](../results/adaptive/filtered/waves.csv) passed **7 of 8**. It ended at width one in every trial but waited once in one eight-lane final wave. The filtering logic cannot observe a warm change until work has arrived.

The 16-lane filtered HTTP result is the most promising. Its p95 improvement stayed between 4.2% and 18.6% when dropping any one block and reselecting the best control. The same check moved throughput between −12.9% and +12.1%, and the worst completion between 7.8% slower and 16.7% faster. Of 256 individual pairs, 129 took longer than their matches with the fastest fixed setting. None of the runs qualifies to change the default.

[Filtered HTTP](../results/adaptive/filtered/server.csv) · [Direct engine](../results/adaptive/filtered/engine.csv) · [Paired requests](../results/adaptive/filtered/pairs.csv) · [Each omission range](../results/adaptive/filtered/effects.csv) · [Interactive report](../results/adaptive/filtered/index.html)

The first 16-lane run resumed after trials 7, 51 and 54. Its first pause used a 15 GiB disk reserve. The 1.5 MB model runs then kept 12 GiB of free space and 25% free memory between trials. Repeated startup and reference checks stay outside the clocks. These first two revisions use the same frozen comparison driver, which records the original stall counters and ignores additional diagnostic fields. The extra fields in the new server are available through `/metrics`.

### Eight-lane result on a small language model

[The first eight-lane grid](../results/adaptive/first/mixed-8.json) used the [Shakespeare checkpoint](language.md), four planar slots and synchronous compute on the 32 GiB M4. The model fits in memory. Its 15 GiB free-storage guard paused after trial 30. The harness checked the prefix before resuming. All 2,304 timed replies matched. On the HTTP side, every one of 36 trials had at least twice as many process read bytes in the first two waves as in the final two.

Removing one block could reverse the engine rate improvement. HTTP throughput lost under every omission. The [phase table](../results/adaptive/first/REPORT.md) shows a failure that rate alone would miss. Width moved both ways in all four adaptive HTTP trials, but no trial passed the complete warm-transition check. Process read bytes fell to zero in the last wave. One final wave still paid two wait calls. The observed time in those calls exceeded their requested budgets. A late wake can include OS descheduling.

Use the [original source revision](https://github.com/nazeeh111/Convoy.blood/tree/18da8da7c43e3864025c5b3dbb7c9adcaef92793) and the following flags for that grid. The model and [independent reference](../results/graphs/live-feedback.json) are pinned by the receipt. The offline checker reconstructs the six-token targets from the eight-token reference and recomputes all timing summaries, omissions and matched tails.

```sh
./convoy doctor --model "$MODEL" --compare --lanes 8 --tokens 6 --batch 32 \
  --slots 4 --sync --cache-layout planes --cache-control private --read-span 4 \
  --window-us 100 --repeats 4 --out trial.json
python3 -B -E -S bench/mixed_report.py trial.json --out new-report
python3 -B -E -S tests/mixed_results.py
```

The report command is available in the current checkout. It accepts multiple receipts from the same model, harness and settings at different concurrency levels. It separates [HTTP](../results/adaptive/first/server.csv), [direct engine](../results/adaptive/first/engine.csv), [all request waves](../results/adaptive/first/waves.csv) and [the strongest fixed controls](../results/adaptive/first/effects.csv). Timing on a busy Mac with descriptor cache hints cannot establish a gain under a hard RAM limit.

### Deadline order with the stronger fixed comparison

The [third comparison](../results/adaptive/deadline/REPORT.md) repeated the workload with the same models, native library and input bytes. It doubled the fixed controls to include the new order at every width and grace combination. The 272 trials completed **13,056 timed replies** with all expected responses. These were cache hints on a busy Mac. The 1.5 MB language checkpoint fits in memory. No hard RAM limit was active.

| Lanes | Scope | Adaptive tasks/h | Best fixed tasks/h | Adaptive p95 ms | Adaptive max ms | Rate change | p95 improvement | Slowest improvement |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 8 | HTTP | 23,060 | 23,907 | 1,830.92 | 2,091.04 | −3.5% | −19.9% | −27.4% |
| 16 | HTTP | 35,658 | 41,693 | 2,379.09 | 2,530.94 | −14.5% | −30.7% | −27.9% |
| 8 | Engine | 47,010 | 51,472 | 1,054.57 | 1,541.46 | −8.7% | −22.0% | −68.5% |
| 16 | Engine | 73,742 | 91,174 | 1,081.07 | 1,333.11 | −19.1% | −24.6% | −33.2% |

Each of the 136 HTTP servers showed the required contrast in process read bytes. All eight adaptive servers moved in both directions and seven passed the full transition check. Both HTTP throughput losses persisted under every single-block omission. At 16 lanes the fastest fixed setting used layer order, width four and zero grace. Cyclic order with the same width and grace had the lowest p95. For the best maximum, layer order with width two and 100 μs won.

The [HTTP waves](../results/adaptive/deadline/waves.csv) expose a cost of narrowing too far. In the first half at 16 lanes the adaptive policy loaded 1,130 experts in 554 batches. The throughput winner loaded 1,129 in 434. In the second half, feedback deliberately waited zero times yet issued **1,390 batches** against the winner's **564**. Warm requests can still benefit from grouping work that has already arrived. These observations cannot attribute the time difference to one mechanism.

[Inspect individual requests](../results/adaptive/deadline/index.html) · [HTTP](../results/adaptive/deadline/server.csv) · [Engine](../results/adaptive/deadline/engine.csv) · [Winners and sensitivity](../results/adaptive/deadline/effects.csv) · [Raw eight-lane trials](../results/adaptive/deadline/mixed-8.json) · [Raw sixteen-lane trials](../results/adaptive/deadline/mixed-16.json)

To repeat with the current driver, run the command above at eight and 16 lanes with distinct output files. Keep `--slots 4`, `--tokens 6`, `--batch 32`, `--sync`, `--cache-layout planes`, `--cache-control private`, `--read-span 4`, `--window-us 100` and `--repeats 4`. The tiny checkpoint used a 12 GiB storage reserve and 25% free-memory threshold. Use suitable reserves for the actual model and host.

### Group work that is already waiting

The third comparison showed a problem in the second half. Once stalls disappeared, requests stopped waiting for partners, but even adjacent work that had already arrived went back to separate transfers. With `--ready-groups`, the decision to wait and the decision to combine available work are separate.

* Two unfinished lanes on the same layer allow a transfer up to the effective ceiling immediately. Take only a contiguous run containing the chosen expert. Every key must be absent and already selected. An isolated lane still uses the stall-based width. A wider transfer can contain keys from just one lane. It does not prove cross-request reuse.
* The usual stall vote still controls deliberate waits. A warm width of one allows none. A hit or an immediately useful neighbor suppresses the wait at any width. With the default deadline rule, both narrow and wide turns now favor nearby layers within the same eligible set. Where space allows grouping, serve parked users of a cache slot before replacing it, even on a single-key miss. The [turn proof](service-model.md) still applies. A positive explicit sweep threshold retains its separate bound.
* On the [recorded language example](route-lab.md), the worst time penalty over five prices and two objectives fell from 62.7% to 13.7%. These are simulated times. Across [648 compiled replays](controller-replay.md#what-changes-when-waiting-and-grouping-are-separate), the same rotating delay helped immediate grouping beat fixed on 16-lane OLMoE and left it behind on 12-lane Granite. On a live machine, fewer batches can still cost more time.

The [fourth comparison](../results/adaptive/ready/REPORT.md) ran 16 fixed controls, ordinary feedback and immediate grouping in the same executable. The settings match the preceding experiment. Each HTTP process handled four waves, two on a private copy with the Darwin cache hint and two with ordinary caching. Each direct engine took one ordinary-cache inbox. The 288 trials returned **13,824 matching replies** on the locally trained 1.5 MB Shakespeare checkpoint. Each fixed column uses its own best result. Positive rate changes favor immediate groups. Latencies and memory below belong to the new policy.

| Lanes | Scope | Tasks/h | Best fixed tasks/h | Rate change | p95 ms | Slowest ms | Peak RSS MiB | Device reads/token |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 8 | HTTP | 32,093 | 35,321 | −9.1% | 1,284.7 | 1,384.0 | 25.5 | 211.75 |
| 8 | Engine | 68,189 | 84,220 | −19.0% | 869.7 | 958.1 | 25.5 | 51.53 |
| 16 | HTTP | 33,464 | 37,085 | −9.8% | 2,260.6 | 2,496.2 | 36.7 | 236.88 |
| 16 | Engine | 106,760 | 95,864 | +11.4% | 1,109.9 | 1,493.8 | 34.8 | 48.26 |

At 16 lanes, the second half used 568 HTTP batches against 1,648 with ordinary feedback. Across both halves the new policy raised HTTP throughput 21.7% and reduced p95 by 50.5% against ordinary feedback. Both directions survived removing any one matched block. The slowest request improved by 51.0% in the pooled run but could get worse after an omission. At eight lanes even the second-half batch reduction from 1,227 to 563 came with a small increase in elapsed time from 7.73 to 7.79 seconds. The experiment changes grouping, ordering and eviction handling together.

Against the strongest fixed controls, 16-lane HTTP p95 and maximum latency were 14.4% and 14.7% worse. The engine rate gain survived each block omission, but p95 and maximum latency were 10.5% and 37.7% worse in the pooled result. At eight lanes neither scope beat fixed on any of the four measures. Every one of the 144 HTTP trials had at least twice as many process read bytes in the first half as in the second. All eight candidate servers switched in both directions and made zero intentional waits across their 16 second-half waves.

Device reads include all traffic on this busy Mac, divided by accepted tokens. There was no enforced RAM limit. The experiment supplies no estimate of physical reads attributable to Convoy and no basis for changing the default.

[Inspect individual requests](../results/adaptive/ready/index.html) · [HTTP](../results/adaptive/ready/server.csv) · [Engine](../results/adaptive/ready/engine.csv) · [Fixed winners and omissions](../results/adaptive/ready/effects.csv) · [HTTP waves](../results/adaptive/ready/waves.csv) · [Raw eight-lane trials](../results/adaptive/ready/mixed-8.json) · [Raw sixteen-lane trials](../results/adaptive/ready/mixed-16.json)

To see which requests set the limit for every fixed policy, run [`./convoy report --explain`](task-delays.md). It pairs individual completions by task, condition and block, and finds a smallest set of task IDs that establishes the worst delays. The [16-lane HTTP results](../results/adaptive/ready/cases/CASES.md) need only three IDs in the pooled comparison and seven when including all single-block omissions.

To repeat, add `--ready-groups` to the preceding eight- and 16-lane runs. The receipt labels the candidate `adaptive` and the separate feedback control `stall-only`. Neither can enter the fixed winners. Select **Feedback only** in the interactive report to compare matched requests across those two policies.

## Compare the same requests under changing conditions

```sh
./convoy doctor --model "$MODEL" --lanes 8 --compare --repeats 4 --plan
./convoy doctor --model "$MODEL" --lanes 8 --compare --repeats 4 --out trial.json
python3 -B -E -S bench/readstudy.py trial.json
```

The [comparison](../bench/readstudy.py) requires the stock reference. Keep the model, context size, layout, slots, threads, batch size and compute mode identical. Each randomized block tests every integer width from one through the effective ceiling with zero and the configured grace, deduplicating equal settings. By default both cyclic and fixed deadline order run at each setting. The usual ceiling of four and nonzero grace therefore give 16 fixed controls. With an explicit positive sweep threshold there is only one order, giving eight. Older receipts retain their original grid. With `--ready-groups`, the driver adds a separate control using ordinary `--adaptive-reads`. Each adaptive arm starts anew for each block. The comparison names the best **tested** fixed control separately for each objective. It does not search all possible settings or retune on the evaluation replies.

The built-in workload uses four waves per trial. Draw two groups of requests in a fixed shuffled order, then replay that ordered pair. The [local workload](#find-the-requests-that-got-slower) uses four complete passes instead. All policies see the same work within a block. Each HTTP trial keeps one server, private contexts, expert slots and persistent connections across the transition. Timing starts at simultaneous client release and includes consumption of the terminal response. Wave duration is the last completion. Timed output must match the separately audited text, token counts, input length and end reason. Check total ranks too. The direct engine takes one finite inbox in ordinary cache conditions and uses its own elapsed clock. Its per-request times start at admission. Its results are separate from the live cache experiment.

The first half of the HTTP waves requests reduced caching on a private copy-on-write file. The second half returns to ordinary caching. On Darwin the benchmark changes [F_NOCACHE on a shared open file description](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/kern/kern_descrip.c). On Linux it issues [POSIX_FADV_DONTNEED](https://man7.org/linux/man-pages/man2/posix_fadvise.2.html) to a [private reflink](https://man7.org/linux/man-pages/man2/ioctl_ficlone.2.html) before each early wave. Both are hints. A warm file may stay warm. The report requires measured process read bytes at least twice as high in the first half, with nonzero reads, to count an observed contrast. It never drops global caches, edits weights, generates memory pressure or silently makes a full copy.

Use `--scratch` on the model volume. `--cache-control private` requires a reflink. With `auto`, unsupported filesystems fall back to natural cache conditions. Use `natural` to skip the clone entirely. The hardware comparison still runs in this mode, but the controlled-cache evidence check cannot pass.

With `--out`, a private adjacent file ending in `.parts` records each completed trial. A retry repeats preflight and the small reference checks, then verifies the checkpoint against the binary, model digest, inputs, settings, memory limit and harness. Corruption or drift stops the run. Only a complete receipt is published, without overwriting an existing destination. A successful readback removes the exact duplicate checkpoint.

### Enforced RAM limit

The planner's payload estimate and a cache hint do not enforce a resident-memory limit. On Linux use an existing dedicated [cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html) with finite `memory.max`, zero `memory.swap.max`, available `memory.peak` and a trusted pretrained checkpoint larger than the cap. The workload must have enough room for the non-expert payload, slots, all private KV, scratch and the audit. The driver checks actual membership and the cap before and during the run. Changed constraints, swap use and observed out-of-memory events invalidate the run. It writes no cgroup control files.

For example, on a Linux host where the user manager already delegates the required controllers, a [temporary systemd scope](https://man7.org/linux/man-pages/man1/systemd-run.1.html) can set the [memory and swap limits](https://www.freedesktop.org/software/systemd/man/latest/systemd.resource-control.html) for just this command. Choose a cap appropriate to that checkpoint. The sample uses 4 GiB.

```sh
systemd-run --user --scope -p MemoryMax=4G -p MemorySwapMax=0 \
  ./convoy doctor --model "$MODEL" --lanes 8 --slots 8 --compare --repeats 4 \
  --require-hard-cap --cache-control private --scratch "$(dirname "$MODEL")" --out capped.json
```

The cgroup high-water mark includes the driver and charged file cache. Process peak RSS is separate. Show whole-device reads per accepted token only where the device counter exists. It includes unrelated traffic. A process's read bytes, exact-volume cgroup I/O and application fetches measure different things. Preserve missing counters. Page ownership matters because Linux can charge previously resident pages to another cgroup.

### What would justify a change?

Compare pooled completed tasks per hour, nearest-rank p95, p99 and the slowest request to the best fixed value for **each** metric. Repeat after dropping each block in turn and selecting the best fixed control again. Report the worst matched request ratio against the throughput winner too. A ratio above one means that individual request took longer with feedback.

The numerical check requires at least four paired blocks, a strictly higher HTTP rate and no regression at p95, p99 or the maximum in the full result and every omission. Require the real cap check, measured pressure and an I/O contrast across the HTTP trials. In every adaptive trial require both directions of switching, grouped reads in an early slow window and a final fast wave with no intentional wait and a final width of one. Even a numerical pass still requires verification of pretrained weight provenance and independent replication. The command never changes serving defaults.

## Cancellation while the controller is active

The [disconnect test](compatibility.md) uses real HTTP/1.1 streams on inherited sockets. The normal and reduced-cache variants exercise the same model and requests. Run the offline checks or, with the two pinned checkpoints, corpus and stock baseline, write a fresh local result. The last command is Darwin-only. It requires measured wide groups and can fail if the cache hint has too little effect.

```sh
python3 -B -E -S tests/adaptive_churn.py --check results/graphs/adaptive-churn.json
python3 -B -E -S tests/adaptive_churn.py --check results/graphs/uncached-churn.json
python3 -B -E -S tests/adaptive_churn.py --check results/graphs/ready-adaptive-churn.json
python3 -B -E -S tests/adaptive_churn.py --check results/graphs/ready-uncached-churn.json
python3 -B -E -S tests/adaptive_churn.py --language "$MODEL" --corpus "$CORPUS" --ready-groups --out build/churn-new.json
python3 -B -E -S tests/adaptive_churn.py --language "$MODEL" --corpus "$CORPUS" --ready-groups --uncached --out build/churn-cold.json
```

## Regression checks

```sh
python3 -B -E -S tests/adaptive.py
python3 -B -E -S tests/diagnostics.py
python3 -B -E -S tests/diagnostics.py --live
```

The first test drives the compiled Blood executable against a deterministic test host. The same selected ranks experience inexpensive, slow, inexpensive, slow and inexpensive transfers. It also exercises gaps, interrupted reads, delayed arrivals and 1–16 agents. The second checks the accounting and rejection paths without a model. The live variant also needs Cues and the independent baseline. The [recorded-route regression](controller-replay.md) separately checks fixed scheduling against an independent CPU simulation.
