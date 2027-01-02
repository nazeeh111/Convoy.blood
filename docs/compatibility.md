# Ollama client compatibility

Convoy serves one local GGUF at a time. See [model and precision coverage](model-coverage.md) for the supported graph layouts and their test evidence. The default origin is `http://127.0.0.1:11435`. No model is downloaded by a request. The reference contract is Ollama's [chat API](https://docs.ollama.com/api/chat), [generation API](https://docs.ollama.com/api/generate) and [streaming format](https://docs.ollama.com/api/streaming).

The [dispatch order audit](frontier.md) is restricted to the offline engine. Serving rejects `--audit` and `--audit-order`. HTTP replies expose neither rank destinations nor lane assignments.

## Verified client path

Use the standard Python SDK with a normal server.

```python
from ollama import Client

c = Client(host="http://127.0.0.1:11435")
for chunk in c.chat(model="convoy",
                    messages=[{"role": "user", "content": "France:"}],
                    options={"temperature": 0}, stream=True):
    print(chunk.message.content, end="", flush=True)
print()
r = c.generate(model="convoy", prompt="NaCl:", raw=True, stream=False)
print(r.response)
```

With the locally generated Cues fixture these should print `Paris` and `salt`. Run `python3 tests/clients.py --host http://127.0.0.1:11435 --lanes 4` against a server with four lanes. Match the client count to the server's lane count.

