# Reproduce the comparisons

To explain the loads on a [real engine dispatch order](frontier.md), run `./convoy doctor --model "$MODEL" --frontier`. For [48 recorded Cues orders](../results/trace/frontier/README.md), run `python3 -B -E -S tests/order_study.py`. Keep dispatch auditing off for timing.

Start from the [build instructions](../README.md#run-the-server). The recorded comparison uses Apple M4, 32 GiB DRAM, macOS, CPU-only inference and the locally trained Cues GGUF. The server measurements and the engine measurements answer different questions. A successful task here means returning one exact, short, memorized answer. The rates are useful for comparing scheduling costs on this fixture. They do not forecast coding-agent throughput on a larger model.

The same test now has a [separate chat measurement](chat-benchmark.md) and an [offline viewer](../results/explore.html) with Cues F32 generation, Q4_0 generation, F32 chat and the single-key and grouped Swatch policies. A completed local [text study](language.md) can add the two Shakespeare policies. The grouped view can use the single-key policy as its control. The [grouped NEON view](runtime-comparison.md) compares with the same grouped policy on GGML by default. The single-key and interleaved controls in that view also use NEON. Swatch and Shakespeare omission ranges are recomputed from individual observations in the four raw blocks. To check every plotted change and sensitivity range, run `make explore` with Node and Python. The viewer itself has no external dependencies.

The [open-ended language experiment](language.md) trains a sparse character model on a contiguous public corpus and separates held-out prediction accuracy from exact greedy reproduction. It includes [measured speculative branches](verification.md) and two prefill chunks per request.

For a task with values excluded from training, use [Swatch](swatch-comparison.md). It measures three-turn histories with both possible final questions. Each policy sees the same 128 inputs per concurrency. The [results](../results/swatch/performance/REPORT.md) separate the CPU engine from HTTP and include a [load accounting table](../results/swatch/performance/balance.csv). For this experiment the interleaved and single-key offload policies have identical worker, cache, prefill and grace settings. Only their participation in shared dispatches differs.

## Check the tuning choices

A high score on four calibration trials can depend on a single unusually fast or slow run. The [F32](../results/guarded/CALIBRATION.md) and [Q4_0](../results/q4/CALIBRATION.md) checks drop one matched tuning block at a time and repeat the choice. Three and five of the seven full choices, respectively, survive all four omissions. The original timed results keep the full choices. This diagnostic is separate from dropping a matched **measurement** repeat after tuning. Run `python3 bench/calibration.py results/guarded --check` to reproduce it. The independent evidence check ranks integer products of elapsed times, without using the geometric mean implementation.

## Run without model weights

```sh
make evidence
```

Alternatively run `python3 -B -E -S tests/offline.py`. The checker uses only Python 3.11+ and the tracked files. It rebuilds the reports in memory, verifies published controls and route data, checks the recorded SDK replies and exercises failure handling on temporary scratch files. It counts all timing observations once by their source trial file, excluding calibration, parity and capacity from the timed total. The checker does not rerun inference or the full trace acquisition. Rebuilding a report from raw data cannot certify the original hardware counters.

For individual components use these commands.

```sh
python3 tests/replay.py
python3 tests/storage.py
python3 tests/capacity.py
python3 tests/evidence.py
python3 bench/sensitivity.py results/paired --check
python3 bench/report.py results/paired/main.jsonl --tuning results/paired/tuning.jsonl --out results/paired --check
python3 bench/chart.py results/paired
python3 bench/report.py results/cues/main.jsonl --partial \
    --tuning results/cues/tuning.jsonl --out build/initial-report
```

The last command pools the original sweep. It includes the offload arms and llama.cpp. The `--partial` flag acknowledges the absence of Ollama in this first experiment. The full report requires 48 engine cells and 64 server cells with every repeat present. Reports refuse to overwrite different content. Use `--check` to verify a published report.

## Rebuild the comparison

```sh
make setup
make JOBS=2
make example
make test
make clients
make baseline JOBS=2
make audit
make ollama
make go-clients
make bench
```

For the example use Python 3.12, PyTorch, NumPy, PyYAML and tqdm. The recorded model used PyTorch 2.15.0, NumPy 2.5.5, a single training thread and seed 739. For client validation install `ollama==0.6.5` and `httpx==0.28.1` in the selected Python environment. The benchmark checks the 1,525,408-byte output against SHA-256 `4ca9db950fa8fbfeb421a987d7f1bb1fee15558f7e375c7c6f60116a24c86c22`. Training can differ across CPU libraries. A digest mismatch stops the comparison. No downloaded or reconstructed pretrained weights are required.

The optional baselines need additional storage for a static C++ build and Go module and build caches. The tested Go compiler is 1.26.11. Use a host with space for the toolchains. Neither `make` nor `make test` builds Ollama. Use a pre-existing, trusted stock CMake build of the pinned llama.cpp revision with `python3 bench/build_server.py --reuse --source "$SOURCE" --build "$BUILD"` to avoid compiling the same libraries twice. The expected generator is Unix Makefiles, Release, static libraries. `python3 bench/build_ollama.py --source "$OLLAMA_SOURCE"` accepts an existing release checkout. Without that option it verifies a pinned source archive and extracts into the private build area.

These commands perform the same calibration and measurement.

```sh
python3 bench/measure.py build/runs/tuning.jsonl --with-ollama --calibrate --repeats 2
python3 bench/measure.py build/runs/main.jsonl --with-ollama \
    --tuning build/runs/tuning.jsonl --repeats 2
python3 bench/report.py build/runs/main.jsonl --tuning build/runs/tuning.jsonl --out build/runs
python3 bench/chart.py build/runs
```

To try a subset, pass `--agents 1 4 16` and a distinct output name. Omit `--with-ollama` in both commands for the llama.cpp comparison alone. Do not mix calibration manifests. Each trial flushes one JSON record to disk. Resumption checks the run plan, artifact digests, task IDs, prompt lengths, generated text, per-request counts and latencies. A partially written JSON record is an error. Keep it for recovery and start a new output file if necessary.

## Recorded run

[Raw timing records](../results/paired/main.jsonl) and the [run manifest](../results/paired/main.manifest.json) cover all 224 measurement trials. The 84 [tuning trials](../results/paired/tuning.jsonl) and [calibration manifest](../results/paired/tuning.manifest.json) contain 672 other responses. Every trial used a fresh process. All three upstream comparisons selected one inference thread. llama.cpp selected unified KV, and both offload policies selected synchronous execution. The Convoy engine selected 100 microseconds of grace. Its HTTP configuration selected zero.

The [16-lane engine result in the earlier sweep](../results/cues/REPORT.md) was slower than interleaving, and the [full sweep](../results/paired/REPORT.md) was faster at that same concurrency. Builds, contention and observed route timing differ between runs. Treat the sign change as evidence that short runs are unstable. On an otherwise idle machine increase the repeat count, record thermals and repeat the measurement in independent sessions. These records support claims about the measured fixture and the number of matches observed. They do not establish a larger-than-RAM speedup.

## Measurements

* The 32 authored cues were used to train the fixture. Split them for performance tuning only. IDs 24 through 31 choose settings at one and eight agents, with two repeats. The largest geometric mean of task rates wins for each implementation and scope. The 24 other prompts form the timed workload, twice at each concurrency from one through 16. All arms at a given concurrency and repeat use the same seeded permutation. Trial order is randomized.
* Both Blood policies have a two-slot LRU and one graph thread per active lane. A tuning key such as `2-100-sync` means two slots, a 100 microsecond grace interval and synchronous compute. Convoy also tries zero grace with synchronous and pipelined compute. Interleaving tries both compute modes with zero grace and never fans a read out to another request. Neither policy changes the router. The slot count is deliberately far below the model's 24 experts to create eviction pressure.
* llama.cpp uses the clean stock CPU library at commit `aa16847d7c49c1094d076dc8e1cdd2413b485a98`. Both its direct engine and server explore 1, 2 and 4 threads with unified KV plus 4 threads with split KV. Ollama 0.40.22 uses the same release of llama.cpp. It tests 1, 2 and 4 threads with parallelism set to the number of agents. CPU-only flags disable backend offload. There is no separate Ollama engine row because the actual runner for this GGUF is llama.cpp.
* Tokenization, prefill, greedy selection and accepted output handling are timed. Every arm uses the same raw prompt, 256 context tokens per sequence, zero temperature, unit repetition penalty and a 12-token cap. The byte vocabulary maps every target byte to one token. EOS is excluded. A run fails if any response, prompt token count or generated length is wrong. No prompts are used for server warmup in the socket-pair run.
* **Engine** runs from loaded weights and prepared input lines to the last completion. The bare llama.cpp harness uses continuous sequence refill and emits IDs. Blood also parses request JSON and serializes its replies. The engine comparison includes those differences. Per-request timing starts at admission. The engine's first-token duration measures its first greedy decision.
* **Server** runs from a shared client barrier until the last client receives the final event. Each worker immediately takes the next waiting task. Timings include HTTP parsing, queues and chunked delivery. Client first-text latency counts the first nonempty content. Startup, model import, process teardown and the idle sample are excluded from throughput.
* **I/O** uses the storage-driver read operation and byte counters on the selected physical SSD. On Darwin the default is `disk0`. On Linux set `CONVOY_DEVICE` to an appropriate block device name. Check the volume's physical backing before interpreting the counters. Separate process disk bytes come from operating-system accounting. Missing counters remain empty. The 100 ms idle sample is contextual and never subtracted. Readahead, caching, swap and unrelated workloads can change device counts independently of the application. The logical expert bytes are the sum of completed positional reads.
* **Memory** for a single process uses the peak reported by the OS. For Ollama the harness samples the server and its one persistent runner together, targeting 5 ms spacing. The number of samples is recorded. Scheduling delays can make sampling much coarser. RSS may double-count shared mappings. On Linux process sampling uses each process's VmHWM. Neither method includes the OS page cache in its entirety.

Rates use total completed tasks divided by total timed seconds, multiplied by 3,600. Percentiles use nearest rank over all requests in the reported cell. Trial minima and maxima reveal instability. Short repetitions on a shared host do not establish significance.

### Check sensitivity to a single run

The [matched-repeat analysis](../results/paired/SENSITIVITY.md) gives each control a comparison at all 16 levels. Omit the same one repeat from both arms in turn. Recompute rates from elapsed times and percentiles from individual tasks each time. If the comparison ever reverses or ties, treat the direction as sensitive. The original two-slot server result against interleaving was sensitive at seven of the 16 levels. Against the llama.cpp server, Convoy lost in every full and reduced cell. Every headline table retains all measurements.

Use `python3 bench/sensitivity.py DIRECTORY` after generating the full report. The CSV records the smallest and largest remaining percentage changes for both rate and latency as signed fractions. A positive rate change favors Convoy and a positive p95 change favors the control.

## Four-slot comparison with consecutive reads

After the same build and fixture steps as above, run `make compare`. This separate experiment uses normal OS caching. It evaluates 140 calibration cases and 448 timed cases. The two sets use disjoint prompt IDs and the same binary and workload digests. The locked winner for each implementation and scope runs four full permutations at each concurrency from one through 16. Concurrency blocks and the order of implementations within each block are shuffled with fixed seeds.

Both offload arms have four 48 KiB slots. Interleaving explores synchronous and pipelined computation. Convoy includes those settings, a synchronous 100 microsecond window, a run with eviction assistance only and the three base settings under each of the two four-key read layouts. The `span` suffix selects ordinary slots. The `planes` suffix selects the tensor layout. The `drain` suffix serves resident work before eviction with single-key reads. Calibration keeps the original thread and unified KV candidates for the upstream engines. The largest geometric mean rate over four calibration trials wins, even if a different choice later appears attractive on an evaluation prompt.

The default comparison target checks for 40 GiB free storage and, on macOS, at least 16% in the system memory pressure query before starting each trial. Adjust `BENCH_GUARD` for a different host. A pause preserves every completed row. Rerun with identical inputs to resume. Keep the receipts and raw results together. The 1.5 MB Cues digest is mandatory. The runner never constructs a larger model.

The [four-slot F32 measurements](../results/guarded/REPORT.md) used the [frozen benchmark source](https://github.com/nazeeh111/Convoy.blood/tree/7acb7ca31ae281c3033a32011d55e6d86f4f242e). The later audit logging and experimental layer ordering were absent. Rebuild that revision to repeat the original procedure. Current builds use the same F32 trial design and require a new run directory when a digest changes. The two offload policies have equal capacity but choose their computation settings independently. The result therefore compares whole configurations. Use the [four-arm ablation](range-experiment.md) to isolate the I/O changes.

The first attempt to calibrate stopped on the ninth case when the reader rejected a keepalive comment. The completed 140-case calibration restarted from zero after the fix. No timing from the incomplete attempt enters a reported rate. Some four-thread calibration cases took minutes on the shared host. They remain in the [raw calibration data](../results/guarded/tuning.jsonl). Both upstream backends selected one thread. The [matched-repeat diagnostic](../results/guarded/SENSITIVITY.md) found 11 stable HTTP wins against interleaving and no stable HTTP wins against the two other servers.

The llama.cpp HTTP baseline can send an [event-stream comment](https://html.spec.whatwg.org/multipage/server-sent-events.html#event-stream-interpretation) while it waits. The harness counts all elapsed time and ignores those comments when looking for generated text. Truncation, wrong stop reasons, missing answers, duplicate terminal records and unexpected cached prompts still fail the trial. The [reader tests](../tests/benchmark.py) cover these cases.

### Repeat on the same trained model with Q4_0 experts

The smaller variant uses the existing Cues file and converts only the routed gate, up and down tensors to Q4_0. Each expert has 6,912 bytes of payload. The whole file is 511,616 bytes. The [converter](../bench/fixtures.py) checks the source and output digests, makes one temporary file and links it into an isolated local Ollama store. It cleans up when the command exits. The placeholder `generated/cues-Q4_0.gguf` in records identifies this regenerated artifact. No model file is checked in.

```sh
python3 bench/measure.py build/runs/q4/tuning.jsonl --experts-q4 --range-tuning \
  --with-ollama --calibrate --repeats 2 --reserve-gib 40 --min-free-percent 16
python3 bench/measure.py build/runs/q4/main.jsonl --experts-q4 --range-tuning \
  --with-ollama --tuning build/runs/q4/tuning.jsonl --repeats 4 --reserve-gib 40 --min-free-percent 16
python3 bench/report.py build/runs/q4/main.jsonl --tuning build/runs/q4/tuning.jsonl --out build/runs/q4
python3 bench/sensitivity.py build/runs/q4
python3 bench/chart.py build/runs/q4
```

These commands use the macOS memory check. Omit `--min-free-percent 16` elsewhere. The [quantized parity audit](../results/layout/quantized.json) gives this variant its own independent routing fingerprint. The 32 target answers happen to stay the same even though some expert choices change. Only compare backends within a single precision, using the same weight bytes and settings chosen on that variant's calibration partition.

The [measured Q4_0 study](../results/q4/REPORT.md) used [the pinned harness](https://github.com/nazeeh111/Convoy.blood/tree/e3271d23ab6508b1a46a7dea037b9cb9bac78e41/bench) with the same four-slot runtime binaries as the F32 trial. Compare [calibration](../results/q4/tuning.jsonl), [evaluation](../results/q4/main.jsonl), [engine](../results/q4/engine.csv), [HTTP](../results/q4/server.csv) and [sensitivity](../results/q4/SENSITIVITY.md). Both upstream servers won on throughput and p95 at all 16 concurrency levels. Convoy beat the tuned interleaved HTTP configuration even at one agent, where sharing across requests is impossible. That win cannot be explained by inter-request sharing.

## Cache sensitivity

Use the following optional command on Darwin with the Cues model. It requests F_NOCACHE on each model descriptor. Both offload policies use two expert slots, no intentional wait and synchronous compute. These are matched settings, separate from the tuned run. The OS may still service requests from caches. This experiment neither flushes system caches nor attempts to force a cold device.

```sh
python3 bench/measure.py build/runs/uncached/main.jsonl --modes convoy interleaved \
    --uncached --repeats 2
python3 bench/report.py build/runs/uncached/main.jsonl --partial --out build/runs/uncached
```

The recorded study ran [1, 4, 8 and 16 agents](../results/uncached/main.jsonl) first and [the other 12 counts](../results/uncached/supplement.jsonl) in a second invocation. Both used the same executable digests, flags, settings, workload and two repeats. The reports pool observations within each concurrency only. Check the published results without running inference.

```sh
python3 bench/report.py results/uncached/main.jsonl --also results/uncached/supplement.jsonl \
    --partial --out results/uncached --check
```

There were 3,072 completed tasks across 128 trials. Both [the direct engine](../results/uncached/engine.csv) and [the HTTP server](../results/uncached/server.csv) lost on throughput at one to three agents and beat interleaving at four to 16. [The chart](../results/uncached/sharing.svg) shows each concurrency. At 16 HTTP agents, the operating system charged Convoy 49.1% fewer process disk bytes per accepted token than interleaving. At one agent its measured process bytes were higher despite equal logical fetches. These observations cannot be generalized to a pretrained sparse model.

## Transport and control checks

The measured adapters use connected Unix stream sockets in an environment where binding ports was denied. The HTTP paths still parse actual bytes, expose backpressure and stream the real results. The [Ollama overlay](../bench/build_ollama.py) replaces connection establishment, selects the isolated runner, fixes CPU and cache flags and logs the runner PID for accounting. The API handlers, scheduler, request rendering, inference and response conversion execute in the pinned upstream source. The [llama.cpp adapter](../bench/build_server.py) changes socket intake at the HTTP library boundary. Both use the same runner binary. The Go side uses a dedicated local model store and verifies that the model layer still refers to the pinned file. It does not connect to the operator's daemon.

For a separate ordinary TCP run on a host that permits loopback binding, put the stock `ollama` and `llama-server` executables on PATH and run `python3 bench/live.py build/runs/tcp.jsonl`. This uses a temporary store and fresh ports. It uses a different calibration partition and warmup and is excluded from the socket-pair tables. Verify SDK behavior separately with `python3 tests/clients.py --host http://127.0.0.1:11435 --lanes 4` against a running four-lane Cues server.

The [capacity audit](capacity.md) uses a separate generated model larger than physical RAM. Its two-request observations cannot establish the larger-model scaling curve.
