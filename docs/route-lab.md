# Compare scheduling choices before rereading a model

A measurement sweep can read the same expert weights thousands of times. Convoy can first test how sensitive the scheduling choice is to the cost of an expert read. It uses decoder choices already collected during one ordinary [model check](adaptive.md). None of the additional schedules opens a GGUF.

## Try it with no weights

In the checkout, with Python 3.11 or newer, run

```sh
./convoy replay
./convoy replay --example cues --lanes 5 --slots 3
./convoy replay --ready-groups
```

Both samples use [recorded greedy routes](../results/graphs/deadline-feedback.json). The first uses the small language checkpoint. The second leaves four vacant positions at the end of a partial wave. No build, external package or network access is required. The launcher honors an explicit `PYTHON`. Otherwise it checks `python3` and versioned interpreters on the path.

The default example has eight lanes and four expert slots. On its 672 decoder ranks, the fastest policy changes with the price of a transfer. When starting a read dominates, cyclic order with width four and zero grace finishes first. When the number of experts dominates, layer order with width one and zero grace finishes first.

A single fixed configuration has to live with both conditions. For this example, cyclic order with width four and no grace has the smallest worst time penalty, **12.4%** over the best fixed result for each objective and price. Feedback's worst penalty is **62.7%** when the delayed matrix rotates. The numbers are deterministic sensitivity tests. They cannot predict how fast a model will run on your SSD.

