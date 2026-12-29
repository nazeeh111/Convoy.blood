# Does the faster dot product help complete requests?

The [kernel experiment](neon.md) times only projections. The [first Swatch comparison](swatch-comparison.md) found that saving dispatches could increase expert loads. This follow-up crosses execution policy with kernel choice on the same regenerated model. Its primary question is whether the register tile helps the grouped policy in the complete engine and server.

## Fixed inputs and controls

Use the CPU, model digest, 128 evaluation histories, private chat format, 256-token context and four input blocks from the first comparison. Recheck every greedy answer and routed rank against the independent engine before timing. Reuse the original prompt order within each block at each agent count. Test every concurrency from one through 16. Shuffle the counts within each block and the implementations within each count with independent fixed seeds. Each measurement starts a fresh process. Use the [same timing boundaries and storage counters](chat-benchmark.md) and keep every trial.

Run each offload policy twice on each block in each scope, once with ordinary GGML and once with `--f32-neon`. Keep four slots, a 64-token prefill chunk, synchronous expert computation, one graph thread per lane, ordinary file caching and zero grace. Test these policies.

* **Interleaved** uses a shared cache with one participating request per dispatch.
* **Single** executes all ready matches and releases completed rows immediately.
* **Grouped** adds victim assistance and reads of up to four consecutive demanded experts.
* Include **shadow** and **shadow with eviction service** only if the original [trace decision rule](shadow.md) passes and both policies pass live correctness checks. These variants retain the private order of interleaved service, with unmaterialized cache tags. Keep their results separate.

The [trace replay](../results/trace/SHADOW.md) passed three of the four requirements. The live grid therefore includes just the first three policies. It has 15 configurations per agent count across the two scopes, or 960 trials in four blocks.

Rerun the three upstream controls in the same randomized schedule. Freeze the [original tuning choices](../results/swatch/performance/calibration.csv) from development inputs. Use two threads and unified KV for the direct llama.cpp engine, one thread with unified KV and prompt reuse for its HTTP server and one thread for Ollama. Ollama's GGUF runner is llama.cpp. Do not tune on evaluation durations.

## What counts

Require every request to complete with the independently verified byte output, including the upstream controls. Check prompt and generated token counts, shared work, cache accounting, service bounds and the number of eligible vectors executed by the new path. Store individual request durations, first output, text, prompt reuse and complete counters. The fixed synthetic histories supply all inputs. Keep models out of measurement records.

Each cell covers all 128 histories. Pool total elapsed time for completed tasks per hour. Compute nearest-rank p95 from individual completions. Report maximum observed peak memory and physical SSD read operations per accepted output token, alongside per-process disk bytes. Retain the pre-trial samples and report background activity separately.

The primary comparison is **grouped with NEON versus grouped with GGML**. Use the median of paired rate changes at 8–16 agents and the analogous change in p95. Require over 5% higher median rate, no median p95 increase and more than 18 wins across the 36 matched blocks **in each scope** for a positive end-to-end recommendation on this model. A fast kernel may lose this test. Keep opt-in settings regardless. Also report all within-policy kernel comparisons, matched sharing versus private dispatches and grouped versus the upstream controls.

Check the sensitivity of each rate result to dropping one input block at a time. These are different histories on a shared machine. The variations do not provide statistical confidence intervals. Compare only within this campaign when attributing a change to a flag. The previous experiments provide their own evidence under different arrival timing and machine load.
