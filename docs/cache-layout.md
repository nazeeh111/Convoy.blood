# Reading into tensor planes

The [range experiment](range-experiment.md) found that a single vectored file operation can still touch multiple pages per destination buffer. On the test Mac, each expert matrix in Cues is 16 KiB, the same size as a virtual memory page. Each matrix starts partway through a page. In the [same-offset probe](../results/ranges/probe.json), reading four such slices into separate destinations cost two process disk bytes per payload byte. Reading them into one contiguous destination cost 1.25. This motivated a different arrangement of the existing buffers.

## What moves

The GGUF stays unchanged. Four normal cache slots have the following logical contents. Each letter is a matrix, and the number is the resident slot index. G is gate, U is up and D is down.

```text
slots     G0 U0 D0 | G1 U1 D1 | G2 U2 D2 | G3 U3 D3
planes    G0 G1 G2 G3 | U0 U1 U2 U3 | D0 D1 D2 D3
```

For a selected file range, Blood sorts only the already chosen destination slot IDs after using the old resident values. The set of victims, expert ID order, cache admission order, key-to-slot map, layer identity, token and rank remain explicit. No extra expert is prefetched. The native read primitive combines adjacent regions belonging to the same allocation. It uses one positional read for a fully contiguous range and a vector of runs otherwise. The compute kernel takes three separate matrix pointers and consumes the original bytes directly.

## Why live neighbors stay valid

A plane boundary is legal only at a byte offset that ends a matrix in **every** layer. A cache with N slots of S bytes has a backing allocation of N times S bytes. A band starting at L and ending at H occupies the byte interval from N times L up to, but excluding, N times H. Slot i owns the i-th block of H minus L bytes in that interval. These blocks are disjoint, and consecutive bands meet exactly. The layout permutes addresses while preserving the byte budget. Slots keep their addresses across fills. Replacing one slot cannot move a neighbor's data.

The implementation uses only aligned common cuts. If layer quantization changes the lengths of some matrices, the boundaries that remain valid still work. A narrower matrix may leave unused space at the end of its slot. The read covers only the actual matrix. Without a common cut, the loader falls back to ordinary separate slots. The `cache_bands` counter reports the number of physical bands. The configured layout alone cannot establish that a single read reached multiple slots.

## What to measure

Use `--cache-layout planes --read-span 4 --slots 4` to request this layout. The default is `--cache-layout slots`. The two layouts use identical weight budgets and the same scheduling policy. With the 1.5 MB Cues file this means 196,608 bytes for four resident experts.

The `io_segments` counter counts the destination regions submitted across the positional reads. `contiguous_reads` counts calls where two or more remaining matrix slices became one contiguous destination. Divide process disk bytes by logical expert bytes to isolate the effect of file alignment from changes in the number of chosen experts. Also compare completed tasks, latency, and process disk bytes per accepted token. Device counts remain machine-wide. A process byte ratio is undefined if no payload was requested. A relative reduction is undefined if the control count was zero.

The [matched runner](../bench/layouts.py) uses four repetitions per cell, the same input order within each pair, four slots and a four-key cap. It alternates which layout goes first. The primary metric is process bytes per logical payload byte at eight through 16 agents, with F_NOCACHE requested. A drop in the primary metric alone is insufficient for a performance recommendation. Check task rate, p95, memory and the ordinary-cache control as well.

```sh
python3 bench/layouts.py build/runs/layout-disk --uncached
python3 bench/layouts.py build/runs/layout-cache --agents 1 4 8 16
python3 tests/span_parity.py --cache-layout planes
python3 tests/quantized.py --cache-layout planes
python3 tests/conversations.py --read-span 4 --cache-layout planes
```

For a constrained Mac use `--min-free-percent 16 --reserve-gib 40` on the timing runner to pause before starting another process under pressure. The percentage is the value returned by the system memory-pressure utility. The guards are scheduling checks. They do not impose a hard memory limit. Rerun the same command to resume after checking load. Existing measurements are verified before appending. The original two-slot study and the four-slot range experiment are distinct comparisons. Do not divide rates from different studies to estimate a layout effect.


## Results on Apple M4

The comparison includes [a resumed run](../results/layout/disk/REPORT.md), [a fresh uninterrupted replication](../results/layout/confirm/REPORT.md) and [the ordinary-cache control](../results/layout/cache/REPORT.md). All 13,824 responses matched their targets. Both disk runs used matching executable and harness digests, identical trial order, prompt permutations and thresholds. The first run paused after trials 56, 73 and 79 for memory pressure. Two pairs crossed pauses. The second used a fresh output directory and ran without a pause. Keep both sets of observations.

| Relative change at 8–16 agents | First engine | Repeat engine | First HTTP | Repeat HTTP |
| --- | ---: | ---: | ---: | ---: |
| Process disk bytes per payload byte | −26.3% | −26.4% | −27.7% | −27.6% |
| Process disk bytes per accepted token | −22.3% | −27.0% | −28.4% | −27.9% |
| Tasks per hour | +57.2% | +2.6% | +19.5% | +4.9% |
| p95 latency | −36.7% | +0.7% | −22.7% | −10.5% |
| Faster pairs | 24/36 | 18/36 | 22/36 | 18/36 |

The effect on billed bytes reproduced. The size of the timing improvement did not. The control recorded zero process disk bytes in all 64 cached trials. Even among the 256 trials in the resumed run with F_NOCACHE, 21 were charged zero bytes. The uninterrupted repeat had no zero-byte trials. The report retains zeroes. File-system hints and device-wide activity cannot establish physical flash savings attributable to this application.

Choose planes when reducing OS-accounted read amplification is useful and the checkpoint has compatible plane boundaries. Test on the intended machine. The default remains separate slots. The [quantization check](../results/layout/quantized.json) exercises a fallback when the three layers have incompatible intermediate boundaries. The [21-trial route audit](../results/layout/parity.json) compares the same reference fingerprint as the original four-slot run. The [multi-turn](../results/layout/conversations.json), [Python](../results/layout/python.json) and [JavaScript](../results/layout/javascript.json) runs exercise the HTTP implementation.

Run `python3 tests/layout_results.py` without model weights to verify the two disk reports, ordinary-cache report, and matching fingerprints.
