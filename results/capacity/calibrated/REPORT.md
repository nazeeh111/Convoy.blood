# Capacity harness results

**Cues integration check only.** The complete model fits in memory.

112 of 112 planned measurements have records. Each task requests up to 3 tokens. At N agents a trial launches the first N distinct prompts once each. Compare modes at the same N. The task mix changes with concurrency.

GGUF size 1,525,408 bytes. Host memory 32 GiB. Checkpoint SHA-256 `4ca9db950fa8fbfeb421a987d7f1bb1fee15558f7e375c7c6f60116a24c86c22`. Normal file caching was enabled.

Only matching suffixes count toward exact tasks per hour. The time denominator, nearest-rank p95, peak RSS and accepted token count include all measured work, including mismatches. SSD reads are device-wide. Process bytes are a different OS counter. Ollama peak RSS samples the server and runner together. A dash means no observation. A missing row has no result, never a zero rate.

## Separate calibration

Selection used 50 trials and 225 requests. All candidates see the same development prompts in each block. The one-lane stock engine reproduced the reference on all 24 inputs. Only the 16 evaluation prompts appear in the measurements below.

| Scope | Backend | Frozen setting |
| --- | --- | --- |
| engine | convoy | 8-0-sync-span |
| engine | interleaved | 8-0-sync |
| engine | llama-batch | 1-unified |
| server | convoy | 8-0-sync-planes |
| server | interleaved | 8-0-sync |
| server | llama-server | 2-unified |
| server | ollama | 1 |

## Engine

[All counters](engine.csv)

