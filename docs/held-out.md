# Does reversed eviction order survive a changing schedule?

The [first two planned cache policies](retention.md) both failed their four-cell screening rule. A control that counted once per dispatch and broke ties by most recent use did better. This experiment tests that control on previously unused generated positions and lets the timing change the subsequent demands. It does not replace the failed results. The prompts and model are shared with the earlier study. This is a holdout in time only.

## Freeze the input and comparison

Use OLMoE only. Granite has no remaining suffix of the requested length. Count generated positions from zero. The [original replay](research.md) used positions 4 through 35. Take positions 36 through 67 inclusive, keeping only requests with all 32 positions. Keep the first 32 eligible requests in the original order. Split them into disjoint consecutive cohorts at each concurrency. Start every simulation cold. Do not transfer history from the earlier suffix. Record the selected request indices and a digest of their ordered routes.

Use the [existing event simulation](sweep.md), including real ranked expert IDs, independent graph progress, grouping the keys that are ready, serving eviction victims before overwriting them and joining arrivals during reads. A row becomes visible only when its graph reaches the layer. Use the same cost coefficients, start offsets, delay rules, rank computation and turn bounds in both arms.

Compare shared LRU with one fixed alternative. Use the byte counters and one-unit increment from the original experiment. Halve every 1,024 dispatches. A dispatched hit, a pre-eviction assist and a loaded expert each count once independent of the number of ranks they complete. On a miss reserve all victims before any assist, choosing the smallest counters and breaking ties by **most recently used** first. Fill free slots first. Touch new keys in file order. No frequency data enters owner selection or routing.

## Outcomes specified before replay

Primary settings use both 16-request cohorts, 64 slots, maximum width four, burst and staggered starts, each under cyclic and 32-turn layer-ordered service. Sum counts over cohorts. To warrant a live trial the fixed alternative must use at least 5% fewer loads in **each** of the four cells, with no more than a 5% increase in the slowest simulated completion in any cell. Compare the maximum duration over both cohorts. Do not choose another candidate using this suffix.

Also show staggered, cyclic service with one, four and eight requests at 64 slots. At sixteen requests vary the slot count to eight, then separately set the width to one at 64 slots. Report exact loads, ranges, total service units, maximum duration, worst turn gap and rank counts. These are simulated work units, without an estimate of cache bookkeeping cost. They cannot establish a wall-clock gain or device read reduction.
