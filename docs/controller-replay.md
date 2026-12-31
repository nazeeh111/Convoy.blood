# Does the compiled scheduler follow the CPU replay?

The [layer order comparison](sweep.md) predicts what a particular scheduler should do given recorded expert IDs and a clock. A plausible simulator can still miss how a real read joins late arrivals, when a cache slot becomes reusable or which rank gets an expert's output. This test runs the production Blood controller and checks each event against that independent prediction.

The [fixed-policy regression](../results/trace/fixed-regression.json) compares the original controller with the first adaptive build used in the [live audit](adaptive.md). Every recorded rank, transfer and dispatch matched under fixed settings. The replay resumed at cohorts 291, 330 and 364 after resource pauses. The input and per-cohort records are identical after allowing the binary digest to change. Earlier resume checkpoints sorted JSON fields on disk, so the verifier uses a canonical digest with sorted fields and excludes only the controller identity. It still compares the rendered reports byte for byte. Fresh runs sort fields in the exported file too.

The [filtered controller](../results/trace/filtered-regression.json) repeated all 486 fixed runs, covering 8,855,808 ranks and 22,197,855 ordered events. Its executable digest matches the [second live audit](../results/graphs/filtered-feedback.json). Both builds reproduced the same original event digests and aggregate counts.

## Test boundary

Build the ordinary `build/convoy` executable. A [test driver](../bench/blood_trace.py) copies just this executable to private scratch and checks that it has the same bytes. Its copy loads a [test implementation](../bench/trace_host.cpp) of the [Host service](../src/host.blood). The executable in the project and its native library stay in place. The driver removes its scratch directory on exit.

The following components of Convoy are unchanged.

* The [Blood event loop](../src/main.blood) accepts one request per lane, polls graphs, applies deadlines and releases graphs after work completes.
* The [scheduler](../src/schedule.blood) registers ordered top-k choices, chooses an owner, admits rows that arrive during a read and gathers the actual destinations.
* The [loader](../src/loader.blood) and [grouping code](../src/extents.blood) select slots, assist parked users before eviction, handle interrupted and short transfers and publish each complete group.

The test Host has no language model, HTTP listener, operating system file reads for weights or numerical kernels. It reads a bounded sequence of router IDs and supplies a deterministic clock. A dummy token places each lane in the decode phase. An opaque per-lane marker advances each following step. These markers contain no model output. The number of markers checks progression. They cannot establish greedy parity or post-divergence sharing. The [live inference audit](../results/language/QUALITY.md) covers those questions separately.

## What goes into a slot

Each layer contains three artificial matrix stripes with 16, 32 and 64 bytes per expert. Stripes are separated by unused space. For each requested byte the Host stores its exact source address as a symbol. The checker later reconstructs the required address from the requested layer, expert, matrix and byte index. This tests offsets, sizes, partial transfers, cache reuse and slot identity. It also rejects writing into a pinned slot or resuming a graph before the previous operation joins. The test does not exercise real filesystem vector I/O. See the [range experiment](range-experiment.md) for actual device measurements.

A dispatch checks the lane, sequence index, layer, original router rank, selected expert and the complete symbolic weight group at that slot. Every row must consume each rank exactly once. The Host compares the pending mask with the full set on release. There is no route lookahead in the Blood executable.

## Check every event

Each side produces six bytes per event. The third field is a little-endian two-byte integer. All other fields take one byte. The full streams must be identical before a result can be retained.

| Event | Tag | Second | Third | Fourth | Fifth |
| --- | ---: | --- | --- | --- | --- |
| Completed transfer | 1 | Number of keys | Layer | First expert | Zero |
| Rank destination | 2 | Lane | Row index | Router rank | Expert |
| End of dispatch | 3 | Lane count | Layer | Expert | Fresh load flag |

A transfer appears after all three stripes complete. Eviction assists precede the transfer. A dispatch can share the freshly read expert with a lane whose graph became ready during that read. The service gap, first service delay, completion units, dispatches, fetches, hits and shared loads must all agree. Receipts save SHA-256 digests of the route and event streams along with counts. Repeating a trace requires the original pinned data.

Use all full disjoint groups from the same [external trace sources](research.md). Skip four initial steps per lane. Use 32 OLMoE steps and 12 Granite steps. Run staggered arrivals at one through 16 agents on OLMoE and one through 12 on Granite. Run burst, cheap transfers and slow graph profiles at the largest supported group for each trace. At each setting compare interleaving with single keys and the two sharing policies with a four-key span. Each policy gets eight cache slots. The sweep policy makes a row urgent at 32 turns. The [cost model](../bench/sweep_replay.py) is in arbitrary units.

### A comparison that needs no trace download

The same test also replays the 31 decoder inputs of each of the 64 [measured Shakespeare continuations](../results/language/reference.json). It removes exactly the five prefill operations already checked by the language audit. Run four disjoint groups of 16 with four cache slots and staggered arrivals under each policy. This adds 12 comparisons with 35,712 ranked destinations. Anyone with the checkout can regenerate their event digests offline without a trace archive. The symbolic markers exercise progression only. They are not the real model's answers.

