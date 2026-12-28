# Convoy.blood

**One expert read can advance several unrelated conversations.** Convoy is an experimental local inference server for sparse GGUF models whose expert weights exceed RAM. A Blood scheduler collects real router decisions, fetches only selected experts and computes every matching request’s pending work while those weights are resident.

[Run the server](#run-the-server) · [Ollama compatibility](docs/compatibility.md) · [CPU replay](docs/research.md) · [Measurements](#what-the-runs-show) · [Reproduce](docs/benchmark.md) · [Code license](LICENSE)

## One load in the running engine

![Seven requests at different generated prefixes used layer two expert six with their original ranks](results/sharing/load75.svg)

In this [16-lane audit](docs/sharing.md), **189 of 190 fresh expert loads shared by decoders** served at least two requests that had already produced different tokens. Every output token and all 1,582 selected ranks matched an independent llama.cpp run. Check [the record](results/sharing/reads.json) offline with `python3 tests/sharing.py --check results/sharing/reads.json`. The sample uses Cues, the small model below.

## Consecutive expert reads

Convoy can now finish pending work on a cache entry before eviction and read consecutive selected experts together. Use `--read-span 4` with at least four slots. It reads from the original GGUF and never fills gaps with unselected experts. One expert is still the default.

In a separate four-slot study with file caching discouraged on Apple M4, grouping up to four experts improved the HTTP task rate by a median **60.6%** against the original same-key sharing policy at 8–16 agents. It cut positional read calls per token by 65.9%, process disk bytes per token by 19.6% and p95 by 40.7%. It won 34 of 36 paired HTTP trials in that range. These comparisons use Cues. They measure the effect of the scheduling and loader changes within Convoy.

There is a trade-off. With ordinary file caching, the engine lost 15.3% in the median of the two higher-concurrency points tested. These short runs do not establish a benefit on a pretrained model. [Experiment design](docs/range-experiment.md) · [Disk results](results/ranges/disk/REPORT.md) · [Cached results](results/ranges/cache/REPORT.md) · [Correctness](results/ranges/parity.json)

### Reduce read amplification

Add `--cache-layout planes` to put adjacent tensor slices together in the same memory budget. In an [uninterrupted repeat](results/layout/confirm/REPORT.md) at 8–16 agents this reduced process disk bytes per unit of expert payload by 26.4% in the engine and 27.6% over HTTP. Each scope won 18 of 36 timing pairs. [The layout study](docs/cache-layout.md) explains the fallback for incompatible layers and why it remains opt-in.

## What the runs show

**In the original two-slot study at 16 agents Convoy completed 26% more HTTP tasks per hour than interleaved offloading. Tuned Ollama and llama.cpp were faster at every concurrency.** The full sweep ran on an Apple M4 with 32 GiB RAM. All 5,376 timed responses matched their targets. This comparison uses Cues, a 1.5 MB memorization model that fits in RAM.

| 16 agents | Tasks/h | p95 completion | Peak RSS | SSD reads/token |
| --- | ---: | ---: | ---: | ---: |
| Convoy HTTP | 37,097 | 2,049 ms | 32.7 MiB | 522.81 |
| Interleaved HTTP | 29,357 | 2,426 ms | 27.9 MiB | 633.09 |
| Ollama HTTP | 47,931 | 1,522 ms | 58.8 MiB | 460.65 |
| llama.cpp HTTP | 73,325 | 854 ms | 28.8 MiB | 368.43 |
| Convoy engine | 101,107 | 754 ms | 31.5 MiB | 176.98 |
| Interleaved engine | 58,992 | 1,134 ms | 30.7 MiB | 306.01 |
| llama.cpp engine | 1,878,800 | 74 ms | 22.2 MiB | 11.38 |

SSD operations include the **entire device**. The median pre-run sample saw 18,900 reads per second. These measurements cannot establish physical read savings. Ollama memory is sampled across its Go server and llama.cpp runner. The other peaks are OS high-water marks. HTTP runs used connected local sockets. See [measurements and limitations](results/paired/REPORT.md), [engine CSV](results/paired/engine.csv), [server CSV](results/paired/server.csv), [trial data](results/paired/main.jsonl) and [the protocol](docs/benchmark.md).

![Logical fetches avoided and throughput changes relative to interleaving for 1 through 16 agents](results/paired/sharing.svg)

In the two 16-agent HTTP trials, **265 of 607 expert misses involving decode served multiple decoding lanes**. Convoy fetched 774 expert groups against 1,271 for interleaving. That saving did not consistently pay for scheduling. At eight agents the direct engine fetched 27% fewer groups but completed 33% fewer tasks per hour. In the [earlier sweep](results/cues/REPORT.md), even the 16-agent engine result went the other way. Each cell has two short repetitions on a busy machine. [Removing one matched repeat](results/paired/SENSITIVITY.md) reverses or ties the HTTP comparison against interleaving at seven of the 16 concurrency levels.

With macOS file caching discouraged on the model descriptor, the [controlled offload comparison](results/uncached/REPORT.md) found 318,587 versus 625,971 **process disk bytes per accepted token** for 16 HTTP agents. Convoy lost on throughput at one to three agents and won at four to 16 in both scopes. At one agent the two policies fetched exactly the same number of groups. These are OS accounting figures for a small checkpoint. The test requires no global cache purge.

### Capacity and correctness

A generated 36.23 GB GGUF ran on a 32 GiB Apple M4. The expert tensors alone occupied 35.84 GB. In a two-request run Convoy peaked at 263 MiB RSS with a 46.7 MiB expert cache. Both outputs and all 714 selected expert IDs matched independent llama.cpp. See the [model receipt](results/capacity/model.json), [Convoy event records](results/capacity/first.jsonl), [counters](results/capacity/first-metrics.json) and [independent reference](results/capacity/independent.json). This is a generated storage stress test with six output tokens. It establishes capacity and a short parity check, with no general quality or speed claim.

[The greedy audit](results/paired/parity.json) checks 32 prompts at every lane count from one through 16 against independent llama.cpp, including ordered expert ranks and output token IDs. A [separate audit](results/paired/conversations.json) checks 16 previously unseen prompts and 16 multi-turn histories, including connection reuse. The [Python](results/paired/python.json) and [JavaScript](results/javascript.json) SDK tests exercise both streaming endpoints. The tests use CPU kernels. [Storage limits and provenance](docs/capacity.md) explain the optional capacity conversion, which is disabled by its default storage budget.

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

Bring a trusted, single-file GGUF. No model weights are distributed. The loader expects a top-k SwiGLU expert bank with separate gate, up and down tensors in every layer. The Qwen3MoE path has measured coverage. OLMoE and Mixtral-style Llama are experimental. The dense backbone, KV caches, scratch and configured expert slots must fit. The loader takes the smaller of the slot count and the number of complete expert buffers fitting in `--cache-mib` (default 512 MiB). This budget covers the expert buffers alone. [Inspect the model](docs/preflight.md) before allocating any contexts. The optional `--kv-mib` limit applies to the estimated KV payload across all lanes. Reduce `--lanes` and `--ctx` to shrink the private KV allocation. Use ChatML-compatible weights for chat or supply a rendered prompt with `raw:true`.

```sh
curl -N http://127.0.0.1:11435/api/generate \
  -H 'Content-Type: application/json' \
  -d '{"model":"convoy","prompt":"The capital of France is","raw":true,"stream":true,"options":{"temperature":0,"num_predict":12}}'
```

The default port leaves a separate Ollama installation alone. Point an unmodified Ollama SDK at that origin. Use `GET /api/ps` for the loaded model and `GET /metrics` for counters. Read the [compatibility matrix](docs/compatibility.md) before relying on optional fields. This build serves text with greedy decoding and one local model.

### Small reproducible example

[Train Cues](tools/train_cues.py) locally from [32 authored examples](examples/cues.json). It is a 380K-parameter byte-level MoE designed to memorize the test pairs. Use it to test delivery and scheduling, never to estimate the general abilities of a language model. To use an existing compatible Python environment with PyTorch, NumPy, PyYAML and tqdm, run the following commands after setup.

```sh
make example
make smoke
make test
```

The smoke test should return `Paris` for `France:`. The recorded artifact digest is in [the parity report](results/parity.json). Numerically different training environments may produce different bytes. Performance scripts require the pinned example digest.

### Inspect without a model

```sh
python3 tests/replay.py
python3 tests/lookahead.py
python3 tests/evidence.py
python3 tests/extents.py
python3 tests/draft_replay.py
python3 tests/range_results.py
python3 tests/layout_results.py
make replay
```

The tests check the recorded counts and brute-force the offline bound with the Python standard library. The replay requires NumPy and fetches pinned, hash-checked OLMoE and Granite traces. It also estimates the cost of grouping target positions and [bounds missing draft routes](docs/draft-bounds.md). On the twelve-lane Granite sample, six correct proposals still required one extra file range. [Replay design and literature](docs/research.md) explain the denominators and why alignment matters.

## How it works

1. A private llama.cpp context per lane handles tokenization, attention, KV state and routing. [Two small graph edits](tools/prepare.py) expose the selected IDs and leave the weighted rank reduction on the original graph.
2. [Blood](src/schedule.blood) chooses an owner cyclically. It pairs work only when the model, layer and expert match. A lane arriving during a read can join that read. Each token retains its own output destination and rank.
3. [The Blood loader](src/loader.blood) and its [range planner](src/extents.blood) map each selected key to three checked file ranges, cache a bounded number of groups and pin the buffer through the native multiply. [Native code](native/engine.cpp) uses GGML vector dot products and SwiGLU. The next transfer can overlap computation.
4. [The inference loop](src/main.blood) releases a suspended graph only after all of its selected ranks have been written. A deadline and a bounded grace period limit intentional waiting. Time spent inside I/O and compute still counts toward latency.

Use `./convoy --help` for control modes, storage and context settings. The [benchmark sources](bench/) and [audit tests](tests/) are included. Source is MIT licensed. Upstream software, traces and model inputs retain their respective terms. See [third-party notices](NOTICE.md).
