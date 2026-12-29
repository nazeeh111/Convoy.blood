# What can timed counters prove about sharing?

These are lower bounds derived after collection. No router trace was enabled during timing. Every cell contains 4,608 decoder rank destinations. Up to 720 of those destinations belong to an emitted prefix shared with another answer in its block. The calculation treats every such prefix as ambiguous even if the corresponding requests never overlapped.

Each fresh shared load served at least two decoders. The next three columns count minimum numbers of loads with a diverged pair, decoder destinations with a diverged peer on a fresh load, and pairs of differing consumers. A pair can be counted again at another expert. The last column includes cache hits as well as misses.

[Derivation and checks](../../../docs/consumer-bounds.md) · [All bounds](consumers.csv) · [Timings](REPORT.md)

## At 16 agents

| Scope | Policy | Fresh shared loads | Diverged loads ≥ | Diverged uses ≥ | Differing pairs ≥ | Joint uses incl. hits ≥ |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| engine | convoy | 881 | 197 | 1,827 | 2,454 | 3,713 |
| engine | interleaved | 0 | 0 | 0 | 0 | 0 |
| engine | span4 | 717 | 98 | 1,369 | 1,858 | 3,488 |
| server | convoy | 884 | 180 | 2,099 | 3,133 | 3,983 |
| server | interleaved | 0 | 0 | 0 | 0 | 0 |
| server | span4 | 672 | 133 | 2,081 | 3,906 | 4,036 |

These counts depend on the runtime counter semantics, complete byte outputs and the Swatch graph geometry. They do not recover individual routing decisions, identify which clients shared a load or assign physical drive operations to a request.
