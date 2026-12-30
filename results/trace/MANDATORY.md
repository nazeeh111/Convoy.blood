# Exact expert loads at fixed wave boundaries

Replayed 918 positive-capacity cases from the [original grid](waves.csv). The earlier calculation allowed bypass and underestimated the minimum in 378 cases. The independent gap bound and the explicit slot schedule agreed in 775 cases. The [exchange argument](../../docs/wave-optimum.md) also covers cases where those two numbers differ.

The largest bypass discrepancy was 21 loads on OLMoE with 1 agent, starting at request index 34 with 8 slots. Indexing starts at zero.

Counts below pool disjoint cohorts at the indicated concurrency. Start skew is measured in graph rows. LRU is the original per-wave deduplicated traversal. The savings percentage uses that LRU column as denominator. An offline optimum has future knowledge and ignores elapsed time. A different order of waves can change both the demand and the optimum.

| Model | Agents | Start | Slots | LRU | Bypass | Compulsory | Most LRU loads removable |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| OLMoE | 1 | aligned | 8 | 147,456 | 138,554 | 139,157 | 5.63% |
| OLMoE | 1 | aligned | 64 | 147,456 | 85,558 | 85,630 | 41.93% |
| OLMoE | 1 | aligned | 256 | 63,037 | 38,434 | 38,446 | 39.01% |
| OLMoE | 4 | aligned | 8 | 111,568 | 109,336 | 109,480 | 1.87% |
| OLMoE | 4 | aligned | 64 | 111,568 | 93,712 | 93,712 | 16.00% |
| OLMoE | 4 | aligned | 256 | 111,568 | 44,729 | 44,729 | 59.91% |
| OLMoE | 4 | staggered | 8 | 138,907 | 130,509 | 130,513 | 6.04% |
| OLMoE | 4 | staggered | 64 | 134,959 | 97,377 | 97,377 | 27.85% |
| OLMoE | 4 | staggered | 256 | 109,497 | 45,382 | 45,382 | 58.55% |
| OLMoE | 16 | aligned | 8 | 49,540 | 49,044 | 49,076 | 0.94% |
| OLMoE | 16 | aligned | 64 | 49,540 | 45,572 | 45,572 | 8.01% |
| OLMoE | 16 | aligned | 256 | 49,540 | 33,668 | 33,668 | 32.04% |
| OLMoE | 16 | staggered | 8 | 131,070 | 122,712 | 122,712 | 6.38% |
| OLMoE | 16 | staggered | 64 | 130,802 | 86,174 | 86,174 | 34.12% |
| OLMoE | 16 | staggered | 256 | 92,577 | 41,981 | 41,981 | 54.65% |
| Granite | 1 | aligned | 8 | 27,648 | 26,592 | 26,644 | 3.63% |
| Granite | 1 | aligned | 64 | 27,648 | 19,909 | 19,924 | 27.94% |
| Granite | 1 | aligned | 192 | 18,842 | 11,367 | 11,372 | 39.65% |
| Granite | 4 | aligned | 8 | 15,783 | 15,519 | 15,531 | 1.60% |
| Granite | 4 | aligned | 64 | 15,783 | 13,671 | 13,671 | 13.38% |
| Granite | 4 | aligned | 192 | 15,783 | 9,517 | 9,517 | 39.70% |
| Granite | 4 | staggered | 8 | 27,648 | 26,215 | 26,221 | 5.16% |
| Granite | 4 | staggered | 64 | 27,586 | 18,167 | 18,167 | 34.14% |
| Granite | 4 | staggered | 192 | 19,278 | 9,995 | 9,995 | 48.15% |
| Granite | 12 | aligned | 8 | 7,806 | 7,718 | 7,722 | 1.08% |
| Granite | 12 | aligned | 64 | 7,806 | 7,102 | 7,102 | 9.02% |
| Granite | 12 | aligned | 192 | 7,806 | 5,694 | 5,694 | 27.06% |
| Granite | 12 | staggered | 8 | 27,648 | 25,248 | 25,248 | 8.68% |
| Granite | 12 | staggered | 64 | 27,505 | 16,992 | 16,992 | 38.22% |
| Granite | 12 | staggered | 192 | 19,325 | 9,403 | 9,403 | 51.34% |

[All cohorts](mandatory.csv) · [Source revisions](sources.json)
