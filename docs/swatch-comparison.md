# Matched offloading on previously unseen histories

[Swatch](swatch.md) separates model accuracy from runtime parity. This follow-up asks how serving those histories changes when only dispatch or read grouping is varied. It also checks two independently tuned upstream CPU runtimes. Run it after recording the first model and independent reference. Use the same GGUF bytes in all arms. Regeneration must reproduce the recorded checkpoint digest. Never place the checkpoint or a machine-specific model path in a measurement file.

## Experimental design

Freeze the weights, the 128 cases and the one-lane reference before timing. The reference must end in EOS within seven target positions and produce nonempty byte outputs in the task alphabet. Otherwise report the behavior and skip the byte-count throughput study. Report exact target matches separately from requests completed with the independent output. A wrong model answer still consumes time. A serving mismatch, missing sample or nonterminal stream invalidates the trial.

Each agent count from one to sixteen sees four blocks of 32 different color pairs. Blocks 1 and 2 ask A and blocks 3 and 4 ask B. The order of the two colors changes across blocks. The dataset includes every question and ordering once per pair, giving 128 timed outputs per implementation at each concurrency. This is paired input variation. It does not estimate the variance of repeating an identical block. Randomize the order of the histories inside each block, agent counts within the pass and the implementations in each cell with fixed seeds. Keep the same history order across implementations and scopes in each cell.

## Policies and comparators

Every offload arm has four slots, the same 64-token prefill chunk, one thread per private lane, synchronous compute, cyclic ownership and no intentional wait. A history contains 61 prompt tokens. A 64-token chunk lets the model ingest that history in one pass. Interleaving and sharing both use single-key reads and plain LRU. Only the sharing arm can use a dispatch for several requests. The third arm combines sharing, assistance before eviction and consecutive reads of up to four demanded keys, with ordinary slot layout. Use the same settings at every concurrency in both scopes.

The primary comparison is single-key sharing against interleaving. Measure the pooled task rate, p95 and logical fetch change at every agent count and the median paired change over counts 8–16. Keep the additional grouped-read results separate. All results include the one-agent case as a negative control.

The other controls are a clean llama.cpp batch engine, a streaming llama.cpp server and streaming Ollama. Tune on eight development histories, two repeats at one and eight agents. The llama.cpp grid covers one, two and four threads with unified KV, and four threads with separate KV. The HTTP grid allows prefix reuse. Ollama tests one, two and four threads with its default cache behavior. Freeze the geometric-mean rate winners. The direct engines receive identical pre-rendered ChatML. HTTP receives all three messages on the corresponding chat endpoint. Check the template before timing and record prompt caching independently of shared weight use. Report Ollama separately over HTTP. Its GGUF engine is llama.cpp.

All arms start a fresh process for each trial. Keep model loading outside timing. Use the [same linked library, connected sockets, counting methods, guards and limitations](chat-benchmark.md) as the Cues comparison. The primary endpoint is completed requests per hour. Calculate p95 from individual observations, report peak memory per cell and normalize device-wide read operations and process disk bytes by accepted non-EOS token counts. Treat device traffic as a noisy machine-level observation.

## Reading the results

Use the single-key comparison for the effect of enabling shared execution. The grouped policy also changes eviction handling and how several cold keys are read. It can cut the number of read batches while increasing the number of experts loaded. The native code submits several positional I/O calls for each batch.

After the first sharing audit, a separate accounting check was added. For each private routed operation, count its distinct expert IDs once each, including repeated prefill destinations. Sum over the 128 reference histories. The measured dispatch count plus extra lanes served by those dispatches must equal that total in every offload cell. Each dispatch is a load or a cache hit. Subtracting the hit difference from the dispatch difference therefore gives the load difference exactly. The identity cannot tell which individual hits were merged and which were lost through cache order.

Two sensitivity checks leave out matched inputs. Recompute each calibration winner after dropping each of the four tuning blocks, without changing the frozen selection. For each measured pair of policies, omit each 32-history block and recompute the pooled rate ratio on the other three. Preserve the full-run results. These diagnostics were added after observing the spread in calibration times. No timing observation is rejected for being slow.

## Reproduction

Use the [CPU build](benchmark.md) and Python training packages for Swatch. The published trial uses the [first evaluation reference](../results/swatch/recall.json). Run `make compare-swatch` from the checkout root. It verifies the receipt and the 44 calibration and 576 evaluation settings, trains in a temporary directory and compares the regenerated digest and independent routes before timing. It uses a dedicated Ollama model store under the same temporary directory. The two offload modes use a 256-token context, matching the upstream engines. The standalone audit’s 128-token context has the same padded length. The driver rechecks the reference before timing with the comparison context.

The command caps auxiliary numerical library threads at one. Upstream GGML graph thread counts remain the calibration variable. Each record is flushed and synchronized before the next trial. After an interruption run the same command to verify the prefix against the fixed plan before appending. If a recorded binary, script, checkpoint or host signature changes, use a new `SWATCH_OUTPUT` folder. The guard checks 40 GiB free disk space and, on Darwin, a minimum of 16% system-wide free memory before each trial. Set `BENCH_GUARD` to supply different local limits.

The report identifies a local build whose binaries differ from the initial audit. The published measurements additionally require matching fingerprints for the native library, Convoy and the independent engine. Training libraries can change the resulting bytes. For a local reference on a different machine, run these commands. Keep the resulting measurements separate from the original comparison.

```sh
make audit-swatch
make compare-swatch SWATCH_RECORD=build/runs/swatch-local.json SWATCH_OUTPUT=build/runs/local-swatch
```

The local reference remains an explicit file. A later `make audit-swatch` will refuse to overwrite it. Both targets remove the temporary weights after completion. The performance driver requires every independent output to be nonempty, hexadecimal and EOS-terminated before the seven-token limit. It preserves model mistakes in the accuracy and successful-task columns.
