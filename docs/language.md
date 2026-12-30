# From short answers to open-ended continuations

The [Swatch study](swatch.md) has six known output characters per history. Here a sparse language model learns next-token prediction on running prose and dialogue. Its greedy output is not a prescribed answer. The questions are how well it predicts unobserved text, whether independent and shared generation agree over longer continuations and what happens to expert sharing.

## Freeze the data before training

Use the [Tiny Shakespeare file in char-rnn](https://github.com/karpathy/char-rnn/blob/6f9487a6fe5b420b7ca9afb0d7c078e37c1d1b4e/data/tinyshakespeare/input.txt), 1,115,394 ASCII bytes from revision `6f9487a6fe5b420b7ca9afb0d7c078e37c1d1b4e`. The complete SHA-256 is `86c4e6aa9db7c042ec79f339dcb96d42b0075e16b8fc2e86bf0ca57e2dc565ed`. Use the first 90% of the bytes, rounding down, for training. This follows the contiguous partition in [nanoGPT's character example](https://github.com/karpathy/nanoGPT/blob/master/data/shakespeare_char/prepare.py). The input has one byte per character. The Convoy vocabulary also merges two adjacent lowercase z characters. Apply that rule within each split independently. Never use the following split to predict the final training byte.

Divide the unused suffix into 224 contiguous bins. In each, take a 128-byte window with no z-pair and a unique 96-byte prompt absent from training. Start on the first eligible nonempty line boundary. Distribute the 224 windows cyclically among seven groups. The first group of 32 examples is reserved for calibrating runtimes. Use two groups for 64 timed prompts and four for 128 predictive-quality windows. All windows are disjoint. Identical shorter substrings can occur across partitions. Use no dialogue markers, system instructions or known suffixes at generation time. Keep source text out of the repository.

## Model and training

Use the [small Qwen3MoE implementation](../tools/train_cues.py) with newly initialized weights and seed 246011. Each of three layers has two attention heads and a top-two router choosing among eight experts. Width and expert hidden size are both 64. This is a 379,520 parameter research model. Train 4,096 optimizer updates with eight 128-token windows per step and uniform starting positions sampled with replacement. Minimize next-token cross entropy at all 4,194,304 positions, including repeated exposures. Use one CPU thread, AdamW, gradient clipping at norm one, 128 steps of linear warmup to 0.003 and cosine decay to 0.0003. There is no early stopping or checkpoint selection. Evaluate only the final parameters.

Use fixed windows for predictive evaluation. For each of the 128 quality prompts score its 32 following bytes under teacher forcing. Report mean negative log probability in bits per byte and top-one accuracy. Compare with train-only unigram and previous-three-token counts using additive smoothing of 0.1 across the same 260-ID vocabulary. Report how greedy agreement with the actual suffix changes with distance on the separate set of 64 timed prompts. A lower loss than the unigram is a basic learning check. Publish the result even if the three-symbol baseline wins. These measures establish no conversational ability.

## System and routing checks

Use the same 1.5 MB GGUF in all implementations. Generate 32 new tokens after each 96-byte prompt. Require the complete generated ID list, layer sequence, top-k rank and prefill token count from an independent one-lane llama.cpp execution. A successful generation for runtime comparisons means matching that greedy output. Report prediction against the actual held-out suffix separately. A correct execution can have low language accuracy.

Compare serial offloading with one lane, interleaving, single-key sharing and four-key grouping at 16 lanes. Include with and without the F32 NEON tile on a supported machine. Keep the 64-position prefill chunk, four resident slots, 256-token private contexts, synchronous execution and no intentional wait. Preserve each rank and destination. Check for shared fresh loads after independently generated prefixes differ. Publish all outcomes including zero sharing or a failed numerical check.

In timed measurements use all 16 concurrency levels and every evaluation input exactly once per cell. Each of four blocks contains 16 different continuations and the agent count limits simultaneous requests. Interleave, single-key and grouped execution use the original GGML projection path. This isolates scheduling and keeps the optional kernel separate. Reset the process each trial. Match the [Swatch design](swatch-comparison.md) for the upstream calibration grid, rates, p95, memory and physical drive observations. Use the first eight reserved calibration prompts and no evaluation samples for selection. Use raw `/api/generate` for both Convoy and Ollama, native `/completion` for llama.cpp and identical raw inputs for direct engines. If an implementation differs from greedy, count only exact matches as successful tasks per hour. Keep observations for all completed tasks. No model, corpus or private input file belongs in the published results.

## Observed quality and routing

The [quality and router report](../results/language/QUALITY.md) shows 53.37% next-character accuracy and 2.3155 bits per byte. The previous-three-token model scored 47.61% and 2.7691 bits. When generating from its own predictions, the MoE reproduced zero full held-out suffixes. It yielded 58 distinct continuations. Every one of the eight audited execution paths matched all 2,048 independent token choices and 36,608 ordered ranks.

At 16 lanes, [grouped reads](../results/language/grouped.json) served 2,480 fresh loads to multiple decoders. Of these, 2,464 served a pair with differing generated prefixes, 2,162 served a diverged pair at different steps and 1,315 served a diverged pair that chose that expert at different ranks. These categories overlap.

![Eleven generated prefixes using the same loaded expert at different steps](../results/language/continuations.svg)

The [illustration](../bench/language_figure.py) selects the grouped load with the most decoders that are all distinct at the shortest common length. Ties favor more different steps, then the earlier load. At load 3,813 the 11 continuations already differed within their first two output tokens. All 11 selected expert 2 at layer 2 as their first choice. The output shows the model's repetitions as well as the differing prefixes. The [independent check](../tests/language_figure.py) validates every box against its token ID.

The [stream cancellation experiment](compatibility.md#active-requests-and-disconnections) tests lane reuse during open-ended generation.

The [verification replay](../results/language/VERIFICATION.md) measured 3,599 rollbacks with no prefix or retained-route discrepancy. The [per-request work limit and ideal schedules](../results/language/BUDGET.md) show how much of the resulting expert traffic could be avoided under the stated assumptions. [Build and study fingerprints](../results/language/study.json) describe the original audit.

## Reproduce

Use the [CPU build and Python dependencies](benchmark.md) for training Cues. The Cues weights are unnecessary. Build the independent commands and the isolated Ollama comparison binary first. Run these commands from the checkout root.

```sh
make baseline
make branches
make ollama
make compare-language LANGUAGE_FLAGS="--preflight"
make compare-language
```

The [driver](../bench/text_study.py) first checks the data, inference executables and counter libraries. It reads the 1.1 MB public text once over HTTPS. For a fully local input use `LANGUAGE_FLAGS="--corpus /path/to/input.txt"`. The exact length and SHA-256 must match. No data or model download occurs during any trial. The default reserve is 40 GiB free disk space and, on macOS, 16% free memory reported by `memory_pressure -Q`. Training checks the reserve every 64 updates. The model itself occupies less than 1.6 MB. These limits leave space for other work on a busy host.

Add `--neon` on compatible ARM CPUs to include the four additional audited policies. The timing sweep continues to use GGML. Use `--until audit` to stop after the [independent audit](../bench/language_audit.py) or `--until branches` to include the [target verification study](verification.md). For example, on the recorded ARM machine the full command is `make compare-language LANGUAGE_FLAGS="--neon"`. Choose these options before starting. For another run use a fresh `LANGUAGE_OUTPUT=build/runs/other`.

The default driver trains on one CPU thread, writes the checkpoint to a private temporary directory and removes it when the driver exits normally. For repeated development work, `python3 -B tools/train_shakespeare.py build/text-training` creates a new private directory. Pass `--model build/text-training/shakespeare.gguf` to the driver to use that checkpoint with its adjacent training receipt. The driver never deletes a supplied file. The Ollama adapter gets an isolated registry and a disposable copy, leaving the supplied model untouched.

Results go to `build/runs/language` by default. Rerunning the command verifies the original program digests, corpus, model, settings and the complete recorded prefix of timing trials. A fresh training run must regenerate the same model and training receipt to continue. CPU and library differences can change the bytes. A truncated last trial or a changed input stops the run. Keep the old record and choose another output directory. The driver takes an exclusive lock during training and collection. It does not resume a partially trained optimizer.

### Interrupted calibration

The [four original calibration rows](../results/language/interrupted/tuning.jsonl) use the [original manifest](../results/language/interrupted/manifest.json). The first four calibration trials completed before the timestamp guard stopped at the next trial. The pinned [Ollama manifest code](https://github.com/ollama/ollama/blob/v0.40.22/manifest/layer.go#L158-L164) refreshes the modification time of a registered blob. The isolated registry holds a hard link to a private copy. A separate replay of initial registration, another backend and registry reuse confirmed the timestamp change on import. The bytes, inode and size stayed identical. The original checkpoint retained a single link and its original metadata.

The corrected [measurement driver](../bench/language_runs.py) recomputes the checkpoint SHA-256 before and after **every** timed trial, outside the timer. It accepts a timestamp change only after an Ollama call on a linked private file. It rejects replaced files, symlinks and any change to size or content. Revalidation tests include a same-size byte change with the old timestamp restored. The first four trials are excluded from selection. The new calibration starts at the first trial with a separate output directory and a new source manifest. The independent routes and branch measurements use the original frozen audit.

## How to read a trial

The [timing harness](../bench/language_runs.py) randomizes the order of the 16 agent counts and of configurations inside each count. Each run starts a fresh process. A block contains 16 requests. The client launches up to the chosen number and replaces completed requests until the block ends. At any given count, all policies see the same four blocks in the same seeded request orders. The HTTP client times streaming through the terminal response. The engine uses the native entry point with a line protocol. See [timing boundaries](benchmark.md) for prefill, loader and server initialization.

Each upstream configuration gets four calibration trials. The llama.cpp grid uses one or two threads with unified KV and four with split or unified KV. Ollama gets one, two or four threads. Upstream HTTP can reuse cached prompt tokens. The highest product of exact-answer rates wins for each upstream program. Deterministic grid order breaks ties. The full grid contains 44 trials. The evaluation contains 576 trials across nine program and transport combinations. It reuses none of the calibration inputs.

A row records the input index, returned text digest, accepted count, total and cached prompt counts, first output and completion times. On HTTP, the first output is the first nonempty text, and on the engine it is the reported end of prompt processing. Pooled p95 is observation 61 of 64 in sorted order. Completed and exact tasks per hour both use all elapsed time. Drive operations, drive bytes and process bytes divide by all 2,048 accepted tokens per cell. Drive counters include unrelated activity. Negative or unavailable counters never become zero. Reported server and runner memory for Ollama is the largest sampled sum. Other peaks are process high-water values.

The [I/O analysis](../bench/language_io.py) reconciles joint dispatches with the control's cache hits. A shared operation that replaces a hit removes computation overhead without necessarily saving a load. The analysis also counts how many unrelated reads would have to be removed from the side with the higher whole-drive read rate to erase the difference. It leaves the actual hardware counters unchanged. Because the denominator is identical on both sides here, that threshold is the absolute difference in observed operations. With unequal denominators, the [tests](../tests/language_io.py) check the first integer crossover by direct enumeration.

The [independent checker](../tests/language_results.py) recomputes selection, workload coverage, all 144 measurement rows and the 192 paired comparisons directly from raw trial records. The [consumer analysis](../bench/language_consumers.py) applies the [lower bounds](consumer-bounds.md) to the 31 prefixes actually consumed after each prompt. It requires an unambiguous byte spelling and charges every rank of any uncertain reply against the bound. The [audit checks](../tests/language.py) compare these conservative bounds with actual consumer membership and repeat the calculation with one third of the answer hashes withheld.

The [report generator](../bench/language_report.py) has a read-only mode. With `run=build/runs/language`, use the following after a full ARM run.

```sh
python3 -B -E -S tests/language.py --folder "$run" --neon
python3 -B -E -S bench/language_report.py "$run" quality --check
python3 -B -E -S bench/language_report.py "$run" branches --check
python3 -B -E -S bench/language_report.py "$run/performance" timing --check
python3 -B -E -S tests/language_results.py "$run/performance"
python3 -B -E -S bench/language_io.py "$run/performance" --check
python3 -B -E -S tests/language_io.py "$run/performance"
```

For a complete local measurement directory, the viewer can add the two natural-language policies. The published default viewer uses only completed studies. These commands regenerate and check both profiles with the locally measured data.

```sh
python3 -B -E -S bench/explore.py --language-folder "$run/performance" --out "$run/comparison.html"
python3 -B -E -S tests/explore.py "$run/comparison.html" "$run/performance"
node tests/explore.mjs "$run/comparison.html" "$run/performance"
```

Supply the pinned corpus to `tests/language.py --corpus` to check the public data offsets, reference predictions against the actual suffixes and both count baselines. The ordinary offline check uses the committed split digests and aggregate scores. It cannot independently rescore the trained network without regenerating its parameters.
