# Capacity check

The question here is whether selected, full-size experts can be served from a regular file when the expert bank alone exceeds host RAM. The model is a generated stress fixture. It is unsuitable for estimating pretrained quality or expected production routing.

## Inspect the recorded run

```sh
python3 tests/capacity.py
python3 tests/storage.py
```

Both checks use the standard library and require no weights. The [receipt](../results/capacity/model.json) records the pinned dense source digest, output digest, bytes, allocation and geometry. The [upcycling script](../tools/upcycle.py) retains the Qwen3 0.6B vocabulary, attention, normalization and output tensors. Each layer gets 224 independently materialized quantized SwiGLU experts. Paired block permutations and seeded per-block scale perturbations make the matrices distinct. The router selects two experts using rows derived from the learned gate matrix. It has no sparse fine-tuning.

| Quantity | Recorded value |
| --- | ---: |
| Host DRAM | 34,359,738,368 B |
| Expert matrices | 35,837,706,240 B |
| Whole GGUF | 36,226,049,696 B |
| Allocated blocks | 36,241,784,832 B |
| Convoy expert buffers, 8 slots | 48,955,392 B |
| Convoy peak process RSS | 275,808,256 B |
| Accepted output tokens | 6 |
| Selected ranks, prefill and decode | 714 |
| Expert fetches | 451 |
| Decode reads with multiple decoding consumers | 31 |
| Total engine time | 67.28 s |

The [two input prompts](../results/capacity/requests.jsonl) share neither their text nor their generated suffixes. Sort [replies](../results/capacity/first.jsonl) by request ID. Compare every layer, rank and generated ID to [a separate one-sequence llama.cpp router tap](../results/capacity/independent.json). The first 27 layers route every prompt token. On the last prefill layer llama.cpp needs only the final token's hidden state. With four and five prompt tokens and two later decoding steps per request this yields 330 and 384 rank positions.

The [run counters](../results/capacity/first-metrics.json) show 2,585,493,504 logical expert bytes, 3,508,346,880 process disk bytes and 31,710,932,992 device-wide read bytes. The device completed 1,240,095 read operations during the interval, or 206,682.5 per accepted token, including other activity. This traffic cannot be attributed to Convoy alone. The device counter includes system and unrelated reads, while the process measure has its own OS accounting rules. Never subtract the two or infer physical savings from the fetch count. This early run classified decode misses by the initiating lane. The current code counts a miss if any consumer is decoding. The shared-decode count requires two decoding consumers.

A separate [16-prompt reference](../results/capacity/reference.json) collected 48 greedy token IDs using the ordinary memory-mapped graph, one lane and no repacking. It required about 22 minutes on the busy host. The first two responses agree with the router tap. It is a correctness reference, with no matched 16-agent performance claim. The capacity series stops here. See the small-model sweep for comparisons across concurrency levels.

## Check the comparison harness on Cues

Run this after building the [independent baselines](benchmark.md). The integration check never generates a capacity model. It uses the first 16 authored Cues prompts and checks the first three expected bytes of each answer. These runs exercise the harness and have no capacity interpretation.

```sh
python3 tests/capacity_runner.py --live
```

Both Cues integration checks accept `--reserve-gib` and `--min-free-percent` for their temporary runs. They default to a 40 GiB storage reserve and, on macOS, a 16% memory reserve. The checks stop between trials if either reserve is unavailable.

The check runs all seven engine and server paths at one, four and 16 simultaneous requests, checks 147 suffixes, forces a restart and verifies rejection of altered history. The direct llama.cpp runner previously inherited the 12-token cap of the main benchmark. The capacity harness now sets three tokens everywhere. The recorded two-request capacity audit used a separate three-token reference path and is unaffected.

The [recorded calibration](../results/capacity/calibrated/REPORT.md) used one development repeat, one evaluation repeat and the pinned 1.5 MB Cues file. All 225 calibration replies and 952 evaluation replies matched, including one- and two-token continuations before EOS. The seven selected settings stayed fixed across 1–16 agents. Each cell has a single timing on a busy host. At 16 agents, grouped HTTP served 87,285 exact tasks/hour, ahead of interleaving at 45,605 and behind Ollama at 122,095. The direct engine lost to both controls at that concurrency. Use these records to check the procedure. A single timing cannot establish a stable ranking.

