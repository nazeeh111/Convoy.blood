# Experiment design for consecutive expert reads

Can Convoy serve more exact requests from the same cache and the original GGUF layout? Count two interventions separately. First consume pending hits before overwriting a cache slot. Then use vectored reads for consecutive expert IDs that have all already been requested. A span of four means at most four existing slots, with no padding reads, predicted routes or alternate weights.

## Decision rule

The primary comparison is grouped reads against the original same-key sharing policy with file caching discouraged. Use the nine concurrency levels from eight through 16. Pool counts within each level and scope. To recommend grouped reads on this workload, require a median reduction of at least 10% in positional read calls per accepted token and in process disk bytes per accepted token. Require a positive median change in task rate and no increase in median relative p95 in both engine and HTTP results. Show all the individual results, including lower concurrency and reversals. The stronger comparison against eviction assistance alone determines how much additional benefit consecutive file ranges provide. Do not extrapolate to larger models from this fixture.

Keep the existing default during the experiment. Rerun a cached control at 1, 4, 8 and 16 agents to assess the cost when reads are cheap. A reduction in application calls, a reduction in billed disk bytes, a reduction in device traffic, and a throughput improvement are four different measurements.

## Matched design

Use the locally regenerated Cues digest and existing 24-prompt test split. Four arms share four cache slots, zero intentional wait and synchronous compute. The interleaved control serves one lane at a time from the shared cache. Convoy shares a selected key. Drain adds service before eviction. Span4 adds adjacent reads to Drain.

For each concurrency and scope use four task permutations, with the same permutation across arms. Rotate the implementation order in a balanced four-period design. Each arm occurs once at each position and follows each other arm once. Use a fresh process per trial. Two levels of timing cover independent engine admission and client-observed HTTP streaming. Reuse the counting and correctness rules of the [original study](benchmark.md). Include a pre-trial sample of device activity. Do not subtract background reads or drop slow trials. The measurements are descriptive at four repeats.

```sh
python3 bench/ranges.py build/runs/disk --uncached
python3 bench/ranges.py build/runs/cache --agents 1 4 8 16
```

## How one turn works

1. The cyclic owner chooses a real top-k key. A hit is served immediately. For a miss, form a set of cold expert IDs in this same layer, using only rows whose activations are already parked. The active model is fixed for the entire server process.
2. Find the uninterrupted run of required, missing IDs containing that key. Cut it into groups from the lowest ID, bounded by the requested width, available slots and a 128 MiB combined payload limit. A single larger expert may still run if it fits the cache budget. Choose the group containing the original owner.
3. Pick distinct least-recently-used victims. If a victim has a pending consumer, apply its immutable weights before overwriting it. An assist cannot trigger another miss. Retire the old mappings and read the exact gate, up and down slices into their destination slots. Resume any short read at its byte cursor. Publish all keys together only after all three transfers succeed.
4. Check for late arrivals that reached this layer during the reads. A row finished by an earlier assist stays parked until release. Write each expert output to the original token and rank. Execute the owner's key first and join outstanding compute before freeing graph scratch or overwriting buffers.

The [planner](../src/extents.blood) and [scheduler](../src/schedule.blood) are Blood. The [native boundary](../native/range_io.hpp) checks file and destination bounds and submits one vectored system call for each complete tensor range. The original graph owns the weighted reduction, attention and separate KV contexts. Nothing rewrites the model.

### A limited optimality result

Freeze the ready set. Assume all requested keys are cold, allow no extra payload and permit at most W consecutive IDs per file range within a single tensor. A maximal uninterrupted run of length L needs at least the ceiling of L divided by W ranges. Adding the lower bounds for each run is valid because no legal range crosses a hole. The increasing-ID partition realizes the bound. Any owner can take its own chunk first. The two remaining fragments start at chunk boundaries and have exactly one fewer chunk in total. Repeating the argument proves that the order in which owners are selected cannot increase this count on that frozen input.

This counts tensor ranges. It does not bound SSD operations or elapsed time. New arrivals, hits on different layers, per-request deadlines, page alignment and variable tensor sizes can change the live result. [Exhaustive tests](../tests/extents.py) enumerate 16,128 anchored choices and check the lower bound against an independently enumerated optimum. The [real trace experiment](../bench/extents.py) verifies the single-key denominators against the earlier CPU replay.

| Suffix workload | Agents | Width 2 | Width 4 | Width 8 | Width 4 with layer skew |
| --- | ---: | ---: | ---: | ---: | ---: |
| OLMoE | 1 | 9.25% | 9.96% | 9.96% | 9.96% |
| OLMoE | 8 | 35.43% | 50.62% | 54.75% | 9.91% |
| OLMoE | 16 | 42.63% | 63.20% | 71.72% | 9.91% |
| Granite | 8 | 41.79% | 62.06% | 69.92% | 20.38% |
| Granite | 12 | 44.80% | 67.14% | 77.21% | 20.43% |

