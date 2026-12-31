# Does the prompt change the scheduling decision?

One read can serve 20 positions of one prompt without helping a second request. A read can also serve a prompt in one lane and a decoder in another. This experiment counts the distinct requests per fresh load while checking every destination.

**The earlier decoder result does not carry over to request starts.** Immediate grouping won [seven of 36 decoder comparisons](../results/trace/ready/READY.md) by finishing sooner with no worse maximum. With the prompt and first four decoder inputs it took longer than the fastest fixed setting in all eight new comparisons. On Granite under a high cost per expert, the longest prompt took **65.26% longer** and the slowest whole request **34.26% longer** than their respective fixed winners. The two experiments use different cohorts and horizons, so we cannot attribute the difference to the prompt alone.

[All comparisons](../results/trace/prompts/COMPARISON.md) · [Policy totals](../results/trace/prompts/summary.csv) · [Fixed winners](../results/trace/prompts/effects.csv) · [Try your own routes](selections.md)

## What ran

The [reader](../bench/trace_inputs.py) checks the two [original input hashes](../results/trace/sources.json) before interpreting any content. OLMoE uses the phase and request arrays emitted by the [upstream logger](https://github.com/yodablocks/moe-expert-locality/blob/f5e051748a6c5d60f72d6ebc33695b3ce88e8e53/hybridsim/trace_logger.py#L81-L106). The [earlier CPU replay](research.md#replay-before-native-expert-execution) used decoder suffixes. This experiment restores phase-zero positions and keeps the same request order, interleaving code, math, chat and code. Granite uses only the first repetition, in sorted file order, with the [recorded phase, position and layer](https://github.com/dutch1710/moe-cache-lab/blob/33c4a17374c381b271c17f7f1ad92eaeb50708cc/TRACE_FORMAT.md).

| Input | Requests | Prompt lengths | Prompt positions | Decoder positions | Routed layers | Ranks per layer | Selected ranks |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| OLMoE | 36 | 13–34 | 724 | 4,343 | 16 | 8 of 64 | 648,576 |
| Granite | 12 | 9–20 | 162 | 192 | 24 | 8 of 32 | 67,968 |

One prompt callback per routed layer includes all recorded positions in token order. This includes the last layer. Convoy's own GGUF graphs can request logits only at the end, so their last callback can be shorter. A separate [audit replay](route-lab.md#include-the-prompt) keeps that exact shape. Each subsequent decoder input advances one position through every layer.

The Blood executable uses a [test host](../bench/trace_host.cpp) in an isolated directory. It checks request, graph, token and rank destinations against the route arrays. An independent [CPU model](../bench/policy_model.py) predicts every read, wait, assignment, dispatch and completed row. The [test](../tests/prompt_replay.py) requires the ordered byte streams to match and separately reconstructs the task times. An input hash binds the route packet independent of price. An event hash binds the resulting schedule. No prompt text, generated text, token IDs or raw routes go into the receipts.

These are recorded routes from pretrained models. The replay uses no weights. It cannot establish greedy token parity, different generated prefixes, native GGUF support for Granite, measured speed, memory use or SSD activity. The [live checks](adaptive.md#what-ran-on-the-release-build) address those separate questions where possible.

## Three sweeps

* [Whole](../results/trace/prompts/whole.json) covers all 716,544 destinations under immediate grouping with the cost-per-read clock. The first two OLMoE waves have 16 requests each. The last has four requests and 12 vacant lanes. Granite uses 12 lanes.
* [Starts](../results/trace/prompts/starts.json) tests the entire prompt and the **first four** decoder inputs that the earlier suffix test deliberately omitted. Each of four prices runs 16 fixed controls, ordinary stall feedback and immediate grouping. OLMoE spans all three waves and Granite uses one. There are 151,424 destinations per policy and price across both models.
* [Levels](../results/trace/prompts/levels.json) runs every nonempty prefix of the first wave up to 16 OLMoE and 12 Granite tasks. Each uses three policies and the cost-per-read clock. The six repeated maximum-concurrency runs must match starts exactly. Adding a request changes both the amount of work and the opportunity for reuse.

The clock assigns 5 μs per rank. Arrivals follow the same stagger in each arm. The [simulator](../bench/policy_model.py) supplies deterministic delays between graph rows. These costs omit scheduler CPU time and operating system interference. Each wave begins with eight empty slots. In the warm condition each transfer costs 0.4 μs plus 0.4 μs per expert. In the other conditions the second and fourth fifths of completed ranks cost more. Startup charges 300 μs plus 8 μs per expert. Payload charges 8 μs plus 300 μs per expert. Rotating uses the startup price on one matrix at a time. Progress at the start of a transfer determines its price, so a transfer can cross a boundary. Only the host sets the prices. The scheduler sees stalls, eligible work and queue ages.

The time columns in both CSVs are **synthetic nanoseconds**. Elapsed time sums full waves. Each request latency runs from its own arrival to completion. The nearest-rank p95 includes every nonempty lane once. At 12 requests p95 equals the maximum. Last prompt ends when the final prompt rank finishes. It excludes sampling and transmission. A batch transfers a contiguous range of one or more selected experts. Loads count expert keys in those ranges. Cache hits are separate. A mixed load may also have two prompt consumers or two decoders. Adding overlapping categories would count some reads twice.

## Reproduce

Python 3.11 or newer suffices to check the published summaries.

```sh
python3 -B -E -S tests/recorded_routes.py
python3 -B -E -S bench/routed_report.py results/trace/prompts --check
```

For independent input verification use the pinned archives in `.local/traces`. To acquire them explicitly, run `python3 -B bench/replay.py --cache .local/traces` with NumPy installed. The compressed inputs are about 8 MB together. The [second reader](../tests/trace_sources.py) uses NumPy for the OLMoE check. The other commands need no Python packages. The collector uses a normal [Convoy build](../README.md#run-the-server) and a C++17 compiler. It never downloads a trace or model.

```sh
python3 -B tests/trace_sources.py --routes .local/traces
python3 -B -E -S bench/routed_report.py results/trace/prompts --check --routes .local/traces
out=build/runs/my-prompt-check
mkdir -p "$out"
for suite in whole levels starts
do
    python3 -B -E -S bench/routed_work.py --suite "$suite" --out "$out/$suite.json" || break
done
python3 -B -E -S bench/routed_report.py "$out" --routes .local/traces --current
```

Start in a new output directory. If interrupted, rerun just the unfinished suite with the same output path. The loader checks the complete journal prefix, binary, source hashes and input fingerprints before appending. Compare the trial arrays across builds. Binary hashes can differ even when all events are identical. The optional `--current` check also requires identical driver sources.
