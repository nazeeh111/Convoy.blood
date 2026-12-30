# Should this model group reads?

A wide read can save three system calls per extra expert. It can also keep an older request behind a larger transfer. A warm page cache can change the answer inside a single process. Convoy offers a local check, a live controller and a paired comparison. **The server still defaults to fixed single reads and a 100 μs maximum grace period.**

## Start with a file you already have

After the [normal build](../README.md#run-the-server), use Python 3.11 or later. The launcher resolves the project tools relative to its own directory. The probe never downloads weights, starts a public listener or rewrites a model.

```sh
MODEL=/path/to/local.gguf
./convoy doctor --model "$MODEL" --plan
./convoy doctor --model "$MODEL"
./convoy doctor --model "$MODEL" --fit
```

The plan reads metadata only. It reports slots, rounded private KV, the number of planned requests and worst-case logical expert bytes over those requests. That byte count allows every layer to miss again on the next row. It is neither space allocated on disk nor a prediction of drive traffic. The [payload budget](preflight.md) leaves runtime scratch and OS caches outside the estimate. By default the diagnostic uses up to four lanes, a 256-token context, eight slots and half the estimated available memory for payload. A smaller fit may reduce an *implicit* lane count. An explicit `--lanes` or `--ctx` stays fixed. Inspect the proposed values before transferring them to serving.

Without `--plan`, the [diagnostic](../bench/doctor.py) runs these checks in order.

1. Get a single-sequence greedy answer for each rendered prompt. When `build/llama-batch` exists, the independent stock llama.cpp callback also records every selected rank. Otherwise the same build's unhooked graph supplies a token-only reference. Run `make baseline` to add the independent callback.
2. Audit concurrent Blood execution. Check input length, token IDs, end condition, prefill chunk boundaries, layer order, top-k cardinality and uniqueness. Only the empty final-layer callback of a non-final prompt chunk can be omitted. On a mismatch, the diagnostic locates the first differing position without printing the token values.
3. Reconcile fresh reads with the exact consuming requests and their original ranks. Two generated prefixes qualify as divergent only if a token differs at a position both have reached. Reaching a different length alone cannot qualify. A result of zero is valid. See [the verifier](../bench/read_audit.py).
4. Exercise streaming chat and raw generation through one server over preconnected HTTP sockets. Render the same ChatML input for the oracle. Check text, accepted counts, prompt counts and the terminal record. The ordinary HTTP API exposes no private token IDs. The exact ID and route comparison belongs to the separate engine audit.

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

The [first audit](../results/graphs/live-feedback.json) and [filtered build](../results/graphs/filtered-feedback.json) share the same model digests, native library, prompts, stock executable and ordered reference rows. Each covers every lane count from one to 16. Each of two checkpoints received the same 16 prompts per lane count, eight as chat and eight as generation. Independent stock llama.cpp supplied the reference once per model. Across 32 engine runs per revision, Convoy matched **94,816 ordered rank destinations and 2,576 accepted IDs**. All **512 HTTP replies** per revision matched their corresponding audited output and counts.

| Revision and checkpoint | Shared decoder loads | Already diverged | Different decode steps | Different ranks | Extra decoder consumers |
| --- | ---: | ---: | ---: | ---: | ---: |
| First · Cues | 460 | 451 | 236 | 204 | 626 |
| First · Shakespeare | 1,910 | 1,410 | 908 | 594 | 3,903 |
| Filtered · Cues | 450 | 424 | 199 | 192 | 628 |
| Filtered · Shakespeare | 1,910 | 1,351 | 887 | 581 | 3,966 |

The middle columns can overlap. They require a pair with different tokens at a common generated position. A one-lane check cannot claim any shared decoder load. Every run stayed within the configured service gap. The largest observed engine groups had 14 and 11 decoding consumers respectively. Across the 32 HTTP probes the first controller called the grace wait 16 times and grouped 543 reads. The filtered controller waited 4 times and grouped 172 reads. The timing grid below tests the trade-off with fresh controls.

These checks exercise correctness and the existence of cross-request sharing. They reuse small public prompts and two locally trained 1.5 MB checkpoints. They provide no evidence of a throughput win on a large pretrained model. The harness alternates layouts and owner rules and exercises both synchronous and pipelined computation. It keeps per-read destinations for offline inspection while the ordinary diagnostic emits aggregates only.

```sh
python3 -B -E -S tests/live_feedback.py --check results/graphs/live-feedback.json
python3 -B -E -S tests/live_feedback.py --check results/graphs/filtered-feedback.json
# With the pinned Cues and Shakespeare checkpoints and make baseline
python3 -B -E -S tests/live_feedback.py --language /path/to/shakespeare.gguf \
  --out build/new-feedback.json
```

See [Cues](../README.md#small-reproducible-example) and the [language workload](language.md) for training and provenance.

## Enable feedback explicitly

```sh
./convoy serve --model "$MODEL" --lanes 4 --ctx 256 --slots 8 --adaptive-reads
curl -s http://127.0.0.1:11435/metrics
```

The same option works in `engine` mode. It requires `--mode convoy`. The normal `--read-span` becomes a ceiling, four when omitted. A ceiling of one keeps single reads and disables intentional waiting. `--window-us 0` disables deliberate waiting even when grouping is active. Cache capacity, experts per layer and a 128 MiB limit per multi-expert extent can reduce the effective ceiling.

The [Blood controller](../src/adaptive.blood) starts at width one with no intentional wait. A transfer may overlap the previous worker's multiply. The worker records its finish time. After joining, Blood subtracts the intersection of that multiply with the read interval. A cache hit contributes zero exposed read time. The denominator covers an owner turn, including dispatch and the required joins. Idle time, admission and deliberate waiting are excluded. These elapsed times can include OS scheduling delays. They cannot identify physical media by themselves.

* Time the three matrix transfers separately. The filtered controller limits the vote to the smaller of exposed time and three times the median matrix time. One interruption on a single matrix has little effect on the vote. A real bottleneck concentrated on one matrix can be missed too. See the [controlled failure case](controller-replay.md#changes-at-equal-progress).
* Every four owner turns, consider the filtered share of service time. Use at least 32 μs per fetched key as the denominator, with a one-key minimum. Very long turns are repeatedly halved along with their exposed duration until the denominator is at most 4 ms. Unclipped totals remain available.
* Double the width, up to its ceiling, only if at least three turns and the window as a whole spent at least half their measured time waiting for reads. Halve it, rounding up, when three turns or the whole window spent at most one quarter. Between those bands keep the width and disable intentional waiting. One slow outlier among three fast turns cannot widen the window.
* Only the high-stall band offers grace. Bound it by the configured window, one eighth of the latest filtered time per key and one eighth of the clipped mean filtered time per turn. A hit or a filtered read below 16 μs per key cancels grace immediately. Require a running peer, a fresh row and no ready hit or useful group. Subtract the age of every parked row and time spent scanning. Round the remaining time down to whole microseconds. A wakeup never resets a row's original arrival time.
* If a wait takes more than twice the requested time plus 1 μs, suspend intentional waits for 128 owner turns. A late wake can include time descheduled by the OS. Grouping already present work remains possible.
* Each group contains already selected, absent, contiguous expert IDs in one layer. Never fill a hole by reading an unselected expert. A shared hit or adjacent demand needs no waiting. When the previous multiply owns a different slot, a group can be read while that multiply runs. Join first if any destination is pinned or a parked victim must be served.

The [owner rule](../src/schedule.blood) is unchanged. The [service model](service-model.md) checks cancellation, late arrivals and bounded grace, including a separate enumeration of all reachable three-lane states. With N lanes, cyclic service leaves at most N owner turns between opportunities for any continuously parked lane. With `--sweep-turns D`, the limit is N + D. Once urgent, at most N − 1 other owners can precede that lane because serving one renews its age. Group members never generate recursive owner turns. These bounds count scheduling decisions. A blocked system call or late OS wakeup can still increase wall time.

The controller reads no prompts, predicted experts, phase labels, OS memory levels or benchmark counters. Every conversation retains private KV and rank destinations. Storage feedback is aggregate state local to one loaded model.

### Reading the counters

| Field on `GET /metrics` | Interpretation |
| --- | --- |
| `adaptive_reads`, `adaptive_span`, `adaptive_peak_span` | Enabled state, current limit and highest limit reached. `widest_read` is the actual widest transfer. |
| `adaptive_slow_windows`, `adaptive_fast_windows`, `adaptive_increases`, `adaptive_decreases` | Windows classified and actual changes. Counts can differ at the ceiling and floor. |
| `adaptive_stall_ns`, `overlapped_read_ns`, `read_ns` | Exposed plus covered read time equals total read time in a successful adaptive run. |
| `adaptive_active_ns`, `adaptive_stall_permille` | Cumulative dispatch duration and last filtered, clipped fraction in thousandths. |
| `adaptive_filtered_ns` | Exposed time removed from voting. The full value remains in `adaptive_stall_ns`. |
| `adaptive_late_wakes`, `adaptive_wait_cooldown` | Late wake count and remaining turns with intentional waits suspended. |
| `adaptive_grace_ns`, `adaptive_wait_calls`, `adaptive_wait_ns` | Current upper bound, calls made and measured wall time inside those waits. |
| `adaptive_grouped_reads`, `adaptive_overlapped_groups`, `merged_fetches` | Wide transfers, those with measured overlap and the number of extra keys they carried. |
| `max_turn_gap`, `turn_gap_limit`, `max_first_dispatch_ns` | Observed service gap, permitted turn gap and observed maximum first-service delay. |

## Mixed workload on a small language model

Both revisions ran eight and 16 lanes with four matched blocks at each setting. The [first](../results/adaptive/first/REPORT.md) and [filtered](../results/adaptive/filtered/REPORT.md) reports contain 6,912 replies each. All 13,824 matched. Each comparison is against the best fixed result **within that build and lane count**, selected independently per measure. Machine load varied between runs. Comparing raw speeds across the two builds would confound the revision with the time of measurement.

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

The first 16-lane run resumed after trials 7, 51 and 54. Its first pause used a 15 GiB disk reserve. The 1.5 MB model runs then kept 12 GiB of free space and 25% free memory between trials. Repeated startup and reference checks stay outside the clocks. Each revision uses the same frozen comparison driver, which records the original stall counters and ignores additional diagnostic fields. The extra fields in the new server are available through `/metrics`.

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

## Compare the same requests under changing conditions

```sh
./convoy doctor --model "$MODEL" --lanes 8 --compare --repeats 4 --plan
./convoy doctor --model "$MODEL" --lanes 8 --compare --repeats 4 --out trial.json
python3 -B -E -S bench/readstudy.py trial.json
```

The [comparison](../bench/readstudy.py) requires the stock reference. Keep the model, context size, layout, slots, threads, batch size, ordering and compute mode identical. Each randomized block tests every integer width from one through the effective ceiling with zero and the configured grace, deduplicating equal settings. The default ceiling therefore gives eight fixed controls. The adaptive arm starts anew for each block. The comparison names the best **tested** fixed control separately for each objective. It does not search all possible settings or retune on the evaluation replies.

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

## Regression checks

```sh
python3 -B -E -S tests/adaptive.py
python3 -B -E -S tests/diagnostics.py
python3 -B -E -S tests/diagnostics.py --live
```

The first test drives the compiled Blood executable against a deterministic test host. The same selected ranks experience inexpensive, slow, inexpensive, slow and inexpensive transfers. It also exercises gaps, interrupted reads, delayed arrivals and 1–16 agents. The second checks the accounting and rejection paths without a model. The live variant also needs Cues and the independent baseline. The [recorded-route regression](controller-replay.md) separately checks fixed scheduling against an independent CPU simulation.
