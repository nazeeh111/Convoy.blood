# Check sharing on a local GGUF

This optional command answers two questions about a particular run. Did requests with different generated prefixes use one fresh load? Did the concurrent schedules preserve the tokens and ordered routes of a serial offloaded run?

Build Convoy and inspect the model first. Supply a trusted, supported GGUF. The probe needs Python 3.11+ and the built runtime. It does not require a second copy of the weights, a resident baseline, a model registry or a network listener.

```sh
./convoy inspect --model /path/to/model.gguf --lanes 4 --ctx 256 \
  --slots 4 --cache-mib 256 --kv-mib 256
python3 -B -E -S bench/probe.py --model /path/to/model.gguf --agents 4
```

By default the probe takes the first four unrelated [public sample prompts](../bench/capacity.py) and asks for up to eight generated tokens each. Use `--agents` from 2 to 16 and `--predict` from 1 to 64. With a one-token limit the model never has to decode its previous answer, so no shared decoder load should appear.

## Three passes

The [driver](../bench/probe.py) runs three fresh local processes on the same immutable file. The first uses a single offload lane with private conversations and greedy decoding. The second interleaves the same requests across the requested lanes. The third uses joint dispatch. Each pass has the same slot and context limits, synchronous expert computation and zero intentional grace. There is no prompt cache. The model is loaded anew on each pass. Running all three on a large file can require substantial time and read traffic.

The serial reference uses Convoy's own offloader and graph. It isolates the effect of concurrency. A bug common to all three executions could survive this check. The [separate stock llama.cpp audit](sharing.md) and [model coverage checks](model-coverage.md) provide an independent reference for the published fixtures.

The probe compares every answer, stop reason, token ID, layer position, router rank and prompt length. The [read verifier](../bench/read_audit.py) accounts for splits across prefill chunks and checks each reported consumer against the original selected expert. A prefix must disagree at an existing position to count as diverged. Different lengths alone are insufficient. A selected expert can have a different rank and generation step for each consumer.

## Reading the JSON

| Field | Meaning |
| --- | --- |
| `same_tokens_and_routes` | Both concurrent passes matched every serial observation. A mismatch stops the command with an error. |
| `sharing_after_divergence` | True only if at least one newly loaded expert served two already-diverged decoders. False is a valid result. |
| `convoy.shared`, `convoy.diverged` | Shared fresh loads and the subset with a diverged pair. Hits and prefill-only matches are excluded. |
| `convoy.different_ranks`, `convoy.different_steps` | Counts of shared loads with a diverged pair at different ranks or generated steps. The sets can overlap. |
| `eliminated_dispatches`, `fewer_hits`, `saved_loads` | Interleaved minus shared counts. Subtract the second from the first to get the third. Negative saved loads means the shared pass read more expert groups. |
| `fetches`, `read_batches`, `pread_calls` | Logical expert groups, batches of consecutive groups and submitted positional calls. These counters cannot tell whether the SSD supplied the bytes. |
| `max_turn_gap`, `turn_gap_limit` | Largest observed gap and the policy bound, measured in owner turns. |

For the sharing pass only, `--read-span 4` adds eviction service and consecutive reads, `--sweep-turns 32` changes owner order, and `--f32-neon` uses eligible F32 tiles on Apple Silicon. Leave them off for a single-change comparison. Arrival timing varies. Instrumented replay is for checking behavior. Use the [matched benchmark](benchmark.md) for performance.

## Local inputs and budgets

Use `--workload stdin` to pass exactly one JSON object per lane. Only a raw text prompt is accepted. Each line is limited to 8,192 bytes. The following example uses public inputs.

```sh
printf '%s\n' '{"prompt":"France:"}' '{"prompt":"NaCl:"}' | \
  python3 -B -E -S bench/probe.py --model examples/cues.gguf --agents 2 --workload stdin
```

Use a local pipe or protected input file for private text. Avoid putting sensitive prompts on a shell command line. The probe uses in-memory pipes, writes no request log and emits only aggregate counters and status. The child processes and verifier handle raw inputs, completions and routes in memory. The output can still reveal lengths, throughput-related counts and routing overlap. Keep personal results local.

The default expert-cache and KV caps are each 256 MiB. They exclude dense model pages, graph scratch and audit data. The probe bounds the possible number of rank positions per pass by agents times context times layers times top-k. The default ceiling is 2,097,152 ranks. Reduce context or concurrency before increasing `--max-ranks`. A macOS free-memory check runs before each pass. Neither a preflight calculation nor a check between passes guarantees that a running process cannot run out of memory.

## Small verified example

```sh
make probe
python3 -B -E -S bench/probe.py --model examples/cues.gguf --workload cues \
  --agents 16 --read-span 4 --sweep-turns 32 --f32-neon
python3 -B -E -S tests/probe.py --live
```

The [second command's recorded output](../results/sharing/probe.json) matched 818 ranks and 69 generated IDs per pass. Of 80 shared decoder loads, 77 served a diverged pair, 47 served a diverged pair with different ranks and 49 served a diverged pair at different steps. The interleaved pass loaded 316 experts and the combined configuration loaded 268. These three optional changes were enabled together. The live tests also check a one-token negative control, a one-position prefill chunk, malformed rows and withheld input text on success and failure.