## Error cases

The cheap profile returns two interruptions per stripe, including one after a short successful read. Short vector reads end inside selected experts. The pending byte address and slot must be correct on every retry. The small control cases also replay the same inputs with and without interruptions and compare the event stream. They exercise both single and grouped transfers, one through 16 lanes and one through 16 selected ranks.

Four other cases fail the second stripe after the first succeeded. They return a persistent interruption, zero progress, an ordinary error or an impossible length. The expected behavior is to abort every active request, stop after the retry limit when applicable, issue no expert computation and publish no partial cache entry.

## Run

Use Python 3.11+, a C++17 compiler and the ordinary Convoy CPU build. The first command requires no network, example model or upstream comparison server. The second adds NumPy and uses existing pinned files under `.local/traces`. Add `--download` only to fetch missing trace files, or set `--routes` to an existing directory.

```sh
python3 -B -E -S bench/blood_trace.py
python3 -B bench/blood_trace.py --out build/runs/controller
python3 -B -E -S bench/blood_trace.py --check build/runs/controller --compare results/trace
```

A guarded pause leaves a private checkpoint beside the output directory. Rerun the same command to validate and resume the prefix. It pins the executable, trace sources and test implementation. A changed configuration, corrupted record or incomplete line stops the run. A complete output directory is never overwritten.

The last command validates the result, compares overlapping cells with the earlier [sweep table](../results/trace/sweep.csv) and reproduces the report without loading trace data or a native library.

## Changes at equal progress

A clock that changes every 16 read calls can reward a policy for issuing extra calls. The [feedback replay](../bench/feedback_replay.py) instead divides a fixed number of original rank destinations into five bands. Price changes depend on how much private work is complete. A shared dispatch can serve several destinations at once. Use the price in effect at the start of each transfer for all three matrices. The scheduler receives the current routes and the elapsed times. It cannot query the band.

The first [243 runs](../results/trace/FEEDBACK.md) cross three route sets, three lane counts, three transfer models and nine policies. Each route set uses the first complete group at one, four and its maximum concurrency, 16 for OLMoE and Shakespeare, 12 for Granite. Input fingerprints must match the earlier controller traces or the [recorded language continuations](../results/language/reference.json). Every arm has eight slots, cyclic ownership and synchronous dispatch. Fixed controls use widths one through four at zero and 100 μs of grace. The filtered controller has a ceiling of four and 100 μs.

The first, third and final bands charge 0.4 μs plus 0.4 μs per key. The two intervening bands use the following prices. These constants define sensitivity tests, with equal single-key prices in the expensive bands. They are independent of the laptop's observed hardware timing.

| Name | Per transfer | Per expert | Where time elapses |
| --- | ---: | ---: | --- |
| startup | 300 μs | 8 μs | Split over three matrices |
| payload | 8 μs | 300 μs | Split over three matrices |
| one-stripe | 300 μs | 8 μs | Entirely on the last matrix, in every band |

Each rank costs 5 μs. The arrival offsets use the lane number, layer count and the cost of a first inexpensive row. Each subsequent row takes a deterministic fraction of 300 μs with occasional longer gaps, as in the staggered [sweep](sweep.md). A host wait can wake early for a graph. In this replay a lane's completion time starts at its assigned initial arrival. The whole cohort clock starts at zero.

The C++ host checks the source addresses of every occupied slot. It requires every key to be pending before its first source byte and verifies the expert and rank of every destination. A separate Python reader uses the six-byte events to reconstruct arrivals, waits, row releases, clock time and completion of each destination. The [test](../tests/feedback_replay.py) also checks a hand-built five-band timeline and rejects corruptions. Individual event streams stay local. The [receipt](../results/trace/feedback.json) keeps their digests, counters for every band and the resulting completion times.

