# Which graphs and expert formats have actually run?

Convoy uses the GGUF architecture to build the original llama.cpp attention and routing graph. A Blood scheduler executes only the selected expert ranks. Three architectures pass the loader's initial check. Each still requires compatible tensors, metadata, tokenizer and routing.

| Architecture key | Shapes exercised here | Evidence limits |
| --- | --- | --- |
| `qwen3moe` | The trained Cues model, small derived files with 1 or 2 KV heads, up to 16 selected experts, and a generated 224-expert capacity checkpoint | The 36.23 GB model is a storage stress test. No public pretrained Qwen3MoE quality benchmark. |
| `llama` | Small Mixtral-style graphs with separate gate, up and down tensors and grouped-query attention | Synthetic graph coverage. No claim for a pretrained Mixtral checkpoint or dense Llama. |
| `olmoe` | Small graphs with query and key normalization over the full projection and softmax routing | Synthetic graph coverage. The separate OLMoE route study uses a real upstream trace. |

For a specific candidate file, run [the metadata and memory check](preflight.md) first. Use trusted, single-file GGUFs. The model must use top-k routing and separate, unscaled, unbiased SwiGLU expert tensors in every layer. Attention, router and the original weighted rank reduction are handled by the pinned CPU graph. A fused gate/up tensor, a split checkpoint, a different activation, per-expert bias or unsupported quantization may be rejected. Passing inspection is necessary but cannot establish model quality, template suitability or peak memory usage.

The storage type applies to individual routed matrices. A file marketed under a model-level quantization name can contain several tensor types. The test below checks each file against a separate single-sequence reference on **that same file**. Quantizing or changing attention can change outputs and selected IDs.

## Independent graph checks

[The generator and driver](../tests/architectures.py) adapt the trained Cues tensors for controlled shape and precision checks. Keep the tokenizer and build the attention tensors required by each architecture. Extend or crop dimensions with deterministic index selection and perturb extended matrix entries to avoid creating identical router rows. Use the pinned GGML block quantizer for the expert matrices. These derivatives are synthetic and have no accuracy score. Each uses its own temporary directory and a four MiB upper bound. The largest tested file was 3,538,272 bytes.

The [receipt](../results/graphs/cases.json) and [reference routes](../results/graphs/cases.routes.jsonl) include all 15 variants. Every check uses the same 16 prompts, including eight cues, multilingual text, novel inputs and a 64-token prefill. The top-16 case reaches 1,024 selected ranks in a single lane at one layer. An independent stock llama.cpp callback records each rank, layer and output ID. A one-lane synchronous Convoy run with one slot and a 16-lane pipelined run with four tensor-plane slots and a 32-turn urgency threshold must reproduce the same observations. The HTTP check also tests family discovery and two real raw generation streams on each variant.

| GGUF graph | Expert storage | Hidden width | FFN width | Selected / available | Ordered ranks | Accepted IDs |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Llama | F32 | 64 | 64 | 2 / 8 | 1,536 | 30 |
| OLMoE | F32 | 64 | 64 | 2 / 8 | 1,680 | 55 |
| Qwen3MoE | F32 | 64 | 64 | 2 / 8 | 1,626 | 46 |
| Llama | F16 | 64 | 96 | 1 / 8 | 771 | 31 |
| OLMoE | BF16 | 64 | 96 | 4 / 8 | 3,336 | 53 |
| Llama | Q4_0 | 64 | 128 | 2 / 8 | 1,542 | 31 |
| Qwen3MoE | Q4_1 | 64 | 96 | 4 / 8 | 3,312 | 51 |
| Llama | Q5_0 | 64 | 96 | 4 / 8 | 3,072 | 30 |
| OLMoE | Q5_1 | 64 | 128 | 8 / 8 | 6,696 | 54 |
| Qwen3MoE | Q8_0 | 64 | 32 | 16 / 16 | 12,432 | 33 |
| Qwen3MoE | Q2_K | 256 | 256 | 2 / 4 | 802 | 28 |
| Llama | Q3_K | 256 | 256 | 2 / 4 | 898 | 55 |
| OLMoE | Q4_K | 256 | 256 | 2 / 4 | 902 | 59 |
| Qwen3MoE | Q5_K | 256 | 256 | 2 / 4 | 826 | 36 |
| Llama | Q6_K | 256 | 256 | 2 / 4 | 894 | 52 |

Both Convoy configurations matched all **40,325 ordered expert selections and 644 accepted IDs**. The reference includes prefill and decode selections. End-of-generation decisions are excluded from accepted IDs. Each parallel case had at least one grouped transfer and one shared miss involving multiple decoding requests. The 30 streaming checks all completed with the expected text and token count. No equality of intermediate floating-point values is asserted.

The [adaptive audit](../results/graphs/adaptive.json) repeated these same 15 graphs and 30 HTTP streams with the feedback policy enabled. Every configuration matched the existing reference file. The adaptive controller is free to stay at a single key on warm data. Run `python3 tests/architectures.py --adaptive-reads` to exercise this path. These runs used the first adaptive build. The [subsequent 1–16 lane audit](adaptive.md#what-ran-on-the-release-build) used the revised wait-budget check.

## Reproduce

Run the stored evidence check with Python 3.11+ and no model files.

```sh
python3 tests/graph_evidence.py
```

For live tests, build the project, [Cues](../README.md#small-reproducible-example) and the [stock baseline](benchmark.md). The generator uses NumPy and the pinned GGUF package. On the tested Apple Silicon build it loads the GGML quantizer from the same native library as Convoy. A platform with hidden GGML symbols needs an equivalent exported quantizer.

```sh
make graphs
python3 tests/architectures.py --out build/runs/new-shapes/cases.json
```

The second command additionally saves new reference rows under the ignored build tree. Existing evidence is never overwritten. The script processes one file at a time. Token and routing decisions may vary on other hardware or kernel versions. Compare only against the independent evaluator on the same build.

For a Cues-independent large storage result see [the capacity record](capacity.md). For actual OLMoE and Granite decode routes with no local model execution see [the replay protocol](research.md).
