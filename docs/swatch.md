# Can one conversation borrow the wrong answer?

The earlier Cues comparisons verify exact output and routing, but a model trained to memorize 32 questions can answer without looking back through a history. Swatch asks a different question. Two conversations end with precisely the same user message and have different correct answers. Can a small model trained to recall a previous turn still do so after expert reads are shared across requests and the same connection is reused?

The design takes inspiration from [associative recall in Zoology](https://arxiv.org/abs/2312.04927) and [synthetic retrieval in RULER](https://arxiv.org/abs/2404.06654). This is a short, fixed-position copying task with two labels. It does not reproduce those benchmarks or establish long-context quality.

## Fixed training and test protocol

Use the Cues graph shape and train new parameters from scratch with seed 71181. Give the model two six-digit hexadecimal color swatches named A and B. The assistant acknowledges the colors, then the user asks `A?` or `B?`. Predict only the six requested characters and the end marker. Each value belongs to one split according to its integer remainder modulo 31. Zero belongs to evaluation, one to development and all other remainders to training. The [generator](../bench/swatch.py) samples without replacement within each split. No evaluation color ever appears in training or development, even as the other choice.

Use one CPU thread and AdamW at learning rate 0.002 on 16 fresh examples per step. Check a fixed set of 64 development histories every 50 steps. Stop at the first three consecutive perfect development checks or at 2,400 steps. At each check require every target position under teacher forcing to match for a sequence to count. Use only this stopping rule. Report the first trained model on the test set, including every miss. Keep training and evaluation separate from timing trials.

Evaluate 32 pairs of previously unseen colors. Each appears in both orders and under both questions, for 128 histories. Rotate pairs across connections between rounds. For each pair, swapping just its earlier values must change the answer to the same final question. Changing just the question must also change the answer. All 16 active clients can ask the same question while needing 16 different responses. This control deliberately shares formatting. The [unrelated cue audit](sharing.md) checks a different condition.

## Acceptance

Report task accuracy against the hidden value and runtime parity against an independent one-lane llama.cpp run separately. Every policy must match all independent output IDs, layers and expert ranks even on wrong answers. Verify each recorded shared load against the original ranked route and count only consumers whose generated prefixes have disagreed at a common position as diverged. Replay all 128 requests at one lane and 16 lanes. Use interleaved and shared offloading, with a four-slot cache, a 64-token prompt chunk and no approximate routing. Repeat across HTTP using both streaming endpoints and rotated histories. Test for errors, dropped tasks and service-bound violations. Save only reproducible synthetic records and hashes. The temporary checkpoint must remain smaller than 1.6 MB and be removed after the test.

## Run the experiment

Build the [pinned independent engine](benchmark.md) and Convoy first. Use the same CPU Python dependencies as for training Cues. A copy of the Cues GGUF is unnecessary. This driver trains within a private temporary directory and exports only a JSON receipt to the requested fresh output path.

```sh
python3 tests/recall.py --inputs-only
python3 tests/recall.py --out build/swatch.json
python3 -B -E -S tests/recall.py --check build/swatch.json
```

The [trainer](../tools/train_swatch.py) uses a maximum of 38,400 training histories. The [audit](../tests/recall.py) reconstructs every training and test input, checks the stopping rule, verifies rank and cache accounting and checks both streamed answers per test history. The recorded hashes bind the run to one deterministic input sequence and one checkpoint. Regenerating identical bytes can also depend on the training library and CPU. No timing comparisons are made during training.