| Agents | Mode | Status | Exact / returned | Completed/h | Exact tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token |
| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | convoy | complete | 1/1 | 144,811 | 144,811 | 23.5 | 14.1 | 159.33 | 0.0 |
| 1 | interleaved | complete | 1/1 | 149,644 | 149,644 | 10.7 | 14.0 | 183.33 | 0.0 |
| 1 | llama-batch | complete | 1/1 | 64,945 | 64,945 | 55.4 | 18.3 | 225.00 | 136,533.3 |
| 2 | convoy | complete | 2/2 | 32,315 | 32,315 | 222.6 | 15.4 | 705.50 | 0.0 |
| 2 | interleaved | complete | 2/2 | 150,215 | 150,215 | 47.4 | 15.2 | 147.83 | 0.0 |
| 2 | llama-batch | complete | 2/2 | 2,561,290 | 2,561,290 | 2.8 | 18.4 | 12.67 | 2,730.7 |
| 3 | convoy | complete | 3/3 | 53,286 | 53,286 | 202.4 | 16.5 | 460.78 | 0.0 |
| 3 | interleaved | complete | 3/3 | 558,563 | 558,563 | 18.9 | 16.6 | 46.00 | 0.0 |
| 3 | llama-batch | complete | 3/3 | 5,304,409 | 5,304,409 | 2.0 | 18.8 | 5.00 | 0.0 |
| 4 | convoy | complete | 4/4 | 922,220 | 922,220 | 15.1 | 17.4 | 22.75 | 0.0 |
| 4 | interleaved | complete | 4/4 | 46,061 | 46,061 | 312.4 | 17.5 | 376.83 | 0.0 |
| 4 | llama-batch | complete | 4/4 | 493,750 | 493,750 | 29.1 | 19.0 | 44.67 | 39,594.7 |
| 5 | convoy | complete | 5/5 | 2,094,921 | 2,094,921 | 8.4 | 18.9 | 6.93 | 0.0 |
| 5 | interleaved | complete | 5/5 | 98,147 | 98,147 | 181.5 | 18.5 | 306.87 | 0.0 |
| 5 | llama-batch | complete | 5/5 | 753,710 | 753,710 | 23.9 | 19.3 | 32.87 | 31,675.7 |
| 6 | convoy | complete | 6/6 | 279,550 | 279,550 | 76.6 | 19.9 | 70.72 | 0.0 |
| 6 | interleaved | complete | 6/6 | 136,750 | 136,750 | 157.5 | 19.8 | 189.11 | 0.0 |
| 6 | llama-batch | complete | 6/6 | 1,039,449 | 1,039,449 | 20.7 | 19.5 | 28.28 | 28,216.9 |
| 7 | convoy | complete | 7/7 | 104,732 | 104,732 | 240.3 | 21.3 | 207.81 | 0.0 |
| 7 | interleaved | complete | 7/7 | 57,787 | 57,787 | 435.7 | 21.0 | 488.81 | 0.0 |
| 7 | llama-batch | complete | 7/7 | 8,339,080 | 8,339,080 | 3.0 | 19.7 | 1.24 | 0.0 |
| 8 | convoy | complete | 8/8 | 255,940 | 255,940 | 108.6 | 21.8 | 69.08 | 19,285.3 |
| 8 | interleaved | complete | 8/8 | 123,176 | 123,176 | 233.5 | 22.5 | 166.71 | 0.0 |
| 8 | llama-batch | complete | 8/8 | 1,084,877 | 1,084,877 | 26.5 | 20.0 | 25.21 | 15,701.3 |
| 9 | convoy | complete | 9/9 | 369,341 | 369,341 | 87.4 | 22.9 | 54.89 | 0.0 |
| 9 | interleaved | complete | 9/9 | 121,882 | 121,882 | 265.5 | 23.3 | 257.37 | 0.0 |
| 9 | llama-batch | complete | 9/9 | 6,106,151 | 6,106,151 | 5.3 | 20.3 | 3.48 | 0.0 |
| 10 | convoy | complete | 10/10 | 107,242 | 107,242 | 335.5 | 24.4 | 162.20 | 0.0 |
| 10 | interleaved | complete | 10/10 | 121,616 | 121,616 | 295.6 | 24.2 | 160.60 | 0.0 |
| 10 | llama-batch | complete | 10/10 | 9,275,859 | 9,275,859 | 3.8 | 20.4 | 2.77 | 0.0 |
| 11 | convoy | complete | 11/11 | 114,402 | 114,402 | 345.8 | 25.2 | 159.79 | 0.0 |
| 11 | interleaved | complete | 11/11 | 670,514 | 670,514 | 58.6 | 24.7 | 45.88 | 0.0 |
| 11 | llama-batch | complete | 11/11 | 1,432,555 | 1,432,555 | 27.6 | 20.6 | 22.52 | 13,405.1 |
| 12 | convoy | complete | 12/12 | 1,030,027 | 1,030,027 | 41.5 | 26.7 | 19.53 | 0.0 |
| 12 | interleaved | complete | 12/12 | 193,553 | 193,553 | 222.9 | 26.6 | 191.89 | 0.0 |
| 12 | llama-batch | complete | 12/12 | 7,897,504 | 7,897,504 | 5.4 | 21.0 | 1.61 | 0.0 |
| 13 | convoy | complete | 13/13 | 462,475 | 462,475 | 100.7 | 27.6 | 56.23 | 0.0 |
| 13 | interleaved | complete | 13/13 | 77,419 | 77,419 | 602.6 | 27.8 | 343.59 | 105.0 |
| 13 | llama-batch | complete | 13/13 | 2,642,743 | 2,642,743 | 17.6 | 21.2 | 24.87 | 6,301.5 |
| 14 | convoy | complete | 14/14 | 140,593 | 140,593 | 357.9 | 29.7 | 468.76 | 0.0 |
| 14 | interleaved | complete | 14/14 | 233,482 | 233,482 | 215.2 | 29.8 | 137.90 | 0.0 |
| 14 | llama-batch | complete | 14/14 | 3,469,004 | 3,469,004 | 14.5 | 21.5 | 9.74 | 11,312.8 |
| 15 | convoy | complete | 15/15 | 662,894 | 662,894 | 81.1 | 29.6 | 32.18 | 0.0 |
| 15 | interleaved | complete | 15/15 | 153,418 | 153,418 | 351.7 | 29.6 | 234.67 | 0.0 |
| 15 | llama-batch | complete | 15/15 | 4,221,787 | 4,221,787 | 12.7 | 21.7 | 12.58 | 5,825.4 |
| 16 | convoy | complete | 16/16 | 299,660 | 299,660 | 191.6 | 30.7 | 86.02 | 0.0 |
| 16 | interleaved | complete | 16/16 | 3,079,061 | 3,079,061 | 18.3 | 31.0 | 3.69 | 0.0 |
| 16 | llama-batch | complete | 16/16 | 332,333 | 332,333 | 173.2 | 21.9 | 85.42 | 7,509.3 |

## Server

[All counters](server.csv)

