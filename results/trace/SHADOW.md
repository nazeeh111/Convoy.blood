# Preserving the control load budget

The shadow policy saved at least 10% of logical loads in **3 of 4** primary cells. It missed the requirement for a live test.

An interleaved owner turns to a resident key first. Shadow preserves that order and lets other lanes use the same weights immediately. When their own turns arrive, it updates the control's cache metadata without recomputing finished work. Eager sharing releases completed rows immediately and can alter the next sequence of layer arrivals.

[Design and proof](../../docs/shadow.md) · [All 480 profiles](shadow.csv) · [Simulator](../../bench/shadow.py) · [Independent tests](../../tests/shadow.py)

## Maximum concurrent requests

The four primary comparisons are OLMoE and Granite with eight slots and both arrival patterns. Swatch adds multi-position prefill. Each value pools whole cohorts. The savings column compares shadow with interleaving. The late column counts real loads on hits to an empty control tag.

| Source | Lanes | Arrival | Slots | Private loads | Shadow loads | Saved | Eager loads | Skipped turns | Late |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| granite | 12 | staggered | 1 | 26,319 | 21,118 | 19.8% | 22,364 | 6,530 | 498 |
| granite | 12 | together | 1 | 19,530 | 7,806 | 60.0% | 20,277 | 19,842 | 0 |
| granite | 12 | staggered | 4 | 24,877 | 20,939 | 15.8% | 21,869 | 6,696 | 427 |
| granite | 12 | together | 4 | 11,157 | 7,806 | 30.0% | 20,650 | 19,842 | 0 |
| granite | 12 | staggered | 8 | 20,583 | 20,179 | 2.0% | 22,054 | 7,119 | 140 |
| granite | 12 | together | 8 | 8,954 | 7,806 | 12.8% | 21,296 | 19,842 | 0 |
| granite | 12 | staggered | 32 | 17,274 | 17,176 | 0.6% | 21,047 | 6,800 | 86 |
| granite | 12 | together | 32 | 7,806 | 7,806 | 0.0% | 19,242 | 19,842 | 0 |
| olmoe | 16 | staggered | 1 | 127,112 | 92,813 | 27.0% | 110,425 | 38,258 | 1,284 |
| olmoe | 16 | together | 1 | 114,895 | 49,540 | 56.9% | 109,009 | 81,532 | 0 |
| olmoe | 16 | staggered | 4 | 111,180 | 91,217 | 18.0% | 110,769 | 39,815 | 1,759 |
| olmoe | 16 | together | 4 | 78,986 | 49,540 | 37.3% | 108,973 | 81,532 | 0 |
| olmoe | 16 | staggered | 8 | 101,069 | 89,978 | 11.0% | 111,406 | 40,561 | 1,936 |
| olmoe | 16 | together | 8 | 62,201 | 49,540 | 20.4% | 108,825 | 81,532 | 0 |
| olmoe | 16 | staggered | 32 | 80,510 | 79,117 | 1.7% | 105,992 | 40,558 | 317 |
| olmoe | 16 | together | 32 | 50,127 | 49,540 | 1.2% | 105,932 | 81,532 | 0 |
| swatch | 16 | staggered | 1 | 4,816 | 1,560 | 67.6% | 1,867 | 5,340 | 26 |
| swatch | 16 | together | 1 | 1,893 | 841 | 55.6% | 1,245 | 6,068 | 0 |
| swatch | 16 | staggered | 4 | 1,527 | 1,159 | 24.1% | 1,630 | 5,372 | 156 |
| swatch | 16 | together | 4 | 859 | 805 | 6.3% | 1,172 | 6,068 | 1 |
| swatch | 16 | staggered | 8 | 819 | 806 | 1.6% | 1,143 | 5,364 | 16 |
| swatch | 16 | together | 8 | 790 | 790 | 0.0% | 927 | 6,068 | 0 |
| swatch | 16 | staggered | 32 | 186 | 186 | 0.0% | 186 | 5,348 | 0 |
| swatch | 16 | together | 32 | 186 | 186 | 0.0% | 186 | 6,068 | 0 |

## When preserving order costs work

Across the 96 multi-lane comparisons, shadow reduced loads relative to interleaving in 51 and tied in 45. Shadow needed more loads than eager sharing in 10. Eager sharing exceeded interleaving in 50. The one-lane checks agree exactly.

Every shadow turn still pays for scheduling, even if the key has already been applied. The maximum number of turns from row admission to release was 128 for shadow and 128 for eager sharing. An owner turn can consist of a metadata update, a cache hit or a full expert transfer. Turn counts do not predict latency.

The prefix guarantee compares policies with the same admitted rows and the same control decisions. The replay checks this reference by reference. Independent live runs need not share arrival timing. These measurements count logical expert groups, not physical device operations.

## Extra test of eviction-time service

On the same private turns, the drain policy completed waiting work just before replacing a loaded slot. Its load count equaled the [independent lower bound](../../docs/shadow-windows.md) in every cohort. The bound fixes admissions, tag lifetimes and private deadlines. The eager policy changes these conditions. The original decision above uses plain shadow only.

| Source | Lanes | Arrival | Slots | Shadow | Minimum | Saved by draining | Eviction dispatches |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| granite | 12 | staggered | 4 | 20,939 | 20,664 | 275 | 470 |
| granite | 12 | together | 4 | 7,806 | 7,806 | 0 | 0 |
| granite | 12 | staggered | 8 | 20,179 | 19,323 | 856 | 1,523 |
| granite | 12 | together | 8 | 7,806 | 7,806 | 0 | 0 |
| olmoe | 16 | staggered | 4 | 91,217 | 89,733 | 1,484 | 2,513 |
| olmoe | 16 | together | 4 | 49,540 | 49,540 | 0 | 0 |
| olmoe | 16 | staggered | 8 | 89,978 | 86,992 | 2,986 | 5,112 |
| olmoe | 16 | together | 8 | 49,540 | 49,540 | 0 | 0 |
| swatch | 16 | staggered | 4 | 1,159 | 1,058 | 101 | 282 |
| swatch | 16 | together | 4 | 805 | 803 | 2 | 2 |
| swatch | 16 | staggered | 8 | 806 | 761 | 45 | 138 |
| swatch | 16 | together | 8 | 790 | 781 | 9 | 96 |

Draining reduced loads in 37 of 96 multi-lane cells. An eviction dispatch can retire several pending uses. It may also move work that would otherwise have hit a later loaded tag. The bound column is blank for eager sharing.
