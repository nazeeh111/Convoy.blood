# How sensitive are the timing results?

The [main report](REPORT.md) counts every response. This diagnostic compares Convoy to each alternative on matching task orders. It removes the same one repeat from both sides in turn and recomputes both the pooled rate and p95. No run is discarded from the main report.

A stable win means Convoy was faster in the full cell and in every such reduced cell. A stable loss uses the reverse test. A flip or tie includes all other cases. These are counts across the 16 concurrency levels. They are descriptive sensitivity checks. They supply no statistical confidence level and cannot control for unrelated machine activity.

| Scope | Control | Faster pairs | Median rate change | Stable wins | Stable losses | Flip or tie | Stable lower p95 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| engine | interleaved | 22/64 | -19.8% | 1 | 9 | 6 | 0 |
| engine | llama-batch | 0/64 | -91.1% | 0 | 16 | 0 | 0 |
| server | interleaved | 44/64 | +29.4% | 11 | 4 | 1 | 7 |
| server | llama-server | 3/64 | -58.1% | 0 | 16 | 0 | 0 |
| server | ollama | 9/64 | -51.4% | 0 | 14 | 2 | 0 |

The median is over the 16 full-cell percentage changes. Faster pairs count individual matched repeats. In the [per-cell CSV](sensitivity.csv), changes are fractions relative to the control. Positive task rate and negative p95 favor Convoy. All units and the CPU and HTTP boundaries follow the [benchmark protocol](../../docs/benchmark.md).
