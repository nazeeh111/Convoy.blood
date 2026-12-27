# Convoy.blood

**One expert read can advance several unrelated conversations.** Convoy is an experimental local inference server for sparse GGUF models whose expert weights exceed RAM. A Blood scheduler collects real router decisions, fetches only selected experts and computes every matching request’s pending work while those weights are resident.

[Run the server](#run-the-server) · [Ollama compatibility](docs/compatibility.md) · [CPU replay](docs/research.md) · [Measurements](#what-the-runs-show) · [Reproduce](docs/benchmark.md) · [Code license](LICENSE)

## What the runs show

* **Capacity.** A generated 36.23 GB GGUF ran on a 32 GiB Apple M4. The expert tensors alone occupied 35.84 GB. In a two-request run Convoy peaked at 263 MiB RSS with a 46.7 MiB expert cache. Both outputs and all 714 selected expert IDs matched independent llama.cpp. See the [model receipt](results/capacity/model.json), [Convoy event records](results/capacity/first.jsonl), [counters](results/capacity/first-metrics.json) and [independent reference](results/capacity/independent.json). This is a generated storage stress test with six output tokens. It establishes capacity and a short parity check, with no general quality or speed claim.
* **Correctness.** [The full audit](results/parity.json) checks all 32 example prompts at every lane count from one through 16, with rank order, exact token IDs and an independent router tap. The [Python](results/client.json) and [JavaScript](results/javascript.json) SDK tests exercise both streaming endpoints and the real HTTP parser over connected local sockets.
* **Limits.** In the [first small-model sweep](results/cues/REPORT.md), 16-agent engine runs used about 39% fewer logical fetches than interleaving but completed fewer tasks per hour. The batched llama.cpp engine was faster. Ordinary cache hits can eliminate the entire advantage. The device was busy with unrelated reads. Application read lengths are not estimates of physical SSD traffic.

The tests use CPU kernels. The optional capacity conversion is disabled by its default storage budget. It is unnecessary for the example and the route replay. See [storage limits and provenance](docs/capacity.md).

## Run the server

The tested host is Apple Silicon with Xcode command-line tools. Install Git, a Clang 16+ toolchain, CMake 3.24+, Make, curl and Python 3.11+. The setup step pins Blood 0.0.25 and llama.cpp b13085 in the checkout.

```sh
git clone https://github.com/nazeeh111/Convoy.blood.git
cd Convoy.blood
make setup
make
./convoy serve --model /path/to/model.gguf --name convoy --lanes 4 --slots 8
```

Bring a trusted, single-file GGUF. No model weights are distributed. The loader expects a top-k SwiGLU expert bank with separate gate, up and down tensors in every layer. The Qwen3MoE path has measured coverage. OLMoE and Mixtral-style Llama are experimental. The dense backbone, KV caches, scratch and configured expert slots must fit. The loader takes the smaller of the slot count and the number of complete expert buffers fitting in `--cache-mib` (default 512 MiB). This budget covers the expert buffers alone. Reduce `--lanes` and `--ctx` to shrink the private KV allocation. Use ChatML-compatible weights for chat or supply a rendered prompt with `raw:true`.

```sh
curl -N http://127.0.0.1:11435/api/generate \
  -H 'Content-Type: application/json' \
  -d '{"model":"convoy","prompt":"The capital of France is","raw":true,"stream":true,"options":{"temperature":0,"num_predict":12}}'
```

The default port leaves a separate Ollama installation alone. Point an unmodified Ollama SDK at that origin. Use `GET /metrics` for counters. Read the [compatibility matrix](docs/compatibility.md) before relying on optional fields. This build serves text with greedy decoding and one local model.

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
python3 bench/replay.py
```

The first command checks the recorded counts and brute-forces the offline bound with the Python standard library. The second requires NumPy and fetches pinned, hash-checked OLMoE and Granite traces. [Replay design and literature](docs/research.md) explain the denominators and why alignment matters.

## How it works

1. A private llama.cpp context per lane handles tokenization, attention, KV state and routing. [Two small graph edits](tools/prepare.py) expose the selected IDs and leave the weighted rank reduction on the original graph.
2. [Blood](src/schedule.blood) chooses an owner cyclically. It pairs work only when the model, layer and expert match. A lane arriving during a read can join that read. Each token retains its own output destination and rank.
3. [The Blood loader](src/loader.blood) maps each selected key to three checked file ranges, caches a bounded number of groups and pins the buffer through the native multiply. [Native code](native/engine.cpp) uses GGML vector dot products and SwiGLU. The next transfer can overlap computation.
4. [The inference loop](src/main.blood) releases a suspended graph only after all of its selected ranks have been written. A deadline and a bounded grace period limit intentional waiting. Time spent inside I/O and compute still counts toward latency.

Use `./convoy --help` for control modes, storage and context settings. The [benchmark sources](bench/) and [audit tests](tests/) are included. Source is MIT licensed. Upstream software, traces and model inputs retain their respective terms. See [third-party notices](NOTICE.md).
