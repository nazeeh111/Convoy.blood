# Reusing weights in NEON registers

All 299,880 test outputs matched the pinned GGML dot product bit for bit. The check covered 8,568 cases and 49 fallback conditions. Measurements used Apple clang version 21.0.0 (clang-2100.4.1.1) on arm64 Darwin 27.3.0.

The table reports median ratios of GGML time to tile time for 12 matched pairs per cell. A value above one favors the tile. CPU counts scheduled time on the calling thread. Wall time includes interruptions. The model, router, disk and HTTP stack are outside these measurements.

[Protocol](../../docs/neon.md) · [Every pair](trials.csv) · [Build record](manifest.json)

## CPU time

| Inputs | 64 cols | 256 | 1,024 | 4,096 | Geometric mean | Faster pairs | Qualifies |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 2 | 1.811 | 1.458 | 1.264 | 1.306 | 1.445 | 46/48 | yes |
| 3 | 1.950 | 1.453 | 1.487 | 1.604 | 1.612 | 48/48 | yes |
| 4 | 1.991 | 1.579 | 1.432 | 1.442 | 1.596 | 47/48 | yes |
| 5 | 1.756 | 1.449 | 1.411 | 1.224 | 1.448 | 48/48 | yes |
| 6 | 1.871 | 1.574 | 1.447 | 1.266 | 1.524 | 47/48 | yes |
| 7 | 1.930 | 1.543 | 1.479 | 1.291 | 1.544 | 48/48 | yes |
| 8 | 1.820 | 1.624 | 1.495 | 1.220 | 1.524 | 47/48 | yes |

## Elapsed time

| Inputs | 64 cols | 256 | 1,024 | 4,096 | Faster pairs |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 2 | 1.601 | 1.187 | 1.419 | 1.313 | 32/48 |
| 3 | 3.044 | 1.967 | 2.568 | 1.498 | 34/48 |
| 4 | 2.134 | 1.573 | 1.454 | 1.352 | 30/48 |
| 5 | 1.968 | 1.527 | 1.377 | 1.383 | 30/48 |
| 6 | 4.555 | 1.627 | 1.034 | 1.267 | 33/48 |
| 7 | 2.983 | 1.638 | 1.492 | 1.895 | 35/48 |
| 8 | 2.761 | 4.801 | 1.609 | 1.034 | 33/48 |

The input counts meeting the CPU criteria were **2, 3, 4, 5, 6, 7, 8**. These ratios apply to full-precision matrix projections with resident input buffers. They cannot establish an end-to-end throughput benefit.
