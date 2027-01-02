# Convoy.blood

**One expert read can advance several unrelated conversations.** Convoy is an experimental local inference server for sparse GGUF models whose expert weights exceed RAM. A Blood scheduler collects real router decisions, fetches only selected experts and computes every matching request’s pending work while those weights are resident.

[Run the server](#run-the-server) · [Check your own model](docs/adaptive.md) · [Verify offline](#verify-the-results-offline) · [Ollama compatibility](docs/compatibility.md) · [CPU replay](docs/research.md) · [Measurements](#what-the-runs-show) · [Reproduce](docs/benchmark.md) · [Code license](LICENSE)

## Try the scheduler with no weights

```sh
./convoy replay
```

With Python 3.11 or newer, this runs [85 scheduling and cost combinations](docs/route-lab.md) on public decoder routes. No build or download is needed. The result identifies the fixed setting with the smallest worst penalty across total time and the slowest request. These are synthetic clocks. The [compiled test](results/trace/ordered/FEEDBACK.md) matched all 23,840,281 predicted events across 612 runs. Ordinary feedback beat the fastest fixed choice without losing on the worst request in one of 36 comparisons. [Immediate grouping](results/trace/ready/READY.md) did so in seven, including three gains of just 0.03%.

**Bring your own routes.** [`./convoy replay --selections FILE --include-prefill --plan`](docs/selections.md) accepts just the expert IDs selected by any compatible top-k router. No prompts, token IDs or model access are needed. Drop `--plan` to compare schedules. In [376 compiled runs on pretrained OLMoE and Granite routes](docs/prompt-traces.md), immediate grouping lost to the fastest fixed setting in all eight comparisons that included the prompt and the first four decoder inputs.

### Find out when waiting for a better match cannot pay

```sh
./convoy frontier
```

This [offline test](docs/frontier.md) takes 16 recorded OLMoE decoder requests. With eight expert slots, the best cache schedule that keeps rows aligned needs 24,303 logical loads. Let some requests run up to three graph rows ahead and **at most 59 more loads can be saved**, even knowing every future choice. A 5% reduction would require at least 14 rows of lead. It would also require exceeding three at 33 or more row positions. These limits say nothing about elapsed time.

On your own model, use `./convoy doctor --model "$MODEL" --frontier`. It follows [each dispatch back to the original ranks](results/trace/frontier/README.md) and separates the effects of cache replacement, loading groups together and order of service. It reuses the parity run. The report contains no prompts or generated tokens.

### Keep requests close without adding a barrier

```sh
./convoy replay --progress-order --ready-groups --include-prefill
```

[Progress order](docs/progress.md) gives the next free turn to an eligible request with fewer revealed graph rows. It preserves the original lane deadlines. In [four full pretrained route replays](results/trace/frontier/PROGRESS.md), peak lead fell from **45, 68, 66 and 51 rows** to **2, 2, 3 and 2**. Logical loads fell from 385,783 to 325,664. No new deliberate wait was added. A fixed policy with the same priority finished slightly sooner on both synthetic model totals. Adaptive progress also lost a [two-lane live check](docs/progress.md#a-live-loss-on-cues). This option is experimental.

### Find the smallest cache that avoids a reload

```sh
./convoy map --out budget.html
```

Open the page locally and move from 82 slots to 83. For the two recorded requests from the [36.23 GB capacity test](docs/capacity.md), every ordering at 82 slots has to discard a key it will need again. At 83, an offline schedule finishes both. These 83 slots hold **484.4 MiB of expert weights**. The schedule needs a lead of only three completed graph rows. The limit excludes other model memory and permits delays that live serving must bound.

![Two request progress maps show all 57 exits blocked at 82 slots and a complete path at 83.](results/trace/limits/threshold.svg)

Use [`./convoy map --selections FILE --pair 1 2`](docs/residency.md) with your own routes. For the [remaining load savings](docs/load-limits.md) under a smaller budget, run `./convoy replay --example capacity --include-prefill --bounds`. With four slots the optimum is between 437 and 443 logical loads.

### Find the decision that slowed a request

```sh
./convoy replay --ready-groups --explain
```

The [decision analysis](docs/decision.md) isolates one costly choice, reruns just that change, and shows which other requests got slower. On the sample, taking one expert instead of three at the first choice in wave two saves **0.294 simulated ms** overall. Five requests finish later. The largest delay is **1.827 ms**.

Add [`--include-prefill`](docs/route-lab.md#include-the-prompt) to keep prompt work, including repeated selections across tokens. On the language sample, including the prompt changes the fixed candidate from cyclic order at width four to deadline order at width three. Try `--example capacity` to replay selections from the [36.23 GB stress test](docs/capacity.md) without the file. Use `--audit-log FILE --experts N` with a saved Convoy engine audit. Both work offline.

To find the real requests a faster average can hide, run [`./convoy report --explain`](docs/task-delays.md). It checks paired measurements from the same service runs. In the 16-lane HTTP sample, just three task IDs expose a delay of at least **405.64 ms** for every fixed policy against some fixed rival. The adaptive policy's worst delay was **596.45 ms**. Keep the whole workload together when repeating the test.

## Check a model in one command

After the [build](#run-the-server), run `./convoy doctor --model /path/to/model.gguf`. It checks the fit, compares greedy output and tests live Ollama streams without opening a port. It also counts fresh expert reads that served decoders **after their answers diverged**. Add `--plan` for metadata only. Add `--replay` to compare schedules on those same routes without another pass over the weights. Build the [stock reference](docs/benchmark.md) to check every rank against independent llama.cpp.

The [cache analysis](docs/cache-bound.md) puts a lower bound on the logical loads for your actual routes. Add `--fit` to check whether the selected weights can stay resident. If they cannot, Convoy tests the largest useful cache allowed by your budget. The check respects the existing byte limits. It never resizes a running server.

With the same requests aligned by graph row, Convoy also computes the [exact minimum number of loads](docs/wave-optimum.md) and verifies a slot assignment that reaches it. Across two 16-agent OLMoE cohorts at eight slots, even perfect knowledge of future uses would remove just [0.94% of the shared LRU loads](results/trace/MANDATORY.md). Changing the order between rows is a separate opportunity.

[Deadline order](docs/service-model.md#use-the-turns-freed-by-sharing) spends the turns saved by shared work on nearby layers. A pending lane still receives service within one turn per lane. In [compiled CPU replay](results/trace/DEADLINE.md), 16 staggered OLMoE requests needed **46.0% fewer logical loads** across two cohorts, and 12 Granite requests needed **57.5% fewer**. Two- and three-lane OLMoE used more loads. These comparisons hold width, slots and the turn bound fixed. They measure recorded routes, without timing storage.

[Adaptive reads](docs/adaptive.md) are opt-in. `--adaptive-reads` widens contiguous reads during sustained stalls and stops deliberate waiting on warm work. **`--ready-groups` lets the server keep combining selected experts when a second lane is already waiting on that layer.** The fixed default stays in place. A repeatable gain on a RAM-capped pretrained model remains unproven.

```sh
./convoy replay --ready-groups
./convoy doctor --model /path/to/model.gguf --ready-groups --compare --plan
```

For a live comparison, build the [stock reference](docs/benchmark.md), remove `--plan` and add `--out trial.json`. Use [`--prompts`](docs/adaptive.md#find-the-requests-that-got-slower) to mix your own raw generation with multi-turn chats. `./convoy report trial.json --out report` creates [an interactive report](results/adaptive/ready/index.html) and [matched request times](results/adaptive/ready/pairs.csv). Open `report/index.html` locally to see which tasks slowed down under each policy. Prompts and answers stay out of the report.

The [1–16 lane audit](docs/adaptive.md#what-ran-on-the-release-build) matched 94,816 ordered expert selections, 2,576 output IDs and 512 HTTP replies on two small checkpoints. With immediate grouping, **1,860 of 2,377** fresh shared decoder reads served requests with different generated prefixes. Every run kept the original lane limit.

On a [mixed workload](docs/adaptive.md#group-work-that-is-already-waiting) with a tiny language model, all 13,824 timed replies matched. At 16 lanes, the new policy raised HTTP throughput 21.7% and cut p95 latency 50.5% against feedback alone. It still served **33,464 tasks/hour** against the fastest fixed **37,085**. Its direct engine beat the best fixed rate by 11.4%, while its slowest request took 37.7% longer than the best fixed maximum. [See all controls and caveats](results/adaptive/ready/REPORT.md).

## One load in the running engine

![Seven requests at different generated prefixes used layer two expert six with their original ranks](results/sharing/load75.svg)

In this [16-lane audit](docs/sharing.md), **189 of 190 fresh expert loads shared by decoders** served at least two requests that had already produced different tokens. Every output token and all 1,582 selected ranks matched an independent llama.cpp run. Check [the record](results/sharing/reads.json) offline with `python3 tests/sharing.py --check results/sharing/reads.json`. The sample uses Cues, the small model below.

To [check another GGUF locally](docs/probe.md), run `python3 -B -E -S bench/probe.py --model /path/to/model.gguf --agents 4`. It compares serial offloading, interleaving and shared dispatch using the same file. Only aggregate counters leave the probe. It reports a valid zero when no diverged decoder pair shared a load.

### Sixteen different answers to the same question

![One fresh expert load used by sixteen decoders with different four-digit prefixes and original router rank](results/swatch/load69.svg)

In the [Swatch test](docs/swatch.md), 16 histories supplied different pairs of colors. Every client then asked `A?`. After four generated digits, **all 16 output prefixes differed**. One load of expert 6 at layer 1 advanced every request. Fifteen had ranked it first and one had ranked it second. The color values were excluded from training and development. The model answered all 128 histories correctly. Every engine policy matched all 36,096 selections and 768 output IDs. Both streaming endpoints returned all 256 expected replies across reused connections.

The [timed replies and counters](docs/consumer-bounds.md) also establish sharing. At 16 HTTP agents, at least 2,099 of 4,608 decoder rank destinations used a fresh load alongside a peer with a different generated prefix. This lower bound uses the single-key Swatch runs, which recorded no per-request routing trace.

The instrumented audit shows why sharing by itself is insufficient. Single-key sharing loaded 1,759 experts versus 1,016 under interleaving, whose cache already had many of the needed weights. Grouping with layer ordering used 1,043. These are logical loads in traced runs. [Inspect the record](results/swatch/recall.json) or run `python3 tests/recall.py --check results/swatch/recall.json` offline.

The [timed Swatch comparison](results/swatch/performance/REPORT.md) matched all 18,432 expected replies. With 8–16 agents, grouping up to four adjacent experts raised median HTTP throughput by [20.2% versus interleaving](results/swatch/performance/effects.svg). Single-key sharing alone used **6.8% more loads** in the median HTTP comparison. At 16 agents, grouping served 58,000 tasks/hour, ahead of interleaving at 43,202 and behind Ollama at 76,913. [The hit counts](results/swatch/performance/balance.csv) explain how joint work can still cost extra reads. The machine was busy throughout this small-model test.

### Does the faster kernel help?

The [matched kernel comparison](docs/runtime-comparison.md) kept all 30,720 responses correct. At 8–16 agents, enabling NEON for grouped reads raised median HTTP throughput **10.9%** and reduced p95 **16.6%**. Direct engine throughput rose 8.7%, but p95 increased 3.0% and only 17 of 36 blocks ran faster. The kernel stays opt-in. With NEON enabled on both sides, grouped HTTP beat interleaving by a median 18.6%. It still trailed llama.cpp by 28.4% and Ollama by 34.7%.

[Engine](results/runtime/engine.csv) · [Streaming HTTP](results/runtime/server.csv) · [Every loss and gain](results/runtime/effects.svg) · [Sharing during timing](results/runtime/CONSUMERS.md)

### Open-ended continuation after divergence

A [379,520-parameter MoE trained on Shakespeare](docs/language.md) predicted 53.37% of held-out characters correctly. It reproduced zero complete 32-byte passages when generating from its own decisions. All eight [audited modes](results/language/QUALITY.md) followed the independent decoder on every token and expert rank. In the grouped run **2,464 of 2,480 shared decoder loads** served an already-diverged pair. [One load](results/language/continuations.svg) served 11 requests at nine different generation positions.

[Real speculative branches](results/language/VERIFICATION.md) explain one decision to keep a proposed optimization out of the server. At 16 agents, allowing guesses to use any already selected expert saved 11.9% of cold logical loads, but only 1.8% of read ranges, for 49.0% more rank work. A [hard work limit per request](results/language/BUDGET.md) reduced the extra computation to 8.2% with 7.4% fewer loads and 2.6% fewer ranges. These are CPU replay counts.

## Consecutive expert reads

Convoy can finish pending work on a cache entry before eviction and read consecutive selected experts together. Use `--read-span 4` with at least four slots. It reads from the original GGUF and never fills gaps with unselected experts. One expert is still the default.

In a separate four-slot study with file caching discouraged on Apple M4, grouping up to four experts improved the HTTP task rate by a median **60.6%** against the original same-key sharing policy at 8–16 agents. It cut positional read calls per token by 65.9%, process disk bytes per token by 19.6% and p95 by 40.7%. It won 34 of 36 paired HTTP trials in that range. These comparisons use Cues. They measure the effect of the scheduling and loader changes within Convoy.

There is a trade-off. With ordinary file caching, the engine lost 15.3% in the median of the two higher-concurrency points tested. These short runs do not establish a benefit on a pretrained model. [Experiment design](docs/range-experiment.md) · [Disk results](results/ranges/disk/REPORT.md) · [Cached results](results/ranges/cache/REPORT.md) · [Correctness](results/ranges/parity.json)

### Reduce read amplification

Add `--cache-layout planes` to put adjacent tensor slices together in the same memory budget. In an [uninterrupted repeat](results/layout/confirm/REPORT.md) at 8–16 agents this reduced process disk bytes per unit of expert payload by 26.4% in the engine and 27.6% over HTTP. Each scope won 18 of 36 timing pairs. [The layout study](docs/cache-layout.md) explains the fallback for incompatible layers and why it remains opt-in.

### When requests reach different layers

`--sweep-turns 32` prioritizes ready work near the current layer. An age limit protects requests that would be passed over. It cut expert loads by 51.1% on [16 staggered OLMoE traces](results/trace/SWEEP.md) and increased them by 6.3% at four agents. The replay uses modeled delays. In [live Cues runs](results/orders/disk/REPORT.md), the engine loaded 12.9% fewer experts over 8–16 agents but ran 5.0% slower. [The full experiment](docs/sweep.md) explains why cyclic service remains the default.

How much can timing buy once requests already line up? With two requests and no cache retention, allowing one position of separation saved at most **2.17% on OLMoE and 2.25% on Granite** beyond aligned sharing. The [exact offline calculation](docs/meeting-bound.md) knows both future routes. Counting each key in isolation suggested 5.10% and 7.93%. At higher concurrency the [bounds](results/trace/MEETINGS.md) are wider.

A second experiment asked whether sharing can be guaranteed to use no more logical loads while preserving the interleaved cache order. [The proof and CPU replay](docs/shadow.md) show it can. At maximum concurrency the policy saved 20.4% on aligned OLMoE requests but just 2.0% on staggered Granite. [Even the optimum at that order](results/trace/shadow.svg) missed the 10% requirement on the latter trace, so the policy stays out of the server.

## What the runs show

**Convoy fetched fewer expert groups than interleaving and still lost to tuned Ollama and llama.cpp.** In the four-slot CPU study, it beat interleaved offloading on HTTP throughput at 11 of 16 concurrency levels. Its engine won at only two. The upstream servers won at every concurrency. All 10,752 timed responses matched their targets. These tests use Cues, a 1.5 MB memorization model that fits in RAM.

| 16 agents on Apple M4, 32 GiB | Tasks/h | p95 completion | Peak RSS | SSD reads/token |
| --- | ---: | ---: | ---: | ---: |
| Convoy HTTP | 43,313 | 1,510 ms | 32.5 MiB | 375.21 |
| Interleaved HTTP | 27,833 | 2,343 ms | 32.0 MiB | 641.48 |
| Ollama HTTP | 97,374 | 826 ms | 58.6 MiB | 180.07 |
| llama.cpp HTTP | 92,243 | 1,039 ms | 28.9 MiB | 160.16 |
| Convoy engine | 62,606 | 1,176 ms | 31.5 MiB | 254.43 |
| Interleaved engine | 85,655 | 1,343 ms | 31.2 MiB | 172.18 |
| llama.cpp engine | 377,612 | 769 ms | 22.2 MiB | 60.25 |

SSD operations include **all activity on the drive**. The median pre-run sample saw 17,128 reads per second. These counters cannot establish physical savings attributable to Convoy. Ollama memory is sampled across the Go process and its llama.cpp runner. The other peaks are OS high-water marks. HTTP used connected local sockets. The [protocol](docs/benchmark.md) explains the timing boundaries, adapter changes and tuning.

[Explore the comparisons offline](results/explore.html) · [Full results](results/guarded/REPORT.md) · [Engine CSV](results/guarded/engine.csv) · [Server CSV](results/guarded/server.csv) · [448 trials](results/guarded/main.jsonl) · [140 tuning trials](results/guarded/tuning.jsonl) · [Timing sensitivity](results/guarded/SENSITIVITY.md)

![Logical fetches avoided and throughput changes relative to interleaving for 1 through 16 agents](results/guarded/sharing.svg)

At 16 agents, 528 of the 913 HTTP misses involving decode served multiple decoders. Convoy issued 1,073 logical fetches against 2,178 for interleaving. HTTP throughput rose 55.6% and p95 fell 35.6%. The engine also cut logical fetches in half, but throughput **fell 26.9%**. These measurements compare individually tuned configurations with ordinary caching.

### Streaming chat and direct ChatML

The [chat comparison](results/chat/REPORT.md) covers all 16 agent counts with separately tuned settings, the same F32 checkpoint and identical rendered prompts. All 10,752 timed answers matched. At 16 agents Convoy HTTP served **54,146 tasks/h** with p95 of 1,361 ms. Interleaving served 37,515, Ollama 73,528 and llama.cpp 144,817. Convoy beat interleaving on HTTP rate except at two and three agents. Its direct engine won nine of 16 levels. It lost to both upstream servers at every level.

At 16 agents, 561 of 1,002 HTTP expert misses involving a decoder served multiple decoders. Convoy reused no prompt KV. Ollama and llama.cpp reused about 16% of input tokens over the full HTTP series. The [design](docs/chat-benchmark.md) and [calibration check](results/chat/CALIBRATION.md) explain that distinction. The configurations also differ in prefill chunk size, compute overlap and grace time. These comparisons measure whole-system performance.

[HTTP CSV](results/chat/server.csv) · [Engine CSV](results/chat/engine.csv) · [Matched repeats](results/chat/SENSITIVITY.md) · [All chat trials](results/chat/main.jsonl)

### Q4_0 expert weights

On [the same model with quantized experts](results/q4/REPORT.md), Convoy HTTP beat interleaving in [64 of 64 paired runs](results/q4/SENSITIVITY.md) and lost to Ollama and llama.cpp in all 64. At 16 agents it served 21,190 tasks/hour versus 10,684 for interleaving, 47,362 for Ollama and 60,844 for llama.cpp. The direct engine lost 2.3% to interleaving at 16 agents. All 10,752 timed responses matched. These runs used independently tuned settings. In particular, Convoy HTTP chose synchronous computation and interleaving chose a worker thread. The [matched follow-up](docs/q4-control.md) isolated the largest effect. At 8–16 agents, removing the compute worker raised median HTTP throughput 65.5%. Sharing on its own cut expert loads by **15.6%** and raised median throughput **7.3%** with essentially unchanged p95. It won 20 of 36 timing pairs. The [raw controls](results/q4-control/REPORT.md) include every concurrency.

<details>
<summary>Earlier measurements and cache sensitivity</summary>

The [original two-slot study](results/paired/REPORT.md) showed a 26% HTTP improvement over interleaving at 16 agents. Its engine result at 16 agents went the other way from the [first sweep](results/cues/REPORT.md). Removing one matched repeat [changes or ties](results/paired/SENSITIVITY.md) the original HTTP comparison at seven of the 16 levels. Keep the studies separate.

![Original comparison with two slots](results/paired/sharing.svg)

With macOS file caching discouraged on the model descriptor, the [controlled offload comparison](results/uncached/REPORT.md) found 318,587 versus 625,971 **process disk bytes per accepted token** for 16 HTTP agents. Convoy lost on throughput at one to three agents and won at four to 16 in both scopes. At one agent the two policies fetched exactly the same number of groups. These are OS accounting figures for a small checkpoint. The test requires no global cache purge.

</details>

### Capacity and correctness

A generated 36.23 GB GGUF ran on a 32 GiB Apple M4. The expert tensors alone occupied 35.84 GB. In a two-request run Convoy peaked at 263 MiB RSS with a 46.7 MiB expert cache. Both outputs and all 714 selected expert IDs matched independent llama.cpp. See the [model receipt](results/capacity/model.json), [Convoy event records](results/capacity/first.jsonl), [counters](results/capacity/first-metrics.json) and [independent reference](results/capacity/independent.json). This is a generated storage stress test with six output tokens. It establishes capacity and a short parity check, with no general quality or speed claim.

[The greedy audit](results/paired/parity.json) checks 32 prompts at every lane count from one through 16 against independent llama.cpp, including ordered expert ranks and output token IDs. A [separate audit](results/paired/conversations.json) checks 16 previously unseen prompts and 16 multi-turn histories, including connection reuse. The [Python](results/clients/python.json), [JavaScript](results/clients/javascript.json) and [Go](results/clients/go-default.json) SDK tests exercise both streaming endpoints over connected HTTP sockets. Ordinary TCP startup and the CLI remain unverified on this host. The tests use CPU kernels. [Storage limits and provenance](docs/capacity.md) explain the optional capacity conversion, which is disabled by its default storage budget.

## Run the server

The tested host is Apple Silicon with Xcode command-line tools. Install Git, a Clang 16+ toolchain, CMake 3.24+, Make, curl and Python 3.11+. The setup step pins Blood 0.0.25 and llama.cpp b13085 in the checkout.

```sh
git clone https://github.com/nazeeh111/Convoy.blood.git
cd Convoy.blood
make setup
make
./convoy inspect --model /path/to/model.gguf --lanes 4 --slots 8 --kv-mib 2048
./convoy serve --model /path/to/model.gguf --name convoy --lanes 4 --slots 8 --kv-mib 2048
```

Bring a trusted, single-file GGUF. No model weights are distributed. The loader expects a top-k SwiGLU expert bank with separate gate, up and down tensors in every layer. The [model coverage matrix](docs/model-coverage.md) covers Qwen3MoE plus synthetic OLMoE and Mixtral-style Llama graphs. Fifteen small GGUF variants exercise all 13 supported expert tensor formats. Each policy matched 40,325 ordered ranks and 644 output IDs against independent llama.cpp. The dense backbone, KV caches, scratch and configured expert slots must fit. The loader takes the smaller of the slot count and the number of complete expert buffers fitting in `--cache-mib` (default 512 MiB). This budget covers the expert buffers alone. [Inspect the model](docs/preflight.md) before allocating any contexts. The optional `--kv-mib` limit applies to the estimated KV payload across all lanes. Use [`--payload-mib`](docs/preflight.md#fit-slots-to-the-remaining-budget) to fit whole expert slots after reserving the other file bytes and private KV. Keep additional headroom for runtime and OS overhead. Reduce `--lanes` and `--ctx` to shrink the private KV allocation. The default chat format is ChatML. Use `--chat-template model` on both `inspect` and `serve` to select a recognized template from the GGUF. For a custom format, send your own rendered prompt with `raw:true`.

```sh
curl -N http://127.0.0.1:11435/api/generate \
  -H 'Content-Type: application/json' \
  -d '{"model":"convoy","prompt":"The capital of France is","raw":true,"stream":true,"options":{"temperature":0,"num_predict":12}}'
```

The default port leaves a separate Ollama installation alone. Point an unmodified Ollama SDK at that origin. Use `GET /api/ps` for the loaded model and `GET /metrics` for request counts, pending work and the largest number of decoders that used one fresh read. The [disconnect and recovery test](docs/compatibility.md#active-requests-and-disconnections) checks a full 16-lane server during two waves of cancellations. Read the [compatibility matrix](docs/compatibility.md) before relying on optional fields. This build serves text with greedy decoding and one local model.

On Apple Silicon, try [`--f32-neon`](docs/neon.md) for F32 experts. It lets up to four inputs use each weight vector while it is still in a register. The standalone kernel matched 299,880 GGML values bit for bit. It took less thread CPU time in 331 of 336 pairs and lost 109 elapsed-time pairs. It stays off by default. Other matrix types use the standard GGML path.

### Small reproducible example

[Train Cues](tools/train_cues.py) locally from [32 authored examples](examples/cues.json). It is a 380K-parameter byte-level MoE designed to memorize the test pairs. Use it to test delivery and scheduling, never to estimate the general abilities of a language model. To use an existing compatible Python environment with PyTorch, NumPy, PyYAML and tqdm, run the following commands after setup.

```sh
make example
make smoke
make test
```

Use `make test-release` after building Convoy to run the Blood test suite with the native release engine in fresh scratch. It links a private library copy, leaving the installed version intact. The smoke test should return `Paris` for `France:`. The recorded artifact digest is in [the parity report](results/parity.json). Numerically different training environments may produce different bytes. Performance scripts require the pinned example digest.

To [audit a conversation](docs/prefill.md) locally, pass chat bodies as JSON lines. This example uses the template stored in Cues. Audit output includes token IDs and routing choices. Keep it private when the messages are private.

```sh
printf '%s\n' '{"model":"convoy","messages":[{"role":"user","content":"France:"}],"stream":false}' | \
  ./convoy engine --model examples/cues.gguf --chat --chat-template model --audit
```

## Verify the results offline

Open [`results/explore.html`](results/explore.html) in a browser from the checkout. It needs no server, network or installation. Select a Cues workload or a Swatch policy, HTTP or the direct engine, the control and the agent count. Each vertical line shows what happens when one matched block is omitted. Cues repeats the prompts across blocks. Swatch changes the histories. Positive changes favor the selected Convoy policy. The first table compares absolute values, including p95 latency, memory and SSD activity. GitHub shows the source of the HTML file. Open a downloaded copy to use the chart.

Use Python 3.11+ from a clean checkout. No compiler, model, SDK, trace download or third-party Python package is needed.

```sh
make evidence
```

Without Make, run `python3 -B -E -S tests/offline.py`. The [verifier](tests/offline.py) checks **137,856 replies from 5,232 timed trials**. These include 88,704 Cues replies and 49,152 Swatch replies. Calibration adds 5,856 observations from 732 trials. The same small task sets recur across configurations. The checks also reconstruct reports, validate the shared-read evidence and compare the offline bounds with exhaustive examples.

A [separate run through the compiled Blood scheduler](results/trace/CONTROLLER.md) matched 22,197,855 ordered simulation events on recorded routes. It checks every destination and all three symbolic matrix stripes, including interrupted transfers.

To **rerun** the route experiments, install NumPy and run `make replay`. It fetches two pinned, hash-checked trace files. The replay estimates how alignment affects reuse and [bounds missing draft routes](docs/draft-bounds.md). On the twelve-lane Granite sample, six correct proposals still required one extra file range. [Research and methods](docs/research.md) explain the assumptions.

## How it works

1. A private llama.cpp context per lane handles tokenization, attention, KV state and routing. [Two small graph edits](tools/prepare.py) expose the selected IDs and leave the weighted rank reduction on the original graph.
2. [Blood](src/schedule.blood) chooses an owner cyclically. It pairs work only when the model, layer and expert match. A lane arriving during a read can join that read. Each token retains its own output destination and rank.
3. [The Blood loader](src/loader.blood) and its [range planner](src/extents.blood) map each selected key to three checked file ranges, cache a bounded number of groups and pin the buffer through the native multiply. [Native code](native/engine.cpp) uses GGML vector dot products and SwiGLU. The next transfer can overlap computation.
4. [The inference loop](src/main.blood) releases a suspended graph only after all of its selected ranks have been written. A deadline and a bounded grace period limit intentional waiting. Time spent inside I/O and compute still counts toward latency.

Use `./convoy --help` for control modes, storage and context settings. The [benchmark sources](bench/) and [audit tests](tests/) are included. Source is MIT licensed. Upstream software, traces and model inputs retain their respective terms. See [third-party notices](NOTICE.md).
