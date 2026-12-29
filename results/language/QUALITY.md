# Next-character evaluation and route parity

A 379,520-parameter Qwen3MoE learned from 1,003,854 bytes of Tiny Shakespeare. Training used 4,096 updates and 4,194,304 next-token targets sampled with replacement. The exported file was 1,525,408 bytes. The [protocol](../../docs/language.md) fixes the text split and schedule before evaluation.

[Training and evaluation receipt](model.json) · [Independent continuations and routes](reference.json)

## Predicting actual text

Each predictor saw all preceding true characters in the window. These 4,096 predictions use the last 32 positions of 128 held-out windows. Lower bits per byte means more probability on the actual text.

| Predictor | Bits per byte | Correct next characters | Accuracy |
| --- | ---: | ---: | ---: |
| Unigram | 4.8649 | 592 / 4,096 | 14.45% |
| Previous three tokens | 2.7691 | 1,950 / 4,096 | 47.61% |
| MoE | 2.3155 | 2,186 / 4,096 | 53.37% |

## Predicting from its own outputs

On a separate set of 64 text windows, the model continued each prompt for 32 tokens. Only the prompt was given. After a wrong prediction the model receives its own choice as the next input. Score the first 32 output bytes against the actual continuation at the same offsets. A merged zz token can spell two bytes.

The model produced 58 different continuations. It matched the entire 32-byte suffix 0 times. The median matching prefix length in bytes was 1. Timing measures reproduction of the model's greedy continuation, regardless of agreement with the text.

| Byte positions | Matched | Accuracy |
| --- | ---: | ---: |
| 1 | 33 / 64 | 51.56% |
| 2–4 | 35 / 192 | 18.23% |
| 5–8 | 26 / 256 | 10.16% |
| 9–16 | 38 / 512 | 7.42% |
| 17–32 | 77 / 1024 | 7.52% |

## Same tokens and selected experts

One pass over all 64 prompts emitted 2,048 token IDs and required 36,608 ordered expert selections, including 11,904 during decoding. Each private prefill has two chunks. Only the second needs a last-layer prediction. Every shared load below was a fresh load serving multiple decoders. A diverged pair must disagree within their commonly generated length. A load may have other consumers as well.

| Policy | Lanes | Mismatched replies or routes | Loads | Shared | Diverged | Different ranks | Different steps |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [solo](solo.json) | 1 | 0 | 14,051 | 0 | 0 | 0 | 0 |
| [interleaved](interleaved.json) | 16 | 0 | 6,840 | 0 | 0 | 0 | 0 |
| [single](single.json) | 16 | 0 | 5,414 | 3,040 | 2,998 | 1,464 | 2,744 |
| [grouped](grouped.json) | 16 | 0 | 4,457 | 2,480 | 2,464 | 1,315 | 2,162 |
| [solo-neon](solo-neon.json) | 1 | 0 | 14,051 | 0 | 0 | 0 | 0 |
| [interleaved-neon](interleaved-neon.json) | 16 | 0 | 7,368 | 0 | 0 | 0 | 0 |
| [single-neon](single-neon.json) | 16 | 0 | 5,595 | 2,957 | 2,913 | 1,394 | 2,684 |
| [grouped-neon](grouped-neon.json) | 16 | 0 | 4,617 | 2,528 | 2,493 | 1,354 | 2,245 |

These runs enable router callbacks and retain no model or prompt bytes. Scheduling can vary from run to run. The evidence is about ordering and consistency. It does not establish a latency or physical drive benefit.
