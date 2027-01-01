# Replay a model Convoy has never loaded

You need only the indices its router actually selected. Supply one JSON object per request, one object per line, in a file or over standard input. Python 3.11 or newer suffices.

```sh
./convoy replay --selections - --include-prefill --ready-groups --explain <<'EOF'
{"experts":6,"prompt":[[[0,2],[1,3]],[[2,4],[0,3]]],"decode":[[[4,3],[5,0]]]}
{"experts":6,"prompt":[[[1,4],[2,3]]],"decode":[[[0,2],[0,1]]]}
EOF
```

The first request has two prompt positions. At position one, the first routed layer selected experts 0 and 2, in that order. The next layer selected 1 and 3. Expert 2 occurs again on the first layer at the next position. All eight prompt assignments from that request must execute. No repeated position alone qualifies as another request. Together the two example requests have **12 prompt ranks and 8 decoder ranks**.

Use `--plan` first on a longer trace. It checks the input and counts the work without running each policy. The example above gives 90 comparisons and 1,800 rank destinations. `--explain` can require additional replays.

For a specific pair, run [`./convoy map --selections choices.jsonl --pair 1 2 --out budget.html`](residency.md). It checks the least number of slots that could avoid reloading a key. For the full group add [`--bounds`](load-limits.md) to the replay command. Both use the recorded routes and leave the live scheduler untouched.

## From a router trace

Suppose you have one pair of integer arrays per request, one for the prompt and one for decoder inputs. Provide each array in **position, routed layer, rank** order. Keep the original top-k ordering and the model's expert count. For example, this loop over NumPy arrays can write to a pipe.

```python
import json

for prompt_ids, decode_ids in requests:
    print(json.dumps({
        "experts": experts_per_layer,
        "prompt": prompt_ids.tolist(),
        "decode": decode_ids.tolist(),
    }))
```

```sh
python3 export_routes.py | ./convoy replay --selections - --include-prefill --plan
python3 export_routes.py | ./convoy replay --selections - --include-prefill --ready-groups
```

A decoder input is one observed run through the routed layers. The last token the model produced may never have been fed back through the model. Include only recorded inputs. An empty `decode` array is valid. Use an empty `prompt` array for decoder-only data and omit `--include-prefill`. When including prompt work every record needs at least one prompt position.

* Supply 1–16 requests, at most 8 MiB of JSON Lines and at most 131,072 positions per request. Supply only the three named fields.
* The geometry must be constant across the file. Each position visits 1–4,096 routed layers in order, with 1–16 distinct zero-based experts per layer. Exclude dense layers and always-on shared experts. An inconsistent layer ordering between requests cannot be detected from the arrays.
* One prompt callback covers at most 64 positions per layer. Use `--chunk N` with `--selections` and `--include-prefill` to try smaller chunks. All routed layers see every supplied prompt position. For a Convoy GGUF with a reduced final callback, [use its own audit](decision.md) to preserve the observed shape.
* `--lanes` controls simultaneous requests and defaults to the smaller of eight or the file's request count. Each successive group starts with empty slots. A partial group retains vacant lane positions.
* The checks cannot establish weight provenance, detect a missing final request or verify an expert count larger than all observed IDs. Keep raw routes private. The diagnostic excludes expert sequences, prompts, token IDs and input paths, but the aggregate results can still fingerprint a workload.

This compares the same routes at different simulated costs. It does not require support for the original model architecture. It cannot establish inference speed, model support, token parity or physical reads. For a model Convoy can run, [check the GGUF directly](adaptive.md).

## Reuse the external archives

With the [pinned inputs](prompt-traces.md#reproduce) already present, try the following.

```sh
./convoy replay --archive olmoe --lanes 3 --slots 8 --ready-groups --include-prefill --explain
./convoy replay --archive granite --lanes 12 --slots 8 --ready-groups --include-prefill --plan
```

These commands never download anything. Use `--trace-dir DIR` for a local directory other than `.local/traces` in the checkout. This mode takes one request per lane in archive order, up to 16 OLMoE requests or 12 Granite requests. It uses the first four recorded decoder inputs for each. `--include-prefill` includes the full prompt. The [published comparison](../results/trace/prompts/COMPARISON.md) also runs the remaining OLMoE waves. Here you get all five interactive prices, including the isolated one-matrix delay.

On the three-request OLMoE example, decision 550 contributes to the loss when the cost per read dominates. Changing it alone saves 10.392 simulated ms. A different comparison, against the single fixed candidate across prices, points to decision 507. Changing just that choice **adds 83.724 simulated ms** to the affected task. The [decision analysis](decision.md) checks both permanent and single changes because their effects can have opposite signs.

```sh
python3 -B -E -S tests/selection_replay.py
python3 -B -E -S tests/selection_replay.py --routes .local/traces
```

The second command compares both full first waves against the compiled Blood results for all common policies and prices.
