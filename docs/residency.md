# How much memory would eliminate expert reloads?

```sh
./convoy replay --example capacity --include-prefill --bounds
```

This runs on the two [saved requests](../results/capacity/first.jsonl) from the [36.23 GB capacity test](capacity.md). It needs Python 3.11 or newer and no model download. A **key** identifies one layer and one expert. A **slot** holds all of that key's weights during use. A **row** is one request's set of selected keys at a graph callback. Repeated token positions still require their own outputs. They need only one resident copy of a key in that row.

The answer for this particular pair is **83 slots**, or **484.4 MiB** of expert buffers. That excludes attention, KV, worker and other memory. The actual stress run used eight slots. The scheduler never sees future routes.

| Question about these two requests | Slots |
| --- | ---: |
| How many distinct keys occur? | 318 |
| What does the more demanding request need alone? | 60 |
| What if both requests must advance row by row together? | 86 |
| What is the minimum if they can advance independently? | **83** |

The [saved order](../results/trace/limits/capacity.json) admits a direct slot assignment at 83. A separate forward search rules out 82. The [full report](../results/trace/limits/SLOTS.md) covers 240 workload prefixes from 15 GGUF fixtures. Their thresholds were exact in all 240 cases. In 159 the largest individual request underestimated the required slots. In 89 forcing row alignment overestimated them.

## Use other routes

```sh
./convoy replay --selections routes.jsonl --include-prefill --bounds --plan
./convoy replay --selections routes.jsonl --include-prefill --bounds
./convoy doctor --model "$MODEL" --prompts examples/workload.json --include-prefill --bounds
```

The [selections format](selections.md) accepts the top-k expert indices of models outside the server's supported set. The [live check](adaptive.md) also reports expert buffer size when it knows the slot stride. Use `--lanes` for the number of simultaneous requests. The analysis starts each replay wave with empty slots. The **largest** per-wave requirement determines the capacity across these resets. The count of loads instead **sums** over the waves. Without `--include-prefill`, both answers concern only the recorded decoder work.

Treat this as a limit on the chosen trace. It allows any replacement order and any waiting time. An offline schedule may delay a request too long for real service. The running engine must meet turn deadlines, handles new arrivals and uses a bounded online cache. Setting its cache to the offline minimum does not guarantee zero reloads. Use [`--fit`](cache-bound.md) to check actual engine and HTTP behavior within the byte budget.

## Inspect the proof or map your own pair

```sh
./convoy map
./convoy map --out budget.html
./convoy map --selections choices.jsonl --pair 2 5 --out choices.html
./convoy map --audit-log audit.jsonl --experts 64 --pair 1 2
```