| Agents | Mode | Status | Exact / returned | Completed/h | Exact tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token |
| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | convoy | complete | 1/1 | 9,821 | 9,821 | 366.5 | 14.4 | 1,580.33 | 185,685.3 |
| 1 | interleaved | complete | 1/1 | 74,353 | 74,353 | 48.4 | 14.5 | 188.67 | 0.0 |
| 1 | llama-server | complete | 1/1 | 1,339 | 1,339 | 2,687.6 | 23.4 | 22,544.00 | 141,994.7 |
| 1 | ollama | complete | 1/1 | 38,653 | 38,653 | 93.1 | 48.1 | 480.33 | 92,842.7 |
| 2 | convoy | complete | 2/2 | 18,114 | 18,114 | 397.0 | 15.7 | 1,758.33 | 0.0 |
| 2 | interleaved | complete | 2/2 | 15,589 | 15,589 | 461.7 | 15.7 | 2,409.83 | 0.0 |
| 2 | llama-server | complete | 2/2 | 3,421 | 3,421 | 2,104.7 | 23.8 | 8,168.00 | 2,730.7 |
| 2 | ollama | complete | 2/2 | 94,490 | 94,490 | 76.2 | 49.0 | 207.67 | 16,384.0 |
| 3 | convoy | complete | 3/3 | 28,609 | 28,609 | 377.3 | 16.8 | 856.00 | 0.0 |
| 3 | interleaved | complete | 3/3 | 44,644 | 44,644 | 241.7 | 17.0 | 602.00 | 0.0 |
| 3 | llama-server | complete | 3/3 | 88,546 | 88,546 | 121.8 | 24.3 | 242.11 | 0.0 |
| 3 | ollama | complete | 3/3 | 38,901 | 38,901 | 277.5 | 47.4 | 506.11 | 63,715.6 |
| 4 | convoy | complete | 4/4 | 26,440 | 26,440 | 544.6 | 18.4 | 1,070.50 | 0.0 |
| 4 | interleaved | complete | 4/4 | 44,116 | 44,116 | 326.2 | 18.2 | 394.58 | 0.0 |
| 4 | llama-server | complete | 4/4 | 1,458,905 | 1,458,905 | 9.7 | 24.6 | 16.25 | 1,365.3 |
| 4 | ollama | complete | 4/4 | 54,813 | 54,813 | 262.5 | 50.5 | 661.08 | 9,557.3 |
| 5 | convoy | complete | 5/5 | 35,909 | 35,909 | 500.6 | 19.2 | 640.47 | 0.0 |
| 5 | interleaved | complete | 5/5 | 53,487 | 53,487 | 336.1 | 19.2 | 442.20 | 0.0 |
| 5 | llama-server | complete | 5/5 | 20,547 | 20,547 | 876.0 | 24.9 | 775.87 | 0.0 |
| 5 | ollama | complete | 5/5 | 102,586 | 102,586 | 175.2 | 51.2 | 176.93 | 9,830.4 |
| 6 | convoy | complete | 6/6 | 44,921 | 44,921 | 480.8 | 20.3 | 370.94 | 0.0 |
| 6 | interleaved | complete | 6/6 | 29,025 | 29,025 | 742.0 | 20.4 | 647.89 | 0.0 |
| 6 | llama-server | complete | 6/6 | 7,401 | 7,401 | 2,918.1 | 24.8 | 3,079.72 | 0.0 |
| 6 | ollama | complete | 6/6 | 66,554 | 66,554 | 324.3 | 51.6 | 409.06 | 0.0 |
| 7 | convoy | complete | 7/7 | 94,691 | 94,691 | 266.1 | 21.5 | 306.05 | 0.0 |
| 7 | interleaved | complete | 7/7 | 50,400 | 50,400 | 499.8 | 21.8 | 595.29 | 0.0 |
| 7 | llama-server | complete | 7/7 | 7,729 | 7,729 | 3,260.1 | 25.4 | 3,965.43 | 0.0 |
| 7 | ollama | complete | 7/7 | 225,845 | 225,845 | 111.3 | 52.3 | 122.43 | 6,241.5 |
| 8 | convoy | complete | 8/8 | 92,107 | 92,107 | 308.6 | 22.6 | 261.71 | 0.0 |
| 8 | interleaved | complete | 8/8 | 61,594 | 61,594 | 466.5 | 23.1 | 265.96 | 0.0 |
| 8 | llama-server | complete | 8/8 | 84,944 | 84,944 | 338.8 | 26.0 | 232.21 | 0.0 |
| 8 | ollama | complete | 8/8 | 67,856 | 67,856 | 424.1 | 52.9 | 301.71 | 10,240.0 |
| 9 | convoy | complete | 9/9 | 95,646 | 95,646 | 338.4 | 23.9 | 202.48 | 0.0 |
| 9 | interleaved | complete | 9/9 | 73,944 | 73,944 | 437.4 | 24.2 | 417.26 | 0.0 |
| 9 | llama-server | complete | 9/9 | 335,738 | 335,738 | 95.4 | 26.4 | 74.85 | 0.0 |
| 9 | ollama | complete | 9/9 | 361,053 | 361,053 | 89.7 | 53.3 | 62.19 | 0.0 |
| 10 | convoy | complete | 10/10 | 77,225 | 77,225 | 465.6 | 25.7 | 356.20 | 0.0 |
| 10 | interleaved | complete | 10/10 | 56,485 | 56,485 | 637.3 | 25.1 | 373.13 | 0.0 |
| 10 | llama-server | complete | 10/10 | 7,127 | 7,127 | 5,050.4 | 26.1 | 4,012.30 | 273.1 |
| 10 | ollama | complete | 10/10 | 94,799 | 94,799 | 379.3 | 54.4 | 326.67 | 0.0 |
| 11 | convoy | complete | 11/11 | 117,104 | 117,104 | 337.5 | 26.4 | 290.06 | 11,543.3 |
| 11 | interleaved | complete | 11/11 | 85,098 | 85,098 | 464.3 | 26.1 | 223.42 | 16,384.0 |
| 11 | llama-server | complete | 11/11 | 18,016 | 18,016 | 2,198.0 | 25.8 | 1,388.73 | 0.0 |
| 11 | ollama | complete | 11/11 | 93,424 | 93,424 | 422.1 | 55.6 | 265.39 | 993.0 |
| 12 | convoy | complete | 12/12 | 113,040 | 113,040 | 382.1 | 27.4 | 187.78 | 15,132.4 |
| 12 | interleaved | complete | 12/12 | 50,917 | 50,917 | 847.9 | 27.5 | 342.92 | 0.0 |
| 12 | llama-server | complete | 12/12 | 26,949 | 26,949 | 1,602.0 | 27.1 | 862.78 | 0.0 |
| 12 | ollama | complete | 12/12 | 741,348 | 741,348 | 57.3 | 56.9 | 48.89 | 12,743.1 |
| 13 | convoy | complete | 13/13 | 135,359 | 135,359 | 344.0 | 28.4 | 139.18 | 0.0 |
| 13 | interleaved | complete | 13/13 | 39,106 | 39,106 | 1,182.3 | 28.4 | 687.85 | 0.0 |
| 13 | llama-server | complete | 13/13 | 92,944 | 92,944 | 502.9 | 27.8 | 237.51 | 6,721.6 |
| 13 | ollama | complete | 13/13 | 113,493 | 113,493 | 412.1 | 56.6 | 222.08 | 1,260.3 |
| 14 | convoy | complete | 14/14 | 65,513 | 65,513 | 767.6 | 29.8 | 385.00 | 0.0 |
| 14 | interleaved | complete | 14/14 | 68,267 | 68,267 | 738.0 | 29.6 | 430.90 | 23,015.6 |
| 14 | llama-server | complete | 14/14 | 57,581 | 57,581 | 874.9 | 27.9 | 119.69 | 390.1 |
| 14 | ollama | complete | 14/14 | 81,066 | 81,066 | 621.3 | 55.5 | 351.24 | 390.1 |
| 15 | convoy | complete | 15/15 | 102,836 | 102,836 | 521.6 | 31.1 | 178.13 | 0.0 |
| 15 | interleaved | complete | 15/15 | 90,820 | 90,820 | 594.2 | 31.1 | 257.78 | 91.0 |
| 15 | llama-server | complete | 15/15 | 14,959 | 14,959 | 3,607.8 | 27.2 | 1,581.11 | 819.2 |
| 15 | ollama | complete | 15/15 | 1,311,369 | 1,311,369 | 41.1 | 57.7 | 21.29 | 4,733.2 |
| 16 | convoy | complete | 16/16 | 87,285 | 87,285 | 659.4 | 32.1 | 212.85 | 0.0 |
| 16 | interleaved | complete | 16/16 | 45,605 | 45,605 | 1,262.5 | 31.7 | 703.85 | 0.0 |
| 16 | llama-server | complete | 16/16 | 37,062 | 37,062 | 1,553.7 | 28.4 | 982.98 | 341.3 |
| 16 | ollama | complete | 16/16 | 122,095 | 122,095 | 471.5 | 57.6 | 199.58 | 1,365.3 |
