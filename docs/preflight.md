# Check the budget before loading a model

Run the inspector with the same options you intend to serve. This example limits expert buffers to 512 MiB and the estimated key/value (KV) payload across four lanes to 2 GiB. Choose limits appropriate for the other work on the host.

```sh
./convoy inspect --model /path/to/model.gguf --lanes 4 --ctx 2048 \
  --slots 8 --cache-mib 512 --kv-mib 2048 --read-span 4
```

The command opens a trusted local file, parses GGUF metadata and checks that every declared tensor is within the file and does not overlap another tensor. It separately validates expert shapes and supported row types. It allocates no inference contexts or expert buffers, loads no tensor payloads for computation, starts no listener and writes no model copy. It does allocate the metadata parser and may cause filesystem readahead. The result is one JSON object on standard output.

| Exit | Meaning |
| ---: | --- |
| 0 | The checked limits pass. Inspect `kv_known` if the KV limit is unset. |
| 2 | Invalid command, unsupported or unreadable metadata, or an I/O error. Diagnostics go to standard error. |
| 3 | A budget is insufficient, a KV cap cannot be checked or the explicitly requested model template is unavailable. See `problem` in the JSON. |

`engine` and `serve` perform the same checks before loading the model or opening a listener. On failure they log the problem and exit 2. On success they load through the same open file descriptor. Replacing the path between inspection and loading in that process does not switch checkpoints. A separate later invocation repeats all checks.

## Read the result

| Field | Interpretation |
| --- | --- |
| `file_bytes`, `expert_bytes`, `other_file_bytes` | GGUF file length, total routed gate/up/down tensor bytes and remainder. The remainder includes alignment and metadata. |
| `f32_neon_available`, `f32_neon` | Build support and the requested state of the [optional Apple Silicon kernel](neon.md). Unsupported builds reject an explicit request before loading weights. Matrix eligibility is checked during execution. |
| `slot_bytes`, `slots`, `cache_bytes` | Largest complete expert group, number of slots and allocated payload. Count is limited by `--slots`, `--cache-mib`, available groups and any combined limit. Memory-mapped reference mode uses zero slots. |
| `requested_span`, `effective_span` | Requested and maximum possible number of consecutive experts in a single read group. The effective limit also accounts for layer size, slot count and the 128 MiB transfer cap. One complete expert may exceed the transfer cap. |
| `turn_gap_limit` | Maximum owner turns between services for a continuously parked row, including the optional urgency threshold. Time spent inside a turn can vary. |
| `context`, `padded_context`, `lanes` | Requested and allocated token positions per private context, then the number of contexts. |
| `kv_known`, `kv_bytes_per_token`, `kv_estimate_bytes` | Whether scalar metadata supports an estimate, the estimated per-position payload and the sum across all lanes after padding. A zero estimate with `kv_known:false` means unknown. |
| `cache_limit_bytes`, `kv_limit_bytes` | Configured byte ceilings. A zero KV ceiling indicates that the optional check is disabled. |
| `payload_limit_bytes`, `minimum_payload_bytes`, `estimated_payload_bytes` | Optional combined ceiling, cost with one slot (zero in reference mode) and cost with the selected slot count. See below for unavailable values. |
| `max_lanes_at_context`, `max_context_at_lanes` | Largest lane count at the current context and largest context at the current lane count allowed by the payload and KV caps with the minimum slot allocation. |
| `chat_template`, `model_template_present`, `model_template_supported` | The selected policy, whether the file has a nonempty template string, and whether llama.cpp can render a small probe with it. |
| `within_limits`, `problem` | Whether the requested checks pass and an explanation for any failure. |

For the supported conventional attention shapes, the [pinned runtime](https://github.com/ggml-org/llama.cpp/blob/aa16847d7c49c1094d076dc8e1cdd2413b485a98/src/llama-context.cpp) rounds each context up to a multiple of 256. With default 16-bit keys and values, multiply two bytes by the layer count, KV head count, sum of key and value head dimensions, padded context and number of lanes. Missing optional scalar dimensions use the pinned [model defaults](https://github.com/ggml-org/llama.cpp/blob/aa16847d7c49c1094d076dc8e1cdd2413b485a98/src/llama-model.cpp). Unsupported dimensions leave the estimate unknown. An explicit `--kv-mib` or `--payload-mib` refuses that case.

**This check cannot guarantee that a machine has enough memory.** Keep headroom for dense weights, metadata, graph workspaces, threads, activations, tokenizer and OS memory. The metadata pass cannot verify numerical payload contents or the exact semantics of a recognized chat format. Stop if memory pressure is high. Avoid creating a new checkpoint to test capacity on a machine short on disk.

## Fit slots to the remaining budget

Use `--payload-mib` to set a combined ceiling on three quantities. In offload mode, reserve the non-expert file bytes once, including metadata and padding, and the estimated private KV bytes for all lanes. The remaining space can hold only complete expert slots, sized for the largest group. The ordinary cache and slot limits still apply. In `--mode llama` reserve the entire mapped file plus KV and no expert slots. This accounts for the file once even if only part is resident.

The planner keeps every requested lane and context, reducing only the slot count and effective span. It rejects an offload request when even one expert does not fit. The minimum includes this one slot. A zero estimate means that KV is unknown or no offload slot fits. If the combined cap is omitted, it has no effect on allocation.

Use the two suggested ceilings independently. For example, if a chosen context is important, keep it and set the lane count at or below `max_lanes_at_context`. Reinspect the exact options before starting. The suggestions obey the CLI maxima of 16 lanes and 131,072 context positions. They return zero when neither cap is set, a required dimension is unknown, the requested cache cannot hold one expert, or there is no fit for that axis. They make no recommendation about model training length, speed or system headroom.

The combined ceiling governs estimated payload. Process RSS can exceed it. Shared file caches, tensor copies, temporary allocations and other processes can also require substantial memory. Leave a separate reserve for them.

### Small reproducible check

```sh
./convoy inspect --model examples/cues.gguf --ctx 128 --lanes 4 \
  --slots 64 --cache-mib 1 --kv-mib 1 --read-span 16
python3 tests/preflight.py
```

The Cues model contains 24 expert groups of 49,152 bytes. The budget admits 21 slots, which is 1,032,192 bytes. Eight experts per layer limit the requested span of 16 to eight. Four rounded contexts require an estimated 786,432 KV bytes. Increasing the requested context to 257 doubles that estimate and trips the 1 MiB KV limit. The [test](../tests/preflight.py) cross-checks the planned cache against live engine counters and checks refusal before startup. The [capacity study](capacity.md) is a separate, previously recorded run.

For the same file, `./convoy inspect --model examples/cues.gguf --ctx 128 --lanes 2 --slots 64 --payload-mib 1 --read-span 16` reserves 345,760 bytes of non-expert data and 393,216 bytes for KV. That leaves room for six complete slots and a span of six. A fourth lane at that same context would exceed the combined budget even with a single slot. The planner reports three lanes as the maximum at this context.
