# Convoy.blood acceptance

The requested deliverable is a Blood-native local MoE server capable of serving a model larger than available RAM, with documented streaming Ollama chat and generation compatibility. Blood must own the scheduler and expert loader. Native accelerator kernels need a measured or architectural justification.

Different prompts must be able to consume one expensive read after divergence. Preserve the actual routing decision, position and weight of each expert. Keep conversations independent. Bound additional waiting. Check exact greedy decoding against independent evaluation. Study current offloading and speculation and replay real routes on CPU before building kernels.

Test 1 through 16 agents with identical supported weights on the same machine. Compare with tuned Ollama, llama.cpp and an interleaved offload control. Report server and engine separately. Include completed tasks per hour, p95, peak memory, physical SSD reads per accepted token, and losses. Supply runnable, reproducible code. Keep failed or unavailable comparison cells visible and do not infer SSD savings from application reads.

The optional live read policy must use only observed stalls, pending ages and selected work. Group consecutive cold choices when reads dominate, stop waiting as the cache warms and preserve each request's original greedy tokens and ranks. Compare a mixed workload on one running server with the strongest tested fixed policy for each objective, including the slowest completions. Keep the fixed default until repeatable gains hold on a supported pretrained model under an enforced memory limit. The [decision protocol](adaptive.md#what-would-justify-a-change) separates measured improvement from eligibility.

Acceptance evidence includes single-request and concurrent HTTP tests, per-rank and token comparisons, an actual capacity run, and matched raw trials. Distinguish a generated memory stress test from pretrained-model evidence and a transport harness from TCP. See the results for exact coverage and open limitations.
