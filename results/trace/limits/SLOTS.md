# How much cache can eliminate reloads?

These are offline minima for the recorded routes. A lane can advance as soon as it finishes a row. Requests can progress at different rates. A schedule may know future routes, delay requests and choose its own replacement policy. The results count equal expert slots, excluding KV and other memory.

## Two requests from the capacity run

The original [36.23 GB run](../../../docs/capacity.md) touched 318 different keys. One request alone needed as many as 60 slots to avoid reloads. Synchronizing the requests at each row needs 86. Allowing the two requests to advance independently needs **83 slots**, or **484.4 MiB** of expert buffers at 6,119,424 bytes per slot. The actual run used eight slots and did reload keys.

The smallest maximum lead at that capacity is 3 completed rows. Allowing a lead of only two needs 84 slots. A one-row lead needs 85. This counts releases, not time.

![No complete path with 82 slots and a verified path with 83](threshold.svg)

[Interactive map](index.html) · [Row order and slot counts](capacity.json) · [Why this is exact](../../../docs/residency.md) · [Source routes](../../capacity/first.jsonl)

## First one through sixteen requests

The lower and upper limits agree on 240 of 240 prefixes of the 15 [graph fixtures](../../../docs/model-coverage.md). Aligning the rows requires more slots in 89 cases. Checking requests one at a time gives too low an estimate in 159. Each prefix retains the original task order, including short answers. The final two rows are separate examples from the replay command.

| Source | Architecture | Weights | Distinct | Largest individual | Aligned | Minimum at 16 lanes |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| fixture-1 | llama | F32 | 24 | 14 | 24 | 20 |
| fixture-2 | olmoe | F32 | 24 | 15 | 24 | 23 |
| fixture-3 | qwen3moe | F32 | 24 | 14 | 24 | 21 |
| fixture-4 | llama | F16 | 22 | 7 | 21 | 15 |
| fixture-5 | olmoe | BF16 | 24 | 21 | 24 | 24 |
| fixture-6 | llama | Q4_0 | 24 | 12 | 24 | 20 |
| fixture-7 | qwen3moe | Q4_1 | 24 | 22 | 24 | 24 |
| fixture-8 | llama | Q5_0 | 24 | 20 | 24 | 24 |
| fixture-9 | olmoe | Q5_1 | 24 | 24 | 24 | 24 |
| fixture-10 | qwen3moe | Q8_0 | 48 | 48 | 48 | 48 |
| fixture-11 | qwen3moe | Q2_K | 8 | 6 | 8 | 8 |
| fixture-12 | llama | Q3_K | 8 | 7 | 8 | 8 |
| fixture-13 | olmoe | Q4_K | 8 | 8 | 8 | 8 |
| fixture-14 | qwen3moe | Q5_K | 8 | 8 | 8 | 8 |
| fixture-15 | llama | Q6_K | 8 | 8 | 8 | 8 |
| cues | qwen3moe | F32 | 24 | 17 | 24 | 21 |
| language | qwen3moe | F32 | 23 | 18 | 22 | 20 |

[All prefixes](slots.csv) · [Implementation](../../../bench/lifetime.py) · [Independent tests](../../../tests/lifetime_paths.py)

These particular workloads close tightly. The general search has a state limit and reports an interval when it cannot prove an exact threshold.
