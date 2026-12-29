# Reusing the weight row on Apple Silicon

[Real route replay](research.md) found frequent requests for the same weight matrix. The [16-way load](swatch.md) shows this also occurs during actual decoding. The existing CPU path takes up to eight inputs at a time and calls GGML's dot product for each destination of each weight row. Even when a row stays in cache, each call loads those weights into vector registers again. This experiment tests whether sharing those vector loads helps.

## Candidate and limits

Use an ARM NEON register tile for full-precision expert matrices on Apple Silicon. Load four weights at a time and use them to update two to four independent outputs before advancing. Keep four vector accumulators per destination. Process blocks of 16 columns and combine accumulators 0 with 2, then 1 with 3, then the two partial sums before the horizontal reduction. This follows the operation order in the pinned [GGML F32 dot product](https://github.com/ggml-org/llama.cpp/blob/aa16847d7c49c1094d076dc8e1cdd2413b485a98/ggml/src/ggml-cpu/vec.cpp) and its [NEON definitions](https://github.com/ggml-org/llama.cpp/blob/aa16847d7c49c1094d076dc8e1cdd2413b485a98/ggml/src/ggml-cpu/simd-mappings.h). [Arm's introduction to matrix multiplication](https://developer.arm.com/community/arm-community-blogs/b/architectures-and-processors-blog/posts/matrix-matrix-multiplication-neon-sve-and-sme-compared) describes register reuse across output elements.

Keep the ordinary GGML code for singleton work, quantized or mixed-precision matrices, widths outside 64–4,096 or indivisible by 16 and unsupported builds. A single request with multiple token positions can also benefit from the tile. This is a compute experiment independent of the expert cache policy. It cannot reduce the number of logical loads for a fixed execution order.

## Tests and decision

Check every float against GGML by byte comparison, including mixed exponents, zeros, cancellation and shifted weights. Exercise tile widths 2 through 8, small odd row counts, the limits and intermediate widths. Guard unused output cells. Require exact agreement before any integration. Check fallback boundaries separately.

Time 64-row matrices of 64, 256, 1,024 and 4,096 columns against the original function-pointer dot-product loop, for each input count 2 through 8. Use 12 matched pairs with alternating order in each cell. Give both arms the same data and repetitions, warm the code and buffers, and retain all observations. Record elapsed wall time and scheduled thread CPU time separately. The latter measures work on this shared machine. Neither is an engine benchmark. Compare each pair using baseline time divided by candidate time.

For each input count take the median CPU ratio per shape, then the geometric mean over the four shapes. Only consider an opt-in path for counts with a geometric mean of at least 1.10, no shape below 0.98 and more than 24 of 48 CPU wins. Keep other counts on GGML. Require a live token and rank check through the actual inference path before offering that option. Keep the existing path as the default. Report any regressions, with separate engine and HTTP checks if the candidate qualifies.
