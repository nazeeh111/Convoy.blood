# Reusing the weight row on Apple Silicon

[Real route replay](research.md) found frequent requests for the same weight matrix. The [16-way load](swatch.md) shows this also occurs during actual decoding. The existing CPU path takes up to eight inputs at a time and calls GGML's dot product for each destination of each weight row. Even when a row stays in cache, each call loads those weights into vector registers again. This experiment tests whether sharing those vector loads helps.

## Candidate and limits

Use an ARM NEON register tile for full-precision expert matrices on Apple Silicon. Load four weights at a time and use them to update two to four independent outputs before advancing. Keep four vector accumulators per destination. Process blocks of 16 columns and combine accumulators 0 with 2, then 1 with 3, then the two partial sums before the horizontal reduction. This follows the operation order in the pinned [GGML F32 dot product](https://github.com/ggml-org/llama.cpp/blob/aa16847d7c49c1094d076dc8e1cdd2413b485a98/ggml/src/ggml-cpu/vec.cpp) and its [NEON definitions](https://github.com/ggml-org/llama.cpp/blob/aa16847d7c49c1094d076dc8e1cdd2413b485a98/ggml/src/ggml-cpu/simd-mappings.h). [Arm's introduction to matrix multiplication](https://developer.arm.com/community/arm-community-blogs/b/architectures-and-processors-blog/posts/matrix-matrix-multiplication-neon-sve-and-sme-compared) describes register reuse across output elements.

Keep the ordinary GGML code for singleton work, matrices stored in any other precision, widths outside 64–4,096 or indivisible by 16 and unsupported builds. A single request with multiple token positions can also benefit from the tile. This is a compute experiment independent of the expert cache policy. It cannot reduce the number of logical loads for a fixed execution order.

## Tests and decision

Check every float against GGML by byte comparison, including mixed exponents, zeros, cancellation and shifted weights. Exercise tile widths 2 through 8, small odd row counts, the limits and intermediate widths. Guard unused output cells. Require exact agreement before any integration. Check fallback boundaries separately.

Time 64-row matrices of 64, 256, 1,024 and 4,096 columns against the original function-pointer dot-product loop, for each input count 2 through 8. Use 12 matched pairs with alternating order in each cell. Give both arms the same data and repetitions, warm the code and buffers, and retain all observations. Record elapsed wall time and scheduled thread CPU time separately. The latter measures work on this shared machine. Neither is an engine benchmark. Compare each pair using baseline time divided by candidate time.

For each input count take the median CPU ratio per shape, then the geometric mean over the four shapes. Only consider an opt-in path for counts with a geometric mean of at least 1.10, no shape below 0.98 and more than 24 of 48 CPU wins. Keep other counts on GGML. Require a live token and rank check through the actual inference path before offering that option. Keep the existing path as the default. Report any regressions, with separate engine and HTTP checks if the candidate qualifies.

## Results

The [standalone comparison](../results/neon/REPORT.md) met the criteria for every input count from two through eight. Each count's geometric mean CPU time ratio was between 1.445 and 1.612. The register tile used less scheduled thread time in **331 of 336 pairs** and less elapsed time in 227. The medians of the elapsed-time ratios ranged from 1.034 to 4.801 and the tile lost 109 individual elapsed-time comparisons. Prefer the CPU measurements for the cost of the kernel. The [raw values](../results/neon/trials.csv) retain both clocks.

The numerical suite compared 299,880 outputs bit for bit, across 8,568 cases and 49 fallback checks. Each case keeps guards around the active output and checks every unused lane. Weight offsets include 1, 3, 7 and 15 bytes. The routine uses byte loads for the weight matrix. Each input remains a separate vector and each result goes to its original destination. No input or result is shared across conversations.

The [post-integration run](../results/neon/cases.json) exercised 15 generated GGUFs, two engine policies and 30 streamed answers across the three [supported graph families](model-coverage.md). Both policies matched 40,325 selected ranks and 644 token IDs against the [same independent routes](../results/graphs/cases.routes.jsonl). Only the three F32 graphs executed NEON projections. The two engine passes recorded 25,593 projected vectors in the new kernel and HTTP recorded 2,493. All other expert storage types stayed on GGML. For one lane the verifier can compute the exact projection count from the routed IDs, including singleton remainders in the eight-input loop. The one-token, one-lane check also confirms the all-singleton path runs entirely on GGML.

The standalone test linked the native library before integration. The graph test records the rebuilt library. Each artifact has its own fingerprint. A register tile affects only the matrix projections. Scheduling, memory copies, activation functions and sampling can dominate a complete request.

## End-to-end decision

The [matched Swatch trials](runtime-comparison.md) met the decision rule for HTTP and missed it for the engine. With grouped transfers, enabling the kernel raised the median task rate over 8–16 agents by 10.9% on HTTP and 8.7% in the direct engine. Engine p95 rose 3.0% and only 17 of 36 matched engine blocks were faster. Performance varied by concurrency. At 16 HTTP agents the kernel reduced throughput by 11.2%. Keep it opt-in and test on the intended workload.

## Use and reproduce

Use `--f32-neon` with `--mode convoy` or `--mode interleaved`. Check availability before allocating a context. A build lacking the matching kernel rejects an explicit request. Modes that never request the flag keep the existing path. The independent mmap reference owns its own kernels. The following assumes that Convoy, the independent llama.cpp engine and Cues have been built.

```sh
./convoy inspect --model examples/cues.gguf --f32-neon
./convoy serve --model examples/cues.gguf --lanes 4 --ctx 256 --f32-neon
```

In a separate session, `GET /metrics` reports `f32_neon` and `neon_vectors`. The second field counts an input vector once for each eligible matrix projection. Three projections are possible for each routed destination. A zero count can mean all the work was ineligible. The count may change with request timing.

```sh
make neon-bench
make neon-check
python3 -B -E -S tests/neon.py results/neon
python3 -B -E -S tests/graph_evidence.py results/neon/cases.json
```

The first command uses a fresh `build/runs/neon` directory. For another run use `python3 bench/neon.py build/runs/neon-repeat --measure` with an empty output directory. The second uses the live model and creates one small temporary graph variant at a time. The two offline commands need only the tracked files.