The filtered controller finished sooner than the fastest fixed setting and matched or beat the best fixed maximum in **1 of 27** cases. In all 18 cases with distributed delays, the width increased and returned to one. When all time accrued to one matrix, the median filter suppressed the entire signal. At 12 Granite lanes this cost 47.8% of the modeled rate against width four with 100 μs of grace. A controller can follow both transitions and still lose to a well-chosen fixed value. These clocks are synthetic. The corresponding [hardware trials](adaptive.md#mixed-workload-on-a-small-language-model) measure actual service times.

```sh
python3 -B -E -S tests/feedback_replay.py
python3 -B -E -S bench/feedback_replay.py --check results/trace
# After the normal build, with both pinned local traces and NumPy
python3 -B bench/feedback_replay.py --routes .local/traces --out build/new-changing-prices
```

The original run stopped after 80 trials at a free-space guard and resumed from the verified prefix. A second run of all 243 trials reproduced every event digest and counter. Revision [1ff20fc](https://github.com/nazeeh111/Convoy.blood/tree/1ff20fce799f6d0d92f90f53fc053005f5567d82) reproduces the original grid. The current `--out` command exercises the larger grid below. The replay compiles a small test library in private temporary storage. The model file and the installed library stay untouched.

### Predict the stream before launching Blood

The [expanded comparison](../results/trace/ordered/FEEDBACK.md) checked **23,840,281 ordered events** on **8,778,120 rank destinations**. The 612 runs used the [deadline build](https://github.com/nazeeh111/Convoy.blood/tree/5fe482522f0396342a0e5532eeeeceec37ed8dac). All 216 fixed settings in common with the earlier grid reproduced every recorded field. The [offline check](../tests/feedback_decisions.py) regenerates all 204 language streams without the external trace files. A separate [test of uneven tails](route-lab.md#check-the-implementation) covers incomplete waves.

The repeated single-matrix slowdown now widened reads and returned to one in all nine comparisons. Feedback still finished sooner than the fastest fixed control and matched or improved the best fixed maximum only once, on the four-lane language workload with payload-dominated prices. Charging all the delay to a different matrix on successive reads kept the controller at one. If those are real delays, it can lose badly.

```sh
python3 -B -E -S bench/feedback_replay.py --check results/trace/ordered
python3 -B -E -S tests/feedback_decisions.py
```

The current grid adds [deadline order](service-model.md) at every fixed width and grace, plus a fourth price profile. The rotating case moves the entire transfer delay from the first matrix to the second, the third and back to the first. Every read has the same price as in the one-stripe profile for its given band and width. This distinguishes recurrence on one matrix from a sequence of unrelated outliers.

The [reference scheduler](../bench/policy_model.py) reads the route file before starting each test process. It only makes a row available to the simulated picker when that graph reaches its callback. Arrival offsets and later wakeups are functions of lane and position. Original ranks, an LRU cache, eviction assists, one-row grace, deadline reservations and the stall controller determine what the next event should be. The test compares the complete predicted byte stream with the executable. It also compares turn counts, filtered and restored time, width changes, observed gaps and clock totals. An [independent timeline reader](../bench/feedback_replay.py) still reconstructs completion times from the emitted events.

This tests one synchronous decoder setting. It does not assert a deterministic order for thread scheduling, pipelined multiplies or production SSD timings. The [live audit](adaptive.md#what-ran-on-the-release-build) checks numerical parity and actual sharing separately. For a short local check with the public language rows and no downloaded routes, run `python3 -B -E -S bench/feedback_replay.py` after building.

### What changes when waiting and grouping are separate?

The [immediate grouping comparison](../results/trace/ready/READY.md) repeats all 612 controls in the [same executable](https://github.com/nazeeh111/Convoy.blood/tree/085f2819fc24e9f406d44e31d19566d9b5e48f9d) as the [live tests](adaptive.md#group-work-that-is-already-waiting). In each block, the earlier 17 runs must match every recorded field before adding one new run. Across 648 runs the independent model matched **25,130,376 events** and **9,294,480 original rank destinations**. The earlier controls are stored once. The new [receipt](../results/trace/ready/ready.json) pins those controls by digest.

The new rule beat ordinary feedback on simulated rate without increasing the slowest completion in **18 of the 24 multi-lane cases**. It beat the strongest fixed rate while meeting the best fixed maximum in **7 of 36 cases** overall. Three of those seven gains were just 0.03% on the language checkpoint. Reusing the same routing rows with four price schedules makes these related sensitivity tests.

| Recorded routes and changing prices | Rate change vs best fixed | Slowest improvement vs best fixed |
| --- | ---: | ---: |
| OLMoE, 16 lanes, rotating delay | +13.71% | +12.06% |
| OLMoE, 16 lanes, cost per expert | −19.52% | −24.23% |
| Granite, 12 lanes, rotating delay | −29.18% | −41.06% |
| Granite, 12 lanes, cost per expert | +8.67% | +8.42% |

On four OLMoE lanes under rotating delay the stall vote stayed at one. The controller still used 846 wider transfers with 1,068 additional selected keys and made no deliberate waits. The first checker rejected that valid execution by treating the vote as the actual transfer ceiling. The corrected check requires every grouped transfer and every extra key to be accounted for when the vote never leaves one. The [regression test](../tests/ready_replay.py) rejects mismatched counts, unexpected order changes and a wide transfer without the immediate path. The final run started with the corrected checker and verified its saved prefix when resumed.

```sh
python3 -B -E -S bench/ready_replay.py --check results/trace/ready
python3 -B -E -S tests/ready_replay.py
# After building with the pinned traces and NumPy available
python3 -B bench/ready_replay.py --routes .local/traces --out build/new-ready-grid
```

The offline test reconstructs all 12 new language streams using only files in the repository. The full replay verifies both [external trace digests](research.md) before it starts. It replays decoder selections in memory with synthetic waits. It never transfers actual weights, enforces a host RAM cap or attributes SSD operations.
