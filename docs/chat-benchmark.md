# A matched chat comparison

This run exercises a user message through the actual chat APIs at each concurrency from one through 16. Earlier [generation measurements](benchmark.md) use short raw prompts. Keep the results separate. Every arm here receives the same 1,525,408-byte F32 Cues weights and the same one-turn conversations. The model memorizes the 32 targets. A correct answer tests delivery, routing and execution. It says little about language quality.

## What is held fixed

A task supplies a single user message with the cue and a colon. The ChatML prompt for `France:` contains 26 tokens. All three special markers are single tokens in this tokenizer. For each task the verifier checks the complete prompt length, output bytes, first-content time, completion and number of accepted non-EOS IDs. The model has a byte token for every target character. It uses a 256-token context, a 12-token generation cap, temperature zero and unit repetition penalty. The [runtime](prefill.md) evaluates the last layer for only the prompt positions requiring outputs.

| Scope | Implementation | Request and measurement |
| --- | --- | --- |
| HTTP | Convoy and interleaving | Stream `/api/chat` using the recognized template in the GGUF. Both use private contexts that clear on reuse. |
| HTTP | Ollama 0.40.22 | Stream `/api/chat` using the imported ChatML template. Check the template through `/api/show` before starting the timer. Count any reported prefix hits. |
| HTTP | llama.cpp b13085 | Stream `/v1/chat/completions` with ChatML. Check `/apply-template` outside timing. Require the usage event, matching prompt and cache counters, a stop event and the final stream terminator. |
| Engine | Convoy and interleaving | Send the already rendered ChatML text as raw JSON lines. Measure prompt evaluation, decoding and output handling. |
| Engine | llama.cpp b13085 | Decode hexadecimal input lines back to the identical multi-line prompt before timing. Use the clean library and continuous batching. |

HTTP measures the clients up to the last parsed response over connected local sockets. First text excludes heartbeats and empty role events. The two upstream APIs include EOS in their output counts on this fixture. Retain their original counts, subtract EOS when comparing with accepted output and verify both quantities. A server may reuse the static ChatML prefix. Record that separately from shared expert weights. No engine arm reuses prompt KV. The [seven paths](../bench/measure.py) include one direct llama.cpp engine since the pinned Ollama delegates this GGUF to that library. See [transport details and caveats](benchmark.md) for the connected socket adapters and device counters.

## Tuning before evaluation

Use only cues 24–31 for calibration, once at one agent and once at eight, with two order permutations. For each scope and implementation, maximize the geometric mean of four task rates. Apply each winning configuration unchanged to 24 other cues at every agent count, in four permutations. Shuffle concurrency blocks and the implementations within each block by the [fixed seeds](../bench/measure.py). Start a new process for every trial.

| Implementation | Candidates per scope | Choices |
| --- | ---: | --- |
| Convoy | 20 | [Four-slot grid](benchmark.md) with prefill chunks of 16 and 64 |
| Interleaving | 4 | Four slots, synchronous or pipelined, chunks of 16 and 64 |
| llama.cpp engine | 4 | One, two or four threads with unified KV, or four with separate KV |
| llama.cpp HTTP | 8 | The four engine thread and KV choices, each with prompt caching enabled and disabled |
| Ollama HTTP | 3 | One, two or four inference threads with concurrency set to the agent count |

The `-b64` suffix marks the larger offload chunk. The `-reuse` suffix enables llama.cpp HTTP prefix caching. The other llama.cpp HTTP candidates explicitly disable it. Ollama uses its own cache behavior. Parameter names, thread pools, conversion and memory accounting differ across runtimes. This is a tuned whole-system comparison. A difference between independently tuned arms cannot be credited to one optimization.

## Reproduce

Build the pinned server, example and benchmark binaries with the [benchmark guide](benchmark.md). Run `make compare-chat` with ordinary caching on a suitable CPU host. Each trial checks the configured disk and memory reserve. Generated files go under `build/runs/chat/`. The [stream tests](../tests/chat_benchmark.py) require only Python. All 252 calibration trials and 448 timed trials must finish before reporting. On interruption, repeat the same command. The runner checks the existing input digests, plan, arguments, counters and responses before appending. Use a fresh directory if any recorded executable, model or benchmark input changes.

Tasks per hour divide all completions by total elapsed hours. P95 uses nearest rank across requests in a cell. Peak RSS is the largest recorded trial peak. Ollama uses the sampled sum of its server and runner. A machine-wide SSD count includes other applications and cannot identify the physical operations saved by one process. The reports also retain logical expert reads, process disk bytes, background device traffic and sensitivity to dropping one matched repetition.
