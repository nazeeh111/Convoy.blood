# Layer order under asynchronous arrivals

All 162 configurations use recorded top-k routes and simulated timing. They compare scheduling decisions, with no weights, model quality or SSD measurements. Lower counts or durations favor layer order. One range refers to one matrix. See [the design and service bound](../../docs/sweep.md) and [all counters](sweep.csv).

## Primary staggered comparison

Both policies have eight slots and a four-expert span. The challenger permits 32 turns before a parked row becomes urgent. The slowest column compares the largest modeled request duration over all disjoint groups at that setting. Gap is the largest number of owner turns between opportunities that actually serve a parked request.

| Model | Lanes | Cyclic fetches | Sweep fetches | Fetches | Ranges | Elapsed units | Slowest | Gap, cyclic → sweep |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| olmoe | 1 | 147,456 | 147,456 | +0.0% | +0.0% | +0.0% | +0.0% | 1 → 1 |
| olmoe | 4 | 138,751 | 147,456 | +6.3% | +11.1% | +7.3% | +2.2% | 4 → 24 |
| olmoe | 8 | 111,497 | 76,356 | -31.5% | -55.6% | -36.5% | -36.7% | 8 → 36 |
| olmoe | 12 | 121,305 | 68,488 | -43.5% | -69.0% | -48.0% | -47.7% | 12 → 35 |
| olmoe | 16 | 102,833 | 50,252 | -51.1% | -74.9% | -54.4% | -54.1% | 16 → 35 |
| granite | 1 | 27,648 | 27,648 | +0.0% | +0.0% | +0.0% | +0.0% | 1 → 1 |
| granite | 4 | 25,832 | 27,648 | +7.0% | +11.2% | +7.6% | +0.2% | 4 → 23 |
| granite | 8 | 14,326 | 7,526 | -47.5% | -64.8% | -49.0% | -49.3% | 8 → 34 |
| granite | 12 | 19,783 | 8,156 | -58.8% | -76.8% | -59.3% | -59.3% | 12 → 35 |

The predeclared condition for a live experiment passed.
The condition compares payload load count and modeled elapsed work at each model's largest concurrency. The four-lane comparison can behave differently.

## Sensitivity at the maximum concurrency

Each row compares against a cyclic owner with matching slots, width and delay profile. The last column counts turns where the age rule took precedence, even if both rules would have selected the same request.

| Model | Profile | Slots | Width | Urgent after | Fetches | Ranges | Elapsed units | Slowest | Urgent turns |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| olmoe | burst | 8 | 4 | 32 | -50.9% | -75.2% | -54.3% | -54.4% | 0.0% |
| olmoe | stagger | 8 | 4 | 32 | -51.1% | -74.9% | -54.4% | -54.1% | 0.4% |
| olmoe | cheap | 8 | 4 | 32 | -32.6% | -48.3% | -19.9% | -18.5% | 5.7% |
| olmoe | slow_graph | 8 | 4 | 32 | -23.8% | -36.4% | -26.2% | -19.2% | 9.8% |
| olmoe | stagger | 8 | 4 | 8 | -39.8% | -59.3% | -42.6% | -39.4% | 50.4% |
| olmoe | stagger | 8 | 4 | 128 | -51.4% | -75.3% | -54.7% | -54.2% | 0.0% |
| olmoe | stagger | 8 | 1 | 32 | -44.5% | -44.5% | -42.4% | -37.3% | 6.4% |
| olmoe | stagger | 64 | 4 | 32 | -33.0% | -54.7% | -36.4% | -36.4% | 6.6% |
| granite | burst | 8 | 4 | 32 | -58.1% | -76.7% | -58.4% | -58.4% | 0.0% |
| granite | stagger | 8 | 4 | 32 | -58.8% | -76.8% | -59.3% | -59.3% | 0.6% |
| granite | cheap | 8 | 4 | 32 | -15.2% | -23.1% | -8.6% | -8.9% | 4.0% |
| granite | slow_graph | 8 | 4 | 32 | -10.9% | -16.4% | -12.0% | -12.2% | 5.1% |
| granite | stagger | 8 | 4 | 8 | -43.6% | -55.8% | -43.7% | -44.2% | 25.3% |
| granite | stagger | 8 | 4 | 128 | -57.4% | -75.0% | -57.9% | -58.7% | 0.1% |
| granite | stagger | 8 | 1 | 32 | -53.2% | -53.2% | -50.3% | -50.2% | 2.5% |
| granite | stagger | 64 | 4 | 32 | -48.9% | -66.2% | -49.4% | -50.3% | 3.0% |

A lower count of reads in this model does not establish a real throughput or latency improvement. Arrival delays, transfer and compute weights are assumptions. The replay excludes the cost of selecting an owner.