The third command repeats the language sample with [immediate grouping](adaptive.md#group-work-that-is-already-waiting). Its worst penalty falls to **13.7%**, when the price per expert dominates. It ties both warm-cache times and finishes 7.4% behind the fastest fixed choice when delays rotate. The JSON output includes both feedback policies alongside the same 16 fixed controls, for 90 combinations. The fixed candidate remains the same.

Use [`--selections FILE`](selections.md) for other models, including architectures the server cannot load. Use `--archive olmoe` or `--archive granite` with [pinned local routes](prompt-traces.md#reproduce). Add `--plan` to validate the input and count work before simulating the grid.

## Separate unavoidable loads from scheduling losses

```sh
./convoy replay --example capacity --include-prefill --bounds
./convoy map --out budget.html
```

The [load analysis](load-limits.md) compares the replay with a lower bound and a schedule that can be executed with the same number of slots. The [map](residency.md) finds the smallest cache that could avoid every reload for a pair. Neither needs the original weights.

## Isolate a slowdown

```sh
./convoy replay --ready-groups --explain
./convoy replay --example capacity --ready-groups --explain
./convoy replay --audit-log results/capacity/first.jsonl --experts 224 --explain
```

The [decision analysis](decision.md) finds one choice contributing to each loss and replays that change alone. It shows the time saved or lost through completion and checks all other tasks for new delays. The first command uses the language sample. The next two use recorded decoder rows from the generated capacity test. Use your own saved `engine --audit` output with the corresponding expert count. The local file can contain private text, IDs and routes. Keep it private.

## Include the prompt

```sh
./convoy replay --ready-groups --include-prefill --explain
./convoy replay --example capacity --ready-groups --include-prefill
./convoy replay --audit-log results/capacity/first.jsonl --experts 224 --include-prefill
```

A long prompt can select the same expert at many positions before any answer exists. `--include-prefill` replays each original callback with its token positions and ranks, including all prompt chunks. It keeps the cache, scheduler and stall history through the transition into decode. A request that stops immediately still contributes its prompt. The default remains decoder-only so that prompt overlap cannot be mistaken for reuse after divergence.

The choice of scope can change which fixed setting is worth timing. The table uses four slots, a width ceiling of four, a 100 μs grace ceiling and `--ready-groups`. The language and Cues samples have eight lanes. The capacity pair has two. The fixed candidate still minimizes the largest relative time penalty across total and slowest completion under all five prices. The last column shows the largest penalty of **adaptive** scheduling against the best fixed value for each measure.

| Sample | Scope | Selected ranks | Fixed candidate | Worst adaptive penalty |
| --- | --- | ---: | --- | ---: |
| Language | Decoder | 672 | Cyclic 4/0 | 13.7% |
| Language | Prompt and decoder | 3,200 | Layer 3/0 | 4.9% |
| Cues | Decoder | 198 | Layer 4/0 | 6.8% |
| Cues | Prompt and decoder | 2,726 | Cyclic 3/0 | 13.0% |
| Generated capacity pair | Decoder | 224 | Layer 2/0 | 1.6% |
| Generated capacity pair | Prompt and decoder | 714 | Layer 2/0 | 2.4% |

**Any pair** counts a fresh load used by at least two different requests. The next columns count at least two prompting requests, at least two decoding requests, or a prompt and a decoder together. Categories can overlap. Under the cost-per-expert clock on the language sample, the 88 shared loads include 74 with two prompting requests, 19 with two decoders and 16 mixed loads. No load counts as shared merely because one request selected that expert many times. Only the separate [live consumer audit](adaptive.md#what-ran-on-the-release-build) establishes different generated prefixes.

**Last prefill** measures the longest time from a simulated request's arrival until all its prompt ranks have completed. It excludes sampling, detokenization and network delivery, so it cannot measure time to first byte. This column has its own fixed winner and does not affect the two-objective candidate. `--explain` now checks that winner too. In the language sample, changing the third decision alone delays prompt completion for all eight tasks in the first wave. The choice looked helpful under a permanent switch. See [why the one-choice retest matters](decision.md).

The [test host](../bench/trace_host.cpp) checks the source addresses for every transfer. Prompt packets use 16-byte events so one selected key can have up to 1,024 destinations across 16 lanes and 64 tokens. Each destination retains its original lane, graph row, token position and rank. The test independently reconstructs the service order, the three sharing categories and the times of the first and last graph completions.

This exercise found a two-slot corner case in the Python model. Blood excludes a pinned slot when choosing a victim for a single read. A two-key range can finish in the opposite order from its insertion into the cache. If the same row still needs another key, the protected slot can be the oldest one. The simulator now retains that slot until join, including in synchronous replay. A [43-rank regression](../tests/prompt_replay.py) checks the next hit.

A second case appeared at three lanes on recorded OLMoE prompts. Two positions of one request selected the same expert. Blood skipped a possible 10 μs wait because a second use was already present. The simulator had grouped those positions and overlooked the second use when considering a wait. It now retains both destinations for that decision. A second position still cannot count as another request.

The 271 compiled runs agreed on 451,171 events and 263,793 destinations, including all 40,325 ranks in the 15 archived graph fixtures. These checks use a symbolic host and no weights.

```sh
python3 -B -E -S tests/prompt_replay.py
# With the standard build and a C++17 compiler
python3 -B -E -S tests/prompt_replay.py --compiled
```

## Check your own prompts

After the [normal build](../README.md#run-the-server), use your local GGUF and a small set of actual tasks.

```sh
./convoy replay --model "$MODEL" --prompts examples/workload.json --lanes 2 --plan
./convoy replay --model "$MODEL" --prompts examples/workload.json --lanes 2 --explain
```

This is shorthand for `./convoy doctor --replay`. The metadata plan includes the number of simulated comparisons. The normal probe still reads weights for the single-sequence reference, engine audit and HTTP streams. The replay runs in memory afterward. For an independent check of every router rank, build the stock callback with `make baseline`. The fallback checks generated token IDs and obtains actual routes from the Convoy engine.

Use `--json` or `--out` to inspect the numbers. The `replay` object contains aggregate times and counts, the best fixed choices for each column, and which conditions gave the largest penalty. It excludes prompts, answers, individual routes, token IDs and file paths. Keep the receipt private. Counts can still identify a distinctive workload. Neither replay nor the live comparison changes your server settings.

For a measured follow-up, use the same lane count, cache budget and input file with `--compare`. Keep the comparison's width ceiling and maximum grace at least as high as the candidate. Read [the measurement protocol](adaptive.md#compare-the-same-requests-under-changing-conditions) before running a large model. Use `--plan` first.

## How to read the result

Each fixed label shows the owner rule, the maximum number of adjacent experts per read and the allowed wait in microseconds. Cyclic walks the lanes in order. Layer prefers a nearby layer among owners that keep [every service deadline feasible](service-model.md). Both have the original turn bound. An explicit positive `--sweep-turns` requests the older relaxed bound for all policies in that comparison.

* **Total** adds whole wave times. Each wave starts at zero, so late arrivals contribute to the duration. **Slowest** measures the longest task from its own scheduled arrival.
* The two percentages compare feedback with the best fixed choice separately for each measure. **Positive means slower** here. The live benchmark reports throughput and latency improvement instead.
* To choose one fixed candidate, divide each simulated time by the best fixed time in its column. Take the largest of the ten ratios for each policy, then choose the fixed policy with the smallest such ratio. A ratio of 1.10 means at most 10% extra time across the tested cases. Ties keep the first policy in the grid. This calculation uses exact integer fractions. It is an offline selection rule. The serving controller has no access to these results.
* The standard grid includes both owner rules at each integer width up to the effective ceiling with zero and the configured grace, plus feedback. With a ceiling of four and nonzero grace there are 17 policies and 85 combinations. Duplicate settings are removed.

### What the clock models

The [simulator](../bench/policy_model.py) starts each wave with empty expert slots and a fresh controller. It retains the original request order, vacant lanes and all complete decoder steps after prefill. A prompt that stops immediately contributes no decoder row. An end-of-sequence decision may require one extra graph. No long answer is cut to match a short one. If the entire sample has no decoder work, Convoy explains this instead of reporting a winner.

One rank costs 5 synthetic microseconds. The first scenario uses inexpensive reads throughout. In four other scenarios, transfer costs alternate across five bands of completed rank work. Two expensive bands charge primarily for starting a transfer or for its payload. Two more place the startup-dominated cost on the last matrix or rotate it across matrices. The [exact clocks](controller-replay.md#changes-at-equal-progress) also define staggered graph arrivals. The picker sees only the current callback, earlier stall observations and queue state. It cannot observe a future selection, any price label or the boundaries.

The replay assumes synchronous computation. It excludes OS preemption, kernel and network overhead, the HTTP queue and cross-wave reuse. Only `--include-prefill` replays prompt selections. It uses the same per-rank charge and graph delays as decode. A different mix of matrix shapes can have a different cost in real computation. It neither measures physical reads nor enforces a memory limit. A result that is sensitive to these assumptions is a reason to benchmark, especially when the slowest task matters.

## Check the implementation

The independent [ordered replay](../results/trace/ordered/FEEDBACK.md) predicted the entire event stream before starting the actual Blood executable. A separate [uneven-wave test](../tests/ragged.py) compares all ordered events and clocks when clients have different answer lengths. It covers 1–16 lanes, vacant positions, irregular width ceilings, small caches and both strict and relaxed service limits. In 240 such waves including immediate grouping, the reference matched 158,586 rank destinations and 472,848 events. The first version of the reference predicted an extra idle wait when a lane stopped immediately. The engine checks its finite inbox first. The corrected reference accounts for that poll.

```sh
python3 -B -E -S tests/route_lab.py
python3 -B -E -S tests/feedback_decisions.py
# With the ordinary build and a C++17 compiler
python3 -B -E -S tests/ragged.py
# Also requires the Cues checkpoint
python3 -B -E -S tests/route_lab.py --live
```