[Streaming measurements](../results/capacity/calibrated/server.csv) · [Engine measurements](../results/capacity/calibrated/engine.csv) · [Development trials](../results/capacity/calibrated/sweep.calibration.trials.jsonl) · [Evaluation trials](../results/capacity/calibrated/sweep.jsonl)

```sh
python3 -B -E -S tests/capacity_calibration.py --stored results/capacity/calibrated
```

The offline check reconstructs all seven choices and compares the responses with the authored answers. For an identical local build, adding `--live` and the original `--reserve-gib 10 --min-free-percent 25` also checks restart and three deliberate data changes using disposable copies. The measurement files stay untouched.

For an inspectable run, use the following after building Cues and the upstream binaries. On other systems omit the Darwin memory guard.

```sh
python3 bench/capacity.py examples/cues.gguf --cue-check --agents 1 4 16 \
  --out build/runs/check-capacity --reserve-gib 40 --min-free-percent 16
python3 bench/capacity_report.py build/runs/check-capacity --out build/runs/check-capacity/table
```

The [report generator](../bench/capacity_report.py) includes all planned cells, even when a run stops partway through. Only an exact suffix counts as a successful task. The latency and I/O denominators retain all work. Report generation validates each recorded command, checkpoint, reference, task order and number of matches before pooling repeats. Keep earlier reports and choose a new report directory when resuming a partial run. The trial input directory stays the same.

Use `python3 tests/writer.py` to exercise the same writer without creating a capacity checkpoint. It copies all 39 Cues tensors through the guarded stream and runs a live greedy check. Separate cases verify a single Q4_K gate and Q6_K down projection. No case writes more than 3 MiB. The [unit tests](../tests/storage.py) cover a replaced staging file, a newly created hard link, a competing destination or receipt, and a write larger than the available budget.

## Plan a comparison before loading weights

For an existing trusted GGUF, the [capacity driver](../bench/capacity.py) accepts `--plan-only`. The planner reads the GGUF metadata, inspects the requested lane ceiling and prints the number of reference, calibration and evaluation requests. It does not hash the full checkpoint, allocate contexts, start an Ollama registry or create the output directory. The reported KV estimate excludes graph scratch, dense pages and unrelated processes.

```sh
python3 -B -E -S bench/capacity.py "$MODEL" --plan-only --calibrate \
  --agents 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16
```

For all seven program and transport combinations this plan uses 16 evaluation reference prompts and eight disjoint calibration prompts. A second, independent one-lane llama.cpp process checks all 24 answers and prompt counts. Calibration adds 100 runs and 450 replies at the default two repeats. One evaluation repeat adds 112 runs and 952 replies. Real, oversized checkpoints can make even a single configuration expensive. The planner also gives a deliberately loose bound on logical expert payload for the two offload policies together. It charges a full 256 positions at every layer, every selected rank at every position and the largest expert payload on every rank, even on a hit. This bound relies on the absence of prefetches and undemanded gaps in a grouped read. It excludes the upstream and memory-mapped reference programs and gives no estimate of physical reads or runtime.

### Optional calibration on the supplied model

Use `--calibrate` for automatic selection or `--tuning PATH` for explicit choices. The [selection code](../bench/capacity_tuning.py) tests each requested backend and scope separately at one and eight agents, capping the latter at the maximum evaluation concurrency. Each block has one task per active client. All candidates in that block receive the same shuffled set of prompts. The default two repeats can be adjusted with `--calibration-repeats` from one to four.

| Candidate | Settings |
| --- | --- |
| Interleaved | Eight slots, synchronous or pipelined, zero grace |
| Convoy | Same two settings, 100 µs grace with pipelining, grouped synchronous with ordinary or planar slots |
| llama.cpp server and engine | Unified KV with one, two or four threads and split KV with four threads |
| Ollama | One, two or four runner threads |

Each choice maximizes the product of the exact task rates over all blocks. The comparison uses integer ratios. Ties favor more correct replies, then the first candidate in the grid. A mismatched answer consumes time and earns no success credit. The report includes both completed and exact tasks per hour. This small workload asks for up to three tokens. A reference ending early must still return a nonempty answer. The pinned upstream servers count the terminal EOS decision in their evaluation count. The reader excludes it from accepted-token totals.

