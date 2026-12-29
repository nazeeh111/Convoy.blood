# What can timed counters prove about sharing?

These are lower bounds derived after collection. No router trace was enabled during timing. Every cell contains 4,608 decoder rank destinations. Up to 720 of those destinations belong to an emitted prefix shared with another answer in its block. The calculation treats every such prefix as ambiguous even if the corresponding requests never overlapped.

Each fresh shared load served at least two decoders. The next three columns count minimum numbers of loads with a diverged pair, decoder destinations with a diverged peer on a fresh load, and pairs of differing consumers. A pair can be counted again at another expert. The last column includes cache hits as well as misses.

[Derivation and checks](../../docs/consumer-bounds.md) · [All bounds](consumers.csv) · [Timings](REPORT.md)

## At 16 agents

| Scope | Policy | Fresh shared loads | Diverged loads ≥ | Diverged uses ≥ | Differing pairs ≥ | Joint uses incl. hits ≥ |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| engine | grouped | 671 | 95 | 1,401 | 2,076 | 3,586 |
| engine | grouped-neon | 713 | 118 | 1,734 | 2,765 | 3,748 |
| engine | interleaved | 0 | 0 | 0 | 0 | 0 |
| engine | interleaved-neon | 0 | 0 | 0 | 0 | 0 |
| engine | single | 823 | 168 | 2,051 | 3,223 | 3,854 |
| engine | single-neon | 905 | 203 | 2,039 | 2,864 | 3,906 |
| server | grouped | 668 | 128 | 1,923 | 3,464 | 4,001 |
| server | grouped-neon | 675 | 130 | 2,062 | 3,817 | 3,974 |
| server | interleaved | 0 | 0 | 0 | 0 | 0 |
| server | interleaved-neon | 0 | 0 | 0 | 0 | 0 |
| server | single | 868 | 178 | 2,209 | 3,489 | 4,033 |
| server | single-neon | 832 | 174 | 2,165 | 3,477 | 4,048 |

## Which inputs could have used the NEON tile?

Each cell below contains 36,096 destinations across prefill and decode. One destination counts once after all three projections. Interleaving can tile many inputs within a single prompt. Only a joint dispatch can tile decoder work. The last column lower-bounds the intersection of tiled decoder work and fresh loads with a diverged peer. It does not assert that the two consumers occupied the same register tile.

| Scope | Policy at 16 agents | All tiled uses | Decoder uses in tiles | Tiled uses with a diverged peer ≥ |
| --- | --- | ---: | ---: | ---: |
| engine | grouped-neon | 35,358 | 3,870–4,608 | 996 |
| engine | interleaved-neon | 30,926 | 0–0 | 0 |
| engine | single-neon | 35,472 | 3,984–4,608 | 1,415 |
| server | grouped-neon | 35,511 | 4,023–4,608 | 1,477 |
| server | interleaved-neon | 30,926 | 0–0 | 0 |
| server | single-neon | 35,567 | 4,079–4,608 | 1,636 |

These counts depend on the runtime counter semantics, complete byte outputs and the Swatch graph geometry. They do not recover individual routing decisions, identify which clients shared a load or assign physical drive operations to a request.