The command reads both the prompt and the decoder unless you specify `--decode-only`. Use one-based positions. The default pair is 1 and 2. The [selection format](selections.md) works with other architectures. Use `--slot-bytes N` if you know the actual stride. With [local archives](prompt-traces.md#reproduce), try `./convoy map --archive olmoe --pair 1 2`. Archive mode includes only the first four decoder inputs after each prompt.

![Two progress grids. With 82 slots all exits require additional capacity. With 83 a path from zero to 84 on both axes completes.](../results/trace/limits/threshold.svg)

Each square represents how many rows the two requests have completed. On the left, the 552 shaded states contain the starting point. The [57 possible exits](../results/trace/limits/frontier.json) each require at least 83 slots. To check an exit, take the keys in all rows through the proposed advance. Intersect them with the keys in rows still unavailable immediately **before** the advance. Every key in both sets must occupy a slot at the boundary. Even ignoring transient uses, every path that finishes must cross one of these exits. With 82 slots no order can close more than 53 of the 168 rows while retaining all the keys needed later. A request may postpone the actual reload until later.

The right panel shows an order that works at 83. The original optimization could let one request run 57 rows ahead. A second pass finds the smallest maximum lead among all memory-optimal schedules. It is **three rows**. With `./convoy map --max-lead 2` the minimum rises to 84 slots. With `--max-lead 1` it rises to 85. A lead of one still allows work on the next row of the leading request before the other closes its own row. Strict alignment needs 86.

The lead counts the absolute difference in released rows after each advance up to and including the advance that retires the first request. The remaining request then finishes alone. This is an offline progress constraint. Blood's live starvation bound counts scheduling turns while a lane has ready work. Neither bound predicts elapsed time.

Use `--max-lead N` to recompute the memory minimum and map under a positive lead bound. Without it, the command finds the minimum cache across all orders.

Open the [interactive page](../results/trace/limits/index.html) from a local checkout, or use `--out` with a new filename to create your own copy. Adjust the slot budget to inspect the reachable region. Step through the verified path to see its peak so far. The command checks the result with both a forward and a reverse computation. Maps accept up to 250,000 progress cells and enforce additional input and memory bounds. A repeated path or a symlink is refused. The page contains counts, a closure order and a grid of minimum capacities, with no raw text, token IDs, expert IDs or file paths. The pattern can still identify a workload. Keep private maps local.

## Two requests, exact

This computation allows arbitrary ordering of the keys in a row. It never changes a key or skips a row. Each request must complete all of a row's work before starting its next row. A slot remains occupied as long as its weights are in use. With no reloads a key has to remain in memory from its first use through its last use.

Imagine marking the end of each row. The two requests can finish rows in any interleaving that keeps the order within each request. Even simultaneous completions can be marked one after the other, while their shared weights are still resident. Before each mark, each unfinished request has one current row. A state in the grid counts the rows already completed on the left and right.

1. Let **P** be the keys of completed rows and **F** those in rows strictly *after* each current row. Every key in both sets must remain resident. Call these the through keys.
2. To complete a current row **R**, every key of P or R that is also in F must occupy a slot at that instant. Even a key whose next use is immediately unlocked by this completion cannot be released before it. This counts keys as a union across requests.
3. A key whose occurrences are all in the current rows needs a transient slot. Such keys can use the same spare slot one at a time. If the key occurs on both sides, this is its only common grid cell. If all its occurrences are in one row of just one request, it can use any spare slot while that row is current. Check for a spare slot *between* ending old lifetimes and starting new ones.

These costs suffice. For a fixed path, each occurrence has a window from the previous row's completion to its own row's completion. Consider the earliest closing time and latest opening time among the windows of one key. If the earliest close precedes the latest opening, keep the key through all the intervening boundaries. Serve each occurrence at the later of the earliest close and its own opening. This lies within its window. Otherwise all the windows overlap. Use one transient opportunity in the intersection. Ending lifetimes run first, transient uses next and new lifetimes last. This realizes every row with only the counted slots.

The [solver](../bench/lifetime.py) minimizes the maximum of these costs over grid paths. It keeps three cases per cell. Either neither row, the left row or the right row has already received a transient opportunity. Only a row that was already open at the previous mark can have received one. At each step it can take a spare slot and process both rows' transient work, or skip that opportunity when allowed. It then retires a row and passes the other row's status forward. Save a two-bit choice for each case. The numerical recurrence uses two stripes, and the path costs one byte per grid cell. The time is proportional to the number of cells times the cost of a key-set operation.

For a lead limit the same computation excludes advances that exceed it. Once the minimum slot count is known, reverse the objectives. Exclude any transition that uses too many slots and minimize the maximum lead on the remaining paths. The unrestricted optimum in this second pass cannot exceed the requested lead, since the first pass already found a feasible path at that capacity.

The certificate uses `a` and `b` for closing a row of the first and second request respectively. An uppercase letter takes the transient opportunity before closing that row. A separate replay reconstructs individual accesses, recycles concrete slot numbers, checks all row dependencies and requires exactly one load per distinct key.

## Several requests

The [FIFO stack-up problem](https://arxiv.org/abs/1307.1915) connects ordered streams to directed pathwidth. Convoy has sets of ranks within a row. It needs no fixed order between those ranks. Here is the argument for that model.

Draw an arrow from key **u** to key **v** if one request has u in a strictly earlier row than v. Distinct occurrences may create arrows both ways. There are no self edges. Consider the actual order in which the keys are first used. At any cut let **B** be the earlier keys with an incoming arrow from a later key. Every member of B is still needed. As the first later key is brought into use, the cache needs at least the size of B plus one slot.

Conversely, take any ordering of keys. Give each key its ordinal position. Schedule an occurrence at the largest position among that key and every key in strictly earlier rows of the same request. Break ties in row order. An old key still used at step t has an incoming arrow from a key at position t or later. At most one new position is introduced at t. Delaying first use until it is legal can only shorten a key's interval. Thus the largest boundary count plus one suffices. The implementation replays the individual accesses to verify the slot count for any proposed improvement.

Three checks make this practical.

* In any subset of keys, take the one first used last. All its successors inside the subset must be resident at that instant. This gives a lower bound of one plus the minimum outgoing degree in that subset. Reversing the schedule gives the same argument for incoming degrees. The solver removes a minimum-degree key at a time and checks the strongest subset it found.
* Build a candidate order backwards, preferring the smallest resulting boundary. Try both directions. Keep a better result only after replaying the actual uses.
* If there is still a gap, search subsets of at most 64 keys with a budget of 20,000 states per wave. A search step adds a key to the front of the suffix. When this brings no new outside successor into B, it is safe to do first. Moving it earlier in the reverse search leaves every intervening boundary unchanged or smaller. Failed states form a certificate. The checker verifies every possible next key or the justification for a forced choice. Exhausting the budget leaves the unsupported part of the interval open.

The public prefix sweep needed this last search in 43 of 240 fixture cases. Larger inputs can return a range. The exact two-request grid is limited to 250,000 cells and a conservative bitset memory estimate. The graph checks run on up to 1,024 distinct keys. Beyond those limits the individual and aligned bounds still apply.

## Why this also says something about a small cache

Suppose a schedule uses S slots and pays for r reloads. Give every key it reloaded a separate permanent slot starting at that key's first use. There are at most r such keys. The modified schedule uses at most S + r slots and never reloads. If the proved threshold is at least T, the original schedule had to pay at least T − S reloads whenever that quantity is positive. Convoy combines this with the [two-request load bound](load-limits.md) and the [earlier cache bound](cache-bound.md).

## Check it

```sh
python3 -B -E -S tests/lifetime_paths.py
python3 -B -E -S bench/lifetime_report.py --check
python3 -B -E -S tests/slot_page.py
node tests/slot_page.mjs
```

The tests compare 1,100 small problems against direct enumeration of legal key dispatches. A separate subset search checks infeasibility immediately below the recorded thresholds and feasibility at them for all 272 public prefix cases. These include 32 prefixes of the two command-line examples in addition to the 240 fixture cases. The capacity pair uses an independent forward reachability check.
