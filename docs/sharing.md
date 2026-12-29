# Which conversations used the same read?

For a three-pass check on your own GGUF, see [the local probe](probe.md). This page covers the independent reference for the Cues fixture.

![One fresh expert load and seven different generated prefixes](../results/sharing/load75.svg)

Load 75 is one of the three expert groups delivered in batch 25 of the [recorded run](../results/sharing/reads.json). Seven requests needed the same layer and expert. The request for `stone:` had already generated `roc` and needed its first choice. The request for `HTTPS:` had generated `TL` and needed its second choice. The server used each request's own hidden state and wrote the two contributions to their respective rank positions.

A **load** here is one newly fetched gate/up/down group. A **batch** may fetch several consecutive groups with three positional reads, or more if interrupted or short. Cache hits are excluded. A load may have more than one decoding consumer even though the input activations, selected rank, probabilities and eventual output differ. None of these counts identifies physical SSD operations.

## Evidence from 32 distinct prompts

All three trials used 16 lanes, four 48 KiB slots and the same fixed order of all 32 Cues prompts. Each produced 129 accepted tokens and 1,582 expert outputs, including prefill. A single-sequence llama.cpp callback captured the ordered selections and generated IDs separately for comparison. The audit verifies the full sequence against [the earlier reference fingerprint](../results/paired/parity.json). This run checks correctness and participation. It includes instrumentation and is excluded from throughput measurements.

| Observation | Interleaved | Same-key sharing | Grouped reads |
| --- | ---: | ---: | ---: |
| Fresh expert loads, including prefill | 716 | 430 | 324 |
| Read batches | 716 | 430 | 122 |
| Positional read calls | 2,148 | 1,290 | 366 |
| Loads used by at least one decoder | 554 | 378 | 285 |
| Loads used by two or more decoders | 0 | 215 | 190 |
| With at least one already-diverged pair | 0 | 213 | 189 |
| With a diverged pair at different expert ranks | 0 | 136 | 114 |
| With a diverged pair at different decode steps | 0 | 131 | 115 |
| Additional decoding consumers on fresh loads | 0 | 374 | 475 |

The last row sums the number of decoding consumers beyond the first on each shared fresh load. More consumers can fit into fewer shared loads. It does not say how many physical reads would have occurred under another policy. The rank and step categories can overlap.

## Check the record without a model

```sh
python3 tests/sharing.py --check results/sharing/reads.json
python3 bench/witness.py results/sharing/reads.json --fetch 75 --out results/sharing/load75.svg
```

The [verifier](../tests/sharing.py) checks the independent route fingerprint, joins each shared load to its consumers and checks their individual positions. It also tests that changing an expert, swapping a rank, duplicating a destination, dropping a load, reusing a load ID or counting prefill as decoding causes rejection.

* The [Blood scheduler](../src/schedule.blood) records a load only when its weights were fetched in this turn and at least two decoding lanes receive the resulting computation. The [range path](../src/extents.blood) also records the expert's position within its completed range through the assigned fetch number. The native operation checks the selected expert ID against the still-suspended GGML graph before computing each job.
* Each reader tuple is `[prompt index, accepted token count, rank]`. Indices and ranks start at zero. Prompt indices follow [the pinned order](../results/paired/parity.json). A positive accepted count means the lane has already left prefill. For Cues each prompt fits one microbatch and the graph has three layers. After s accepted tokens, layer l has row index `3 × s + l` in that request's reference trace. The verifier checks the expert at the original rank of that row.
* A pair has diverged only when the two **already accepted** sequences differ at a position present in both. Different lengths alone are insufficient. The verifier never uses a future output to decide whether a pair had already diverged.
* The proof is conditional on the engine's event instrumentation. The independent trace checks routes and IDs. It cannot attest to kernel execution, cache misses or physical device transfers by itself.

## Capture another run

Build the server, Cues and the independent baseline as in [the protocol](benchmark.md). Use a fresh path.

```sh
python3 tests/sharing.py --out build/runs/shared-reads.json
```

The captured membership and fetch numbers depend on arrival order. Select a load from the new run before drawing it. The figure above uses the only load in this particular grouped trial with at least seven decoders, at least two accepted tokens each, more than one rank, more than one decode position and a multi-expert batch.

`engine --audit` adds these per-request records to the final JSON for offline inspection. Keep audits private for real prompts. An audit can reveal generated text through token IDs. The example publishes only the authored Cues workload. The HTTP server refuses audit mode and exposes aggregate counters alone.