[The recorded integration test](../results/client.json) used unmodified [ollama-python 0.6.5](https://github.com/ollama/ollama-python/tree/v0.6.5) with HTTPX 0.28.1. Local socket binding was denied here. The default integration test supplies preconnected Unix socket pairs via HTTPX's transport interface. It exercises the real HTTP parser, responses, chunk framing, SDK parsing and error conversion. It omits DNS, TCP connection establishment, and the OS listen and accept calls. There is no claim of a tested `ollama run` CLI session.

The [JavaScript integration](../results/javascript.json) used [ollama-js v0.6.3](https://github.com/ollama/ollama-js/tree/a667d4d651db01489ab6dfcd9537ef34c940cfd1) on Node 24.14.0. Its public fetch option connects the same unmodified client to four preconnected HTTP channels. The test checks simultaneous chat and generation streams, non-streaming replies, stop text, a token limit, model listing and a missing model. Run `make js-clients` with Node 24 and TypeScript 7 on PATH. The setup compiles the verified upstream source without installing global packages. Use `python3 tests/javascript.py --host http://127.0.0.1:11435` for the standard fetch path with a live four-lane Cues server.

The [Go integration](../tests/go/client.go) calls the real [Ollama v0.40.22 Go client](https://github.com/ollama/ollama/blob/v0.40.22/api/client.go) with its public `NewClient` constructor. The [test driver](../tests/go_sdk.py) checks the digests of the upstream API implementation and request types. Each client uses a standard Go HTTP transport whose dial function returns a connected socket. Both [cyclic](../results/clients/go-default.json) and [layer-ordered](../results/clients/go-ordered.json) runs test 16 simultaneous streams, explicit and default stream settings, omitted and supplied options, two non-streaming calls, version, list, running models, show, an empty chat load and errors. The command-line application has additional startup and model-management behavior beyond this API.

Use `make go-clients` with Go 1.26.11 and the upstream source from `make ollama`, or run `python3 tests/go_sdk.py --source /path/to/ollama-0.40.22` with an existing checkout. Add `--host http://127.0.0.1:11435 --lanes 4` for the standard dialer against a four-lane Cues server.

| Client | Streamed chat | Streamed generate | Non-streaming | Error responses | Connection tested |
| --- | --- | --- | --- | --- | --- |
| ollama-python 0.6.5 | Yes | Yes | Both endpoints | 400, 404 | HTTPX with inherited sockets |
| ollama-js 0.6.3 | Yes | Yes | Both endpoints | 404 | Fetch option with inherited sockets |
| Ollama Go API v0.40.22 | Yes | Yes | Both endpoints | 400, 404 | Go HTTP transport with inherited sockets |
| Ollama CLI | Untested | Untested | Untested | Untested | No CLI claim |

The Python and JavaScript suites call `ps()` and check the model and VRAM fields. [Python](../results/preflight/python.json) and [JavaScript](../results/preflight/javascript.json) records include those calls with four-key reads and tensor planes enabled.

The [conversation test](../tests/conversations.py) uses new inputs beyond the 32 training cues. A stock llama.cpp callback checks every generated token ID and ordered routed rank for 16 raw prompts. A separate single-lane memory-mapped run evaluates hand-rendered ChatML. The test then assigns 16 different system, user, assistant and user histories to concurrent clients. It rotates the assignments for the next round on the same connections and compares both reply modes. The [record](../results/paired/conversations.json) measures isolation and equivalence. The content of these untrained answers has no quality score.


## Chat framing

By default Convoy uses ChatML with no added system message. Use `--chat-template model` at startup to select the built-in llama.cpp renderer recognized from `tokenizer.chat_template` in the local file. This applies to `/api/chat` and non-raw `/api/generate`. A nonempty list with an empty message still goes through the renderer. An empty list remains a load probe.

```sh
./convoy inspect --model model.gguf --chat-template model
./convoy serve --model model.gguf --chat-template model
```

This setting requires a nonempty scalar template of at most 128 KiB whose format the pinned library recognizes. Startup refuses an absent or unsupported template. The built-in recognizer uses patterns and does not execute arbitrary Jinja. Inspect the [format checks and limitations](prefill.md) before using it with a particular tokenizer. The native renderer rejects embedded NUL bytes and rendered output over 2 MiB. A custom client-supplied template remains unsupported. Use `raw:true` with an already formatted prompt for exact control.

The [recorded check](../results/prefill/conversations.json) matches 6,136 ordered selections in 16 structured histories against the independently rendered input. It also checks decoded text on 32 HTTP requests with rotated histories. Use `./convoy engine --chat --audit` to audit JSON chat lines. Without `--chat`, the engine reads generation bodies.

## Active requests and disconnections

The [live overload test](../tests/churn.py) starts 16 distinct long prompts before checking a seventeenth request. It closes half the connections, starts eight replacements, then closes the other original connections. The remaining slots accept another eight prompts. A second round rotates all 16 short prompts and swaps endpoints on every reused connection. The [recorded HTTP runs](../results/sharing/churn.json) show 16 active requests both before overload and during the first refill. Each policy recorded 16 cancellations, one 503 for the overload, 32 exact answers and no failures. All cancellations in this test occur during prefill. An abrupt disconnect after a final response is queued may not be observable by the scheduler.

The [adaptive overload and cancellation checks](../tests/adaptive_churn.py) keep the tighter 16-turn bound through both stages. Their [ordinary-cache run](../results/graphs/adaptive-churn.json) and [reduced-cache run](../results/graphs/uncached-churn.json) each reclaimed all 16 prefill clients, rejected one extra request, verified 32 replacement answers, disconnected eight decoders after partial answers and verified 48 complete continuations. All eight partial replies also matched the reference prefix. The reduced-cache run used private copy-on-write files with Darwin `F_NOCACHE`. Its widest read reached four before the prefill disconnects and by the time the eight decoder lanes were reclaimed. The two runs reached a maximum service gap of 16.

With `--ready-groups`, the [ordinary](../results/graphs/ready-adaptive-churn.json) and [reduced-cache](../results/graphs/ready-uncached-churn.json) repeats passed the same overload, partial-stream, cancellation and exact-answer checks. Their maximum gaps were 9 and 8 turns respectively. The ordinary decode run issued 606 groups above the stall-based width with no deliberate waits. The reduced-cache decode run widened that vote to four and made four deliberate wait calls. The 16-turn limit applies to both. The HTTP deadline still applies separately.

The [decode cancellation test](../tests/decode_churn.py) uses the [longer language workload](language.md). Sixteen clients start raw generation. Eight leave after receiving the first eight bytes of their continuations. In both [recorded configurations](../results/language/disconnects.json), eight requests remained active and eight replacements brought concurrency back to 16. Two more rounds sent fresh prompts over the surviving connections. Single-key sharing and grouped reads with tensor planes, sweep and NEON each completed 48 correct 32-token answers with eight cancellations. The test validates the partial replies by digest as well. The completion token counter excludes all cancelled replies.

After the language audit and with its matching training file, run `python3 -B -E -S tests/decode_churn.py build/runs/language --model build/text-training/shakespeare.gguf --neon`. Use `python3 -B -E -S tests/decode_churn.py results/language` to verify the published record without weights.

Use `GET /metrics` to inspect the following counts without exposing prompt or token content.

| Fields | Meaning |
| --- | --- |
| `admitted`, `active_requests`, `peak_active_requests` | Started inference requests, those still running and their high-water mark. A load probe or rejected request never starts a graph. Active equals admitted minus completed, cancelled and failed requests. |
| `parked_requests`, `pending_ranks` | Requests with outstanding expert work registered on the Blood scheduler and the total number of such ranks. Prefill can contribute several tokens per request. |
| `max_lanes_on_miss`, `max_decoders_on_miss` | Largest distinct request count and largest decode-only request count on any one freshly fetched expert. The maxima need not come from the same load. Cache hits do not count. |

With [adaptive reads](adaptive.md#reading-the-counters), the same endpoint exposes the current stall-based width, counts of immediate transfers above it, recent stall fraction, actual wait calls, measured overlap, layer preference and the number of choices constrained by earlier deadlines. The scheduler never sends this information in a chat or generation stream.

An owner turn can involve several dispatches and variable I/O. The maximum gap is a bound in owner turns, independent of the per-request wall-clock deadline. Run `python3 tests/churn.py` against a build and the recorded Cues model. For an offline check use `python3 tests/churn.py --check results/sharing/churn.json`.

## Endpoints

| Request | Support | Behavior |
| --- | --- | --- |
| `POST /api/generate` | Text | `model`, `prompt`, `raw`, `system`, `stream`, supported `options` |
| `POST /api/chat` | Text | Ordered `messages` with `system`, `user` and `assistant` roles. Supply the full history each time. |
| Streaming | Yes, default on wire | HTTP chunked `application/x-ndjson`. One JSON object per line. Text appears under `response` or `message.content`. The last successful line has `done:true`. |
| `stream:false` | Yes | One completed `application/json` response with the concatenated content |
| Empty prompt, empty messages or a null messages list | Load probe | No inference. Returns `done_reason:"load"`. |
| `GET /`, `GET /api/version` | Minimal | Health and implementation version. The version identifies Convoy. |
| `GET /api/tags`, `POST /api/show` | Partial | One loaded model, size, family, format, configured context and completion capability. Show also accepts the legacy `name` key. Conflicting names and nonempty overrides are rejected. No registry digest, Modelfile or template introspection. |
| `GET /metrics` | Convoy extension | Cumulative JSON counters, including [optional NEON activity](neon.md). No histories, text, activations or token IDs. |
| [`GET /api/ps`](https://docs.ollama.com/api/ps) | Partial | One CPU model, file size in bytes, family, context per lane and zero VRAM. No fabricated expiry or registry digest. `size` is the GGUF size, which can exceed resident memory. |
| Embeddings, model management, OpenAI endpoints | No | Return an HTTP error. No registry or remote fallback. |

The exact configured alias and its `:latest` spelling are accepted. A different name gets 404. The SDK defaults its own `stream` flag to false. Explicitly set `stream=True` when iterating. HTTP 400 covers invalid JSON, unsupported fields, invalid roles, malformed options and overlong prompts. HTTP 503 reports all lanes busy. A deadline before the first chunk returns 504. After headers, a failure is represented by an `error` event or a closed transport. Only a final `done:true` counts as success. Slow readers have a bounded outbound queue.

## Options and limits

| Setting | Accepted values and caveats |
| --- | --- |
| `temperature`, `top_k`, `repeat_penalty` | Omit for greedy defaults, or use 0, 1 and 1 respectively. Equal logits resolve to the first index. |
| `num_predict` | Positive integer, -1 or -2. Default 128. Negative values use the available context. A full context stops the request. No silent left truncation. |
| `num_ctx` | Positive and no greater than the startup limit. Validates each request without resizing the context pool. |
| `seed` | Integer, accepted but inert in deterministic decoding |
| `stop` | List of up to 16 nonempty strings, each up to 1,024 bytes. A match may span token boundaries. Matching bytes are withheld. |
| `keep_alive` | The one startup model remains loaded. Duration hints have no scheduling effect. An explicit numeric zero or `"0"` or `"0s"` unload request is rejected. |
| `raw:true` | Send the text directly to the tokenizer, including model special-token handling. Cannot combine with `system`. |
| `raw:false`, chat | ChatML by default. An explicit `--chat-template model` selects a recognized GGUF renderer. No hidden prefix cache. |
| `think`, `logprobs`, `format` | Omitted or false, false and empty respectively. No constrained generation, reasoning channel or suppression of literal reasoning tokens. |
| Images, tool calls, tool definitions | Empty lists accepted for SDK compatibility. Nonempty lists are rejected. |
| Go serialization defaults | `options:null` is equivalent to omitted options. Empty `suffix` and `template` strings are accepted on generation. Empty `system` and `template`, a boolean `verbose` and null or empty `options` work for show. |
| Other options | Unsupported, including `context` continuation arrays, nonempty custom templates, suffix infill and sampling. Unknown generation fields are rejected. |
| Resource limits | 1 MiB request body, at most 512 messages, 1–16 active lanes, up to 64 prefill tokens per microbatch and 16 selected experts per token. |

`created_at` is UTC with second precision. Durations are nanoseconds. `total_duration` starts at admission to the transport queue. `prompt_eval_duration` ends at the first greedy decision and includes queue time. `eval_duration` covers the rest. `load_duration` is zero because startup precedes HTTP readiness. `eval_count` counts accepted non-EOS token IDs, including tokens that complete a textual stop. `prompt_eval_count` counts tokenizer output. A final `length` event reports token or context exhaustion.

The offline engine reads its finite request batch before timing begins. It accepts up to 1,024 nonempty JSON lines, each up to 1 MiB and at most 32 MiB of request bodies in total. A malformed oversized batch is rejected before the first request, even if the offending line has no final newline. Divide a larger workload into smaller batches. HTTP handles requests as they arrive.

Offline `engine --audit` can return token IDs, complete ordered routing decisions and [shared-read evidence](sharing.md). Treat these records as conversation data. HTTP rejects the audit flag at startup. Live responses and counters exclude these details.

Keep the listener local. There is no authentication, TLS, remote model management or multi-user authorization. A local process that can reach the port can submit work. The server trusts the GGUF supplied by the operator. It never accepts a model path from an HTTP client.
