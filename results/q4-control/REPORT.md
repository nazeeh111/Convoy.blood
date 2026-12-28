# Q4_0 HTTP controls

How much does the result change when both policies use the same compute settings? The [design](../../docs/q4-control.md) fixes the prompt orders, four slots, single-key reads and zero grace. Each step changes one feature. The final comparison combines all three.

All 6,144 responses matched the expected answers. The rates use all elapsed time in four matched trials per cell. Changes below are the median of per-concurrency ratios for 8, 9, 10, 11, 12, 13, 14, 15, 16 agents. Lower loads and p95, and higher task rate, favor the candidate.

| Base → candidate | Loads | Tasks/h | p95 | Faster pairs |
| --- | ---: | ---: | ---: | ---: |
| worker → sync | -6.4% | +65.5% | -38.6% | 36/36 |
| sync → share | -15.6% | +7.3% | -0.003% | 20/36 |
| share → drain | -10.4% | -1.5% | +1.3% | 21/36 |
| worker → drain | -30.2% | +72.9% | -45.9% | 36/36 |

The sharing-only comparison passed the stated decision rule. The worker contrast covers both I/O overlap and the scheduling cost of a second thread. The final rate ratio factors into the three step ratios at each concurrency. There is no assumption of independent effects.

[Pooled results](server.csv) · [Every change](changes.csv) · [Trial data](trials.jsonl) · [Build and input digests](manifest.json)

| Agents | Arm | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Loads | Shared decode loads |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | worker | 12,747 | 770.6 | 14.4 | 884.60 | 0.0 | 3,656 | 0 |
| 1 | sync | 16,450 | 659.5 | 14.3 | 644.91 | 10.2 | 3,656 | 0 |
| 1 | share | 17,539 | 552.3 | 14.3 | 658.56 | 0.0 | 3,656 | 0 |
| 1 | drain | 15,797 | 580.5 | 14.4 | 693.60 | 0.0 | 3,656 | 0 |
| 4 | worker | 13,751 | 1,688.6 | 18.0 | 900.90 | 0.0 | 2,682 | 0 |
| 4 | sync | 17,701 | 1,345.8 | 18.0 | 659.63 | 0.0 | 2,828 | 0 |
| 4 | share | 18,674 | 1,217.9 | 18.0 | 565.68 | 0.0 | 2,710 | 245 |
| 4 | drain | 18,655 | 1,313.8 | 18.0 | 596.19 | 0.0 | 2,620 | 221 |
| 8 | worker | 14,179 | 2,990.8 | 22.8 | 804.50 | 0.0 | 2,370 | 0 |
| 8 | sync | 20,563 | 1,835.1 | 22.8 | 485.35 | 0.0 | 2,282 | 0 |
| 8 | share | 20,828 | 1,835.1 | 22.8 | 579.40 | 10.2 | 2,166 | 424 |
| 8 | drain | 22,407 | 1,894.2 | 23.0 | 486.76 | 0.0 | 1,959 | 429 |
| 12 | worker | 13,300 | 3,977.5 | 27.1 | 819.49 | 0.0 | 2,223 | 0 |
| 12 | sync | 28,297 | 2,488.0 | 27.2 | 402.35 | 0.0 | 2,077 | 0 |
| 12 | share | 24,260 | 2,436.0 | 27.6 | 506.21 | 0.0 | 1,740 | 535 |
| 12 | drain | 26,979 | 2,565.9 | 27.4 | 372.12 | 0.0 | 1,551 | 491 |
| 16 | worker | 13,415 | 6,683.7 | 31.8 | 898.32 | 10.2 | 2,238 | 0 |
| 16 | sync | 24,567 | 3,156.6 | 31.8 | 557.35 | 0.0 | 2,094 | 0 |
| 16 | share | 30,106 | 2,408.9 | 32.0 | 342.94 | 0.0 | 1,510 | 519 |
| 16 | drain | 27,272 | 2,439.8 | 31.7 | 412.13 | 0.0 | 1,402 | 525 |

SSD operations include the entire physical device. Zero process bytes can reflect ordinary file caching. The checkpoint fits in memory. Task rates here cannot establish a speedup on a larger model. A dash means unavailable or an undefined relative change.
