# How stable was the tuning choice?

**3 of 7** settings stayed the same in all four reduced comparisons. Each candidate ran twice at one agent and twice at eight, on the eight calibration cues. The full choice maximizes the geometric mean task rate across these four blocks. Lead is the relative advantage over the second-ranked candidate on that score.

Drop the same block for every candidate in turn, then select again. A heading such as 1 / 2 means dropping the second run at one agent. This is a sensitivity check, not a confidence interval. The [timed measurements](REPORT.md) use the original full choices throughout. No alternative was selected using evaluation answers.

| Scope | Implementation | Choices | Selected | Lead | Same |
| --- | --- | ---: | --- | ---: | ---: |
| engine | convoy | 10 | `4-0-pipe-planes` | +5.2% | 2/4 |
| engine | interleaved | 2 | `4-0-sync` | +129.3% | 4/4 |
| engine | llama-batch | 4 | `1-unified` | +213.9% | 3/4 |
| server | convoy | 10 | `4-0-pipe-planes` | +19.3% | 2/4 |
| server | interleaved | 2 | `4-0-sync` | +25.2% | 3/4 |
| server | llama-server | 4 | `1-unified` | +335.4% | 4/4 |
| server | ollama | 3 | `1` | +1799.7% | 4/4 |

## Choice after leaving out a block

| Scope | Implementation | 1 / 1 | 1 / 2 | 8 / 1 | 8 / 2 |
| --- | --- | --- | --- | --- | --- |
| engine | convoy | `4-0-pipe-planes` | `4-0-pipe-planes` | `4-0-sync` | `4-0-sync` |
| engine | interleaved | `4-0-sync` | `4-0-sync` | `4-0-sync` | `4-0-sync` |
| engine | llama-batch | `1-unified` | `1-unified` | `1-unified` | `4-unified` |
| server | convoy | `4-100-sync-span` | `4-0-pipe-planes` | `4-0-pipe-planes` | `4-100-sync-span` |
| server | interleaved | `4-0-sync` | `4-0-sync` | `4-0-pipe` | `4-0-sync` |
| server | llama-server | `1-unified` | `1-unified` | `1-unified` | `1-unified` |
| server | ollama | `1` | `1` | `1` | `1` |

[Candidate timings](tuning.jsonl) · [Numeric table](calibration.csv) · [Separate sensitivity of the timed results](SENSITIVITY.md)