On a suitable host, after checking the plan, run a fresh comparison and produce separate server and engine CSVs. The commands below set a 40 GiB reserve. On macOS add `--min-free-percent 16` to the comparison for a memory check between trials.

```sh
python3 -B -E -S bench/capacity.py "$MODEL" --calibrate --large-machine \
  --agents 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 \
  --reserve-gib 40 --out build/runs/evaluation
python3 -B -E -S bench/capacity_report.py build/runs/evaluation --out build/runs/capacity-report
```

Keep the model unchanged. The runner locks the output directory, records the calibration grid, candidate runs, stock verification and choices separately, and pins their digests in the evaluation manifest. Rerun the same measurement command after an interruption to validate and resume the completed prefix. A truncated row, mismatched model, different configuration, changed trainer output or altered calibration record stops the comparison. The report reader independently recomputes the selection before accepting the evaluation rows.

Use `python3 -B -E -S tests/capacity_calibration.py --live` for a bounded test on Cues, including two deliberately short answers in the calibration inputs. This test runs all 16 evaluation counts and uses one calibration repeat. The report directory, temporary imports and test copies are disposable. The test has no capacity interpretation.

## Optional reproduction on a dedicated host

Ordinary setup, the example, the server and the replay never invoke this conversion. Use a scratch volume and a trusted operator-supplied Qwen3 0.6B Q4_K_M GGUF with SHA-256 `7f4030143c1c477224c5434f8272c662a8b042079a0a584f0a27a1684fe2e1fa`. Use the pinned llama.cpp Python GGUF library and NumPy 2.5.5. The example below is a template. Specify an explicit storage budget only on a host chosen for the experiment.

```sh
python3 tools/upcycle.py "$INPUT" "$OUTPUT" --experts 224 --max-output-mib "$BUDGET_MIB"
./convoy engine --model "$OUTPUT" --lanes 2 --ctx 256 --batch 16 \
    --slots 8 --uncached --timeout-ms 1800000 --audit < results/capacity/requests.jsonl
python3 tests/parity.py --model "$OUTPUT" --quant --out build/runs/quant-audit.json
```

The 224-expert case requires an explicit budget of at least 34,688 MiB, plus 12 GiB free reserve. A second digest and byte count are recorded alongside the output. The converter checks free space before writing, at most every 8 MiB while writing, and before publication. Its single-file writer keeps the original exclusive descriptor open. Each write checks the path identity, link count and byte limit. The converter refuses pre-existing outputs, receipts and partials. A normal SIGTERM unwinds the staging context. An uncatchable termination or power loss can still leave a partial. Verify ownership and open readers before removing anything. Never truncate an active mapping.

For a larger comparison the [capacity harness](../bench/capacity.py) runs the selected baselines with the same file. It requires `--large-machine` above 1 GiB. Its default output belongs in `build/runs/capacity`. The memory-mapped reference and the full-load baselines can cause high memory pressure even if their own process RSS looks low. Use a dedicated host with enforced resource limits and record failed cells. A task is successful only when the returned suffix matches the independent reference.

Each comparison checks available disk space and optionally checks macOS free memory before a trial. Supply `--reserve-gib` and, on Darwin, `--min-free-percent`. These are admission checks and cannot cap peak usage during a trial. Keep the original file unchanged. The optional Ollama importer can update timestamps. This harness uses a separate private inode in a temporary directory, verifies removal in the integration test and does not add a persistent registry link to the supplied file. Files larger than 2 MiB require a copy-on-write clone on the same filesystem, using Darwin clonefile or Linux cp with reflink required. Set TMPDIR to private scratch space on that filesystem. If cloning is unavailable the runner refuses the large import. It never falls back to a full copy of a large model.

For an explicit capacity comparison supply the model, `--large-machine`, the desired concurrency list, repeat count, output directory and optional input tuning JSON. The tuning file maps scope and mode to keys such as `{"engine":{"convoy":"8-0-sync-planes"}}`. Capacity settings otherwise use the defaults in [the runner](../bench/capacity.py). This separate protocol uses one distinct task per concurrent agent. Record missing cells and any pauses. The [published 16-agent study](../results/guarded/REPORT.md) is the small Cues comparison.
