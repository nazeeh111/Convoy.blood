# A prompt needs one next-token prediction

When a prompt spans several microbatches, attention updates the private key/value cache on every chunk. The final layer's feed-forward network only needs to produce a prediction at the **last prompt position**. Asking for one output at the end of every chunk sent Convoy to storage for expert ranks whose results were discarded.

An independent check exposed this difference. The generated IDs and input token counts matched, yet the router tap in a separate unmodified llama.cpp library reported an empty final-layer selection at intermediate chunk boundaries. The earlier Convoy build reported two additional ranks at each boundary on Cues. The [runtime](../native/engine.cpp) now supplies an explicit all-zero output mask on those chunks. The last prompt chunk and each decode retain normal next-token selection. No target expert IDs are substituted.

## Results on 16 different four-turn histories

The [inputs](../tests/conversations.py) include Unicode, embedded punctuation and different system, user and assistant messages. Each run used the same rendered ChatML, a four-token generation limit, four expert slots, width four, tensor planes, synchronous compute and no grace delay. The independent library was run with one sequence at a time. Each row below covers all 16 histories. Each produced the same 43 accepted token IDs across the 16 histories as its independent reference.

| Tokens per chunk | Lanes | Old ranks | Required and delivered ranks | Old loads | New loads | Change in loads |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1 | 8,958 | 6,082 | 8,958 | 4,020 | −55.1% |
| 1 | 16 | 8,958 | 6,082 | 3,032 | 1,894 | −37.5% |
| 16 | 1 | 6,246 | 6,082 | 1,820 | 1,656 | −9.0% |
| 16 | 16 | 6,246 | 6,082 | 358 | 276 | −22.9% |
| 64 | 1 | 6,114 | 6,082 | 794 | 762 | −4.0% |
| 64 | 16 | 6,114 | 6,082 | 156 | 192 | **+23.1%** |

The **rank savings are deterministic** for these prompts, model and chunk sizes. For a prompt of P tokens and chunk width B, the old path performed two additional ranks for each of the first `ceil(P / B) − 1` chunks. The last layer was still needed once at the end. The correction also changes the order of cache visits. With 16 lanes, asynchronous arrival times can change how many other requests can use a read. The 64-token row is a loss. Each cell is one audit with tracing enabled. No timing or physical SSD benefit can be inferred from these counts.

[Before](../results/prefill/before.json) · [After](../results/prefill/after.json) · [Test and verifier](../tests/prefill.py)

## How to check

Run `python3 tests/prefill.py --check results/prefill` without a compiler or weights. It checks the references against the byte tokenizer, chunk boundaries, layers and selected ranks, verifies the new ordered-output fingerprints and reconciles the rank difference with both runs.

For a live check build Convoy, Cues and the independent baseline as in [the benchmark guide](benchmark.md). Run `python3 tests/prefill.py`. The [reference executable](../bench/llama_batch.cpp) accepts `--hex-prompts` to transport multi-line text as one record, and decodes it before tokenization. The reference retains empty callbacks. The [comparison](../tests/prompt_reference.py) verifies their exact positions and excludes only entries with zero selected ranks when comparing against Convoy's actual dispatches.

To reproduce the previous behavior, use a separate build with only the line assigning `batch.logits=no_outputs.data()` on intermediate chunks removed from `native/engine.cpp`. Run `python3 tests/prefill.py --legacy` there. The test requires all extra ranks to occur at the independently observed empty rows. It will reject an unmodified current build in legacy mode. The two recorded runs share a Blood executable and reference executable. Only the native library changed.

## Chat templates and independent decoding

The [template test](../tests/templates.py) uses the actual ChatML metadata in Cues and two disposable variants containing minimal markers for the pinned library's Mistral v1 and Llama 3 renderers. Their weights are unchanged. The test independently formats each message history, compares every selected expert and generated token, then checks streaming and non-streaming output through both HTTP endpoints. It also rejects unsupported or absent templates when explicitly requested, rejects embedded NUL content in model-rendered messages and checks raw generation independently of template selection.

The [record](../results/prefill/templates.json) covers 30 inputs, 8,132 selected ranks, 115 generated IDs and 60 HTTP answers. This verifies the formatting path on a small byte vocabulary. It does not evaluate a pretrained Mistral or Llama checkpoint. The model-template option calls llama.cpp's [built-in template recognizer](https://github.com/ggml-org/llama.cpp/wiki/Templates-supported-by-llama_chat_apply_template) and [pinned renderer](https://github.com/ggml-org/llama.cpp/blob/aa16847d7c49c1094d076dc8e1cdd2413b485a98/src/llama-chat.cpp). Its pattern match cannot guarantee the semantics of an arbitrary Jinja template.
