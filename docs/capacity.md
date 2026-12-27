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

## Optional reproduction on a dedicated host

Ordinary setup, the example, the server and the replay never invoke this conversion. Use a scratch volume and a trusted operator-supplied Qwen3 0.6B Q4_K_M GGUF with SHA-256 `7f4030143c1c477224c5434f8272c662a8b042079a0a584f0a27a1684fe2e1fa`. Use the pinned llama.cpp Python GGUF library and NumPy 2.5.5. The example below is a template. Specify an explicit storage budget only on a host chosen for the experiment.

```sh
python3 tools/upcycle.py "$INPUT" "$OUTPUT" --experts 224 --max-output-mib "$BUDGET_MIB"
./convoy engine --model "$OUTPUT" --lanes 2 --ctx 256 --batch 16 \
    --slots 8 --uncached --timeout-ms 1800000 --audit < results/capacity/requests.jsonl
python3 tests/parity.py --model "$OUTPUT" --quant --out build/runs/quant-audit.json
```

The 224-expert case requires an explicit budget of at least 34,688 MiB, plus 12 GiB free reserve. A second digest and byte count are recorded alongside the output. The converter checks remaining space as it runs and refuses pre-existing outputs, receipts and partials. A forced process termination can leave a partial. Verify ownership and open readers before removing anything. Never truncate an active mapping.

For a larger comparison the [capacity harness](../bench/capacity.py) runs the selected baselines with the same file. It requires `--large-machine` above 1 GiB. Its default output belongs in `build/runs/capacity`. The memory-mapped reference and the full-load baselines can cause high memory pressure even if their own process RSS looks low. Use a dedicated host with enforced resource limits and record failed cells. A task is successful only when the returned suffix matches the independent reference.