Percentages give fewer ranges than same-key sharing alone. All arms fetch the same number of expert payload bytes here. The [280 rows](../results/trace/extents.csv) include all supported concurrency levels, alignment and skew, and widths through 16. The experiment ran before the grouped native primitive was built.

### Waiting and failure boundaries

An ownership turn advances the cyclic cursor once. Every continuously parked lane receives work within at most the number of lanes in owner turns, even if no one else needs its keys. A turn with width W can execute up to W pre-eviction hits and W fresh keys. The bound is therefore on scheduling work. The grace window is paid at most once per graph visit. OS stalls and compute are not preemptible. An extra-wide turn can increase latency for a disjoint request. Inspect both the maximum turn gap and the maximum number of dispatches per turn in the raw metrics.

A failed positional read stops the run. No partial group becomes resident. [Native tests](../tests/range_io.cpp) cover 6,345 byte cursors, non-monotone slot indices, a real short read, EOF and invalid ranges. The [full precision audit](../results/ranges/parity.json) includes every concurrency from one through 16. The [quantized audit](../results/ranges/quantized.json) converts only the small fixture's expert rows, one temporary variant at a time. It compares each against a separate single-sequence llama.cpp run on the identical file. Changing precision may change the model's output. No decoder changes precision while serving a request.

## Measurements

The [512 disk trials](../results/ranges/disk/REPORT.md) meet the decision rule on this fixture. Relative to same-key sharing at eight through 16 agents, median task throughput rose 45.6% in the engine and 60.6% over HTTP. Process read bytes per accepted token fell 18.2% and 19.6%, respectively. Drain alone reduced process bytes but its median HTTP throughput change was −0.2%. Span4 recovered more than eviction assistance alone. It still lost on HTTP throughput at four agents and on HTTP p95 at one, two and 14 agents.

The [128 cached trials](../results/ranges/cache/REPORT.md) show why the new path is opt-in. Across the two high concurrency counts, eight and 16, the median engine throughput change was −15.3% while the HTTP change was +25.7%. These short samples include scheduling and host noise. System-wide device traffic was substantial. There is no claim of a production speedup relative to another serving engine.

### Pinpointing read amplification

The [storage probe](../bench/scatter_probe.py) makes a temporary 1.5 MB copy of the generated fixture, writes it using F_NOCACHE and verifies every destination against the corresponding original bytes. It closes and discards that file after measurement. An earlier buffered validation on the timed file had warmed those pages and every process delta was zero. The probe keeps validation bytes separate.

At four slices of 16 KiB each and the actual GGUF offsets, scattered destinations were charged two disk bytes per payload byte. A contiguous destination was charged 1.25. One page of extra reads on a four-page misaligned payload is consistent with the latter figure. The counters measure the whole process and do not identify physical NAND accesses. See the [24 observations](../results/ranges/probe.json). This is a read experiment without inference.

## Related systems

[SSD-LLaMA](https://arxiv.org/html/2609.18110v1) repacks each expert's three tensors into an aligned block offline. [Bevy](https://arxiv.org/html/2611.04794v2) interleaves requests and batches ready work, using expert packs in its disk configuration. Convoy groups nearby IDs within each original GGUF tensor and allocates no second weight store. [Tideway](https://arxiv.org/html/2611.14848v1) studies phase-dependent memory tiering and merging adjacent transfers. The [Strata single-copy experiment](https://arxiv.org/abs/2612.15161) motivates direct reads into working slots on unified memory. [APRO-MoE](https://arxiv.org/abs/2612.16084) makes a different precision and residency trade-off by storing a lower-precision base plus refinements. Convoy's exact comparison holds the selected experts and their input-file precision fixed. These systems have different hardware, models, capacities and objectives. Their headline rates are not baselines for these measurements.

## Check the records

Use the [benchmark setup](benchmark.md) to prepare dependencies. The first two tests below run offline without model weights. The native and integration checks need the compiled controls, Cues, the Python SDK, Node and TypeScript. The optional disk measurements require Darwin.

```sh
python3 tests/extents.py
python3 tests/range_results.py
python3 bench/extents.py --out results/trace/extents.csv
make verify-ranges
make ranges
python3 bench/scatter_probe.py
```

To use the grouped policy with the standard API, pass `--slots 4 --read-span 4` at startup. `--drain-victims` isolates eviction assistance without grouping. Leave both options unset for the original scheduler. The [Python](../results/ranges/python.json) and [JavaScript](../results/ranges/javascript.json) checks both require at least one joined range as well as the expected streaming replies.
