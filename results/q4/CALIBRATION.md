# How stable was the tuning choice?

**5 of 7** settings stayed the same in all four reduced comparisons. Each candidate ran twice at one agent and twice at eight, on the eight calibration cues. The full choice maximizes the geometric mean task rate across these four blocks. Lead is the relative advantage over the second-ranked candidate on that score.

Drop the same block for every candidate in turn, then select again. A heading such as 1 / 2 means dropping the second run at one agent. This is a sensitivity check, not a confidence interval. The [timed measurements](REPORT.md) use the original full choices throughout. No alternative was selected using evaluation answers.

| Scope | Implementation | Choices | Selected | Lead | Same |
| --- | --- | ---: | --- | ---: | ---: |
| engine | convoy | 10 | `4-100-sync-span` | +7.2% | 2/4 |
| engine | interleaved | 2 | `4-0-sync` | +24.4% | 4/4 |
| engine | llama-batch | 4 | `1-unified` | +2207.0% | 4/4 |
| server | convoy | 10 | `4-0-sync-drain` | +100.2% | 4/4 |
| server | interleaved | 2 | `4-0-pipe` | +19.7% | 3/4 |
| server | llama-server | 4 | `1-unified` | +2093.5% | 4/4 |
| server | ollama | 3 | `1` | +2032.8% | 4/4 |

## Choice after leaving out a block

| Scope | Implementation | 1 / 1 | 1 / 2 | 8 / 1 | 8 / 2 |
| --- | --- | --- | --- | --- | --- |
| engine | convoy | `4-0-sync` | `4-100-sync-span` | `4-0-sync` | `4-100-sync-span` |
| engine | interleaved | `4-0-sync` | `4-0-sync` | `4-0-sync` | `4-0-sync` |
| engine | llama-batch | `1-unified` | `1-unified` | `1-unified` | `1-unified` |
| server | convoy | `4-0-sync-drain` | `4-0-sync-drain` | `4-0-sync-drain` | `4-0-sync-drain` |
| server | interleaved | `4-0-sync` | `4-0-pipe` | `4-0-pipe` | `4-0-pipe` |
| server | llama-server | `1-unified` | `1-unified` | `1-unified` | `1-unified` |
| server | ollama | `1` | `1` | `1` | `1` |

[Candidate timings](tuning.jsonl) · [Numeric table](calibration.csv) · [Separate sensitivity of the timed results](SENSITIVITY.md)
