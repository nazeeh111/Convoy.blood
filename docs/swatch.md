# Can one conversation borrow the wrong answer?

The earlier Cues comparisons verify exact output and routing, but a model trained to memorize 32 questions can answer without looking back through a history. Swatch asks a different question. Two conversations end with precisely the same user message and have different correct answers. Can a small model trained to recall a previous turn still do so after expert reads are shared across requests and the same connection is reused?

The design takes inspiration from [associative recall in Zoology](https://arxiv.org/abs/2312.04927) and [synthetic retrieval in RULER](https://arxiv.org/abs/2404.06654). This is a short, fixed-position copying task with two labels. It does not reproduce those benchmarks or establish long-context quality.

## Fixed training and test protocol

Use the Cues graph shape and train new parameters from scratch with seed 71181. Give the model two six-digit hexadecimal color swatches named A and B. The assistant acknowledges the colors, then the user asks `A?` or `B?`. Predict only the six requested characters and the end marker. Each value belongs to one split according to its integer remainder modulo 31. Zero belongs to evaluation, one to development and all other remainders to training. The [generator](../bench/swatch.py) samples without replacement within each split. No evaluation color ever appears in training or development, even as the other choice.

Use one CPU thread and AdamW at learning rate 0.002 on 16 fresh examples per step. Check a fixed set of 64 development histories every 50 steps. Stop at the first three consecutive perfect development checks or at 2,400 steps. At each check require every target position under teacher forcing to match for a sequence to count. Use only this stopping rule. Report the first trained model on the test set, including every miss. Keep training and evaluation separate from timing trials.

Evaluate 32 pairs of previously unseen colors. Each appears in both orders and under both questions, for 128 histories. Rotate pairs across connections between rounds. For each pair, swapping just its earlier values must change the answer to the same final question. Changing just the question must also change the answer. All 16 active clients can ask the same question while needing 16 different responses. This control deliberately shares formatting. The [unrelated cue audit](sharing.md) checks a different condition.

## Acceptance

Report task accuracy against the hidden value and runtime parity against an independent one-lane llama.cpp run separately. Every policy must match all independent output IDs, layers and expert ranks even on wrong answers. Verify each recorded shared load against the original ranked route and count only consumers whose generated prefixes have disagreed at a common position as diverged. Replay all 128 requests at one lane and 16 lanes. Use interleaved and shared offloading, with a four-slot cache, a 64-token prompt chunk and no approximate routing. Repeat across HTTP using both streaming endpoints and rotated histories. Test for errors, dropped tasks and service-bound violations. Save only reproducible synthetic records and hashes. The temporary checkpoint must remain smaller than 1.6 MB and be removed after the test.

## First evaluation

The 379,520-parameter model reached 64 out of 64 development histories at steps 400, 450 and 500. It stopped after exactly 8,000 training histories. The [first checkpoint receipt and route record](../results/swatch/recall.json) contains its SHA-256, training trace and every evaluation reference. The model occupied 1,525,408 bytes. The temporary checkpoint was removed. The run used CPU PyTorch 2.15.0 and NumPy 2.5.5.

* The independent engine returned the correct six digits and stopped on all 128 histories. All four variants were correct for each of the 32 pairs. Changing just the query changed the answer in 64 out of 64 comparisons. Swapping just the values earlier in the history also changed the answer in 64 out of 64 comparisons.
* Each engine policy matched 36,096 ordered ranks, 768 accepted IDs, all layer positions and prompt lengths. Each history comprises 61 prompt tokens. Two layers need two experts for each of those tokens, the final layer needs two experts once and six decode passes need six experts each. This gives 282 ranks per history.
* The streaming pass sent each history through both `/api/chat` and `/api/generate` with a raw, independently formatted prompt. It returned all 256 expected answers with 1,536 accepted tokens and zero failures, rejections or cancellations. It reached 16 active requests, a maximum service gap of six owner turns under a limit of 48 and 16 decoders on one fresh load.

| Engine audit | Lanes | Expert loads | Shared decode loads | After divergence | Same question, different correct answer and diverged |
| --- | ---: | ---: | ---: | ---: | ---: |
| Interleaved | 1 | 6,909 | 0 | 0 | 0 |
| Shared single-key | 1 | 6,909 | 0 | 0 | 0 |
| Interleaved | 16 | 1,016 | 0 | 0 | 0 |
| Shared single-key | 16 | 1,759 | 1,001 | 996 | 985 |
| Grouped reads and layer ordering | 16 | 1,043 | 576 | 575 | 573 |

The last two columns count a load once when **at least one pair** qualifies. A shorter prefix of the other answer is insufficient. The test checks both against the original ranked selection for that position. The figure below uses a stronger example in which all sixteen prefixes are distinct and two output digits remain. The recorded grouped run has 25 fresh loads with 16 decoders. Eight have pairwise divergent prefixes, 16 different targets, at least one digit still to predict per request and the same final question. In six of those eight, the prefixes stay distinct even after truncating every one to the length of the shortest. Two of those six use both ranks.

![The 16 independent prefixes, remaining digits and both selected ranks at load 69](../results/swatch/load69.svg)

The figure numbers requests from one. The raw record uses zero-based indices. Load 69 served request 11 at rank 1, after expert 7 in that request’s selected order. It served every other decoder at rank 0. One expert group holds 48 KiB. The enclosing batch also fetched a neighboring expert. Neither the event nor its logical payload implies one physical SSD operation.

**Interleaving won on logical loads** in this audit. It made 6,909 owner turns, of which only 1,016 missed. The single-key policy reduced owner turns to 1,891 and still missed 1,759 times. A control with the same resident cache can already hit many keys. Simultaneously advancing consumers also changes subsequent arrivals and eviction order. The grouped run used 663 owner turns and 1,043 loads because a turn can include several groups. There is no timing claim for an instrumented run. The [separate matched protocol](swatch-comparison.md) holds owner policy, chunk size, workers and grace fixed.

The separate [timed experiment](../results/swatch/performance/REPORT.md) covers all 16 concurrency levels. Its [accounting check](../results/swatch/performance/balance.csv) starts from the 6,909 distinct uses in the independent routes. It separates the number of dispatches saved by sharing from the change in cache hits. Load counts can vary with server arrival timing.

### Evidence in timed runs

The timed server ran without routing callbacks. Counting ambiguous answer prefixes and the maximum possible work on cache hits still yields [lower bounds on sharing](consumer-bounds.md). Of 884 fresh single-key loads shared by HTTP decoders at 16 agents, at least 180 served a pair that had already generated different tokens. At least 2,099 of the 4,608 decoder rank destinations had a diverged peer on the same fresh load. These are conservative aggregate counts. The [full results](../results/swatch/performance/CONSUMERS.md) include the grouped policy.

### Why the server and engine disagreed

![Grouped reads relative to interleaving, with ranges after leaving out one matched block](../results/swatch/performance/effects.svg)

Each circle shows the change in tasks per hour with all 128 histories included. The horizontal line spans the four results obtained by leaving out one matched block at a time. The grouped server was faster at eight of the nine shaded agent counts but slower at ten agents. With one or two agents both scopes lost throughput.

At 16 agents, single-key sharing eliminated 5,020 HTTP dispatches relative to interleaving. It also recorded 5,295 fewer cache hits. The difference cost **275 additional logical loads**. In the engine, 4,767 eliminated dispatches and 4,620 fewer hits saved 147 loads. The model and histories were the same. The order in which requests reached their next layer varied.

With grouped reads the server needed 1,306 loads in 698 batches, compared with 1,385 loads and as many batches for the interleaved control. It completed 58,000 tasks per hour. Interleaving completed 43,202, llama.cpp 49,696 and Ollama 76,913. [Omitting each input block](../results/swatch/performance/comparisons.csv) gave a grouped HTTP rate advantage of 14.2% to 56.4% over interleaving. Against llama.cpp, the range ran from 8.7% slower to 57.8% faster. Ollama stayed faster across all four omissions.

The drive was already handling a median of 8,666 reads per second immediately before the timing trials. On this in-memory model with normal file caching, the grouped server at 16 agents incurred 5.3 process disk bytes per accepted token while the device reported 118.2 read operations per token for the whole machine. Those operations cannot be assigned to this server.

## Run the experiment

Build the [pinned independent engine](benchmark.md) and Convoy first. Use the same CPU Python dependencies as for training Cues. A copy of the Cues GGUF is unnecessary. This driver trains within a private temporary directory and exports only a JSON receipt to the requested fresh output path.

```sh
python3 tests/recall.py --inputs-only
python3 tests/recall.py --out build/swatch.json
python3 -B -E -S tests/recall.py --check build/swatch.json
```

Set `OMP_NUM_THREADS`, `MKL_NUM_THREADS`, `OPENBLAS_NUM_THREADS` and `VECLIB_MAXIMUM_THREADS` to one to match this CPU run. The [trainer](../tools/train_swatch.py) uses a maximum of 38,400 training histories. The [audit](../tests/recall.py) reconstructs every training and test input, checks the stopping rule, verifies rank and cache accounting and checks both streamed answers per test history. The recorded hashes bind the run to one deterministic input sequence and one checkpoint. Regenerating identical bytes can also depend on the training library and CPU. No timing comparisons are made during training.
