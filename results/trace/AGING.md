# Does aging erase useful history?

This follow-up uses the [same route selections and capacity](RETENTION.md). An increment of 16 retains four extra binary digits of history when a counter is halved. Ties evict either the least recently used entry (LRU) or the most recently used (MRU). The plain MRU control uses no counters. [Test design](../../docs/retention.md) · [Raw counts](aging.csv)

The combined policy met the 5% reduction threshold in **2 of 4** primary cells. All percentages compare pooled cold-start loads against shared LRU. Positive is better.

## Primary comparison

| Model | Lanes | Waves | LRU loads | +1 LRU | +16 LRU | +1 MRU | +16 MRU | Plain MRU |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| OLMoE | 16 | aligned | 49,540 | +0.00% | +0.00% | +5.33% | +0.17% | +6.28% |
| OLMoE | 16 | skewed | 130,802 | +17.35% | +18.70% | +19.63% | +18.88% | +6.27% |
| Granite | 12 | aligned | 7,806 | +0.00% | +0.00% | +8.07% | +0.70% | +7.55% |
| Granite | 12 | skewed | 27,505 | +12.22% | +14.58% | +17.31% | +15.07% | +8.24% |

## What the counter lost

An erasure is one nonzero key counter becoming zero during aging. A clip is one increment that would exceed 255. The same key can be counted multiple times. These events are independent of capacity and tie order on a fixed sequence. Count each sequence at 64 slots only.

| Model | Lanes | Waves | +1 erasures | +16 erasures | +1 clips | +16 clips |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| OLMoE | 1 | aligned | 27,308 | 0 | 0 | 0 |
| OLMoE | 1 | skewed | 27,308 | 0 | 0 | 0 |
| OLMoE | 4 | aligned | 25,874 | 1,443 | 0 | 0 |
| OLMoE | 4 | skewed | 34,340 | 2,750 | 0 | 0 |
| OLMoE | 8 | aligned | 18,402 | 824 | 0 | 0 |
| OLMoE | 8 | skewed | 34,141 | 2,920 | 0 | 0 |
| OLMoE | 12 | aligned | 16,494 | 568 | 0 | 0 |
| OLMoE | 12 | skewed | 38,990 | 3,250 | 0 | 0 |
| OLMoE | 16 | aligned | 12,103 | 352 | 0 | 0 |
| OLMoE | 16 | skewed | 35,145 | 2,890 | 0 | 4 |
| Granite | 1 | aligned | 6,055 | 0 | 0 | 0 |
| Granite | 1 | skewed | 6,055 | 0 | 0 | 0 |
| Granite | 4 | aligned | 3,910 | 72 | 0 | 0 |
| Granite | 4 | skewed | 6,548 | 443 | 0 | 0 |
| Granite | 8 | aligned | 2,018 | 37 | 0 | 0 |
| Granite | 8 | skewed | 4,807 | 334 | 0 | 0 |
| Granite | 12 | aligned | 2,557 | 37 | 0 | 0 |
| Granite | 12 | skewed | 6,910 | 516 | 0 | 0 |

## Loads in all settings

| Model | Lanes | Waves | Slots | LRU | +1 LRU | +16 LRU | +1 MRU | +16 MRU | Plain MRU | Combined saving |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| OLMoE | 1 | aligned | 8 | 147,456 | 146,082 | 145,871 | 140,894 | 142,473 | 146,015 | +3.38% |
| OLMoE | 1 | aligned | 64 | 147,456 | 111,609 | 110,294 | 106,371 | 106,940 | 133,576 | +27.48% |
| OLMoE | 1 | aligned | 256 | 63,037 | 61,260 | 61,649 | 62,892 | 61,714 | 92,266 | +2.10% |
| OLMoE | 1 | skewed | 8 | 147,456 | 146,082 | 145,871 | 140,894 | 142,473 | 146,015 | +3.38% |
| OLMoE | 1 | skewed | 64 | 147,456 | 111,609 | 110,294 | 106,371 | 106,940 | 133,576 | +27.48% |
| OLMoE | 1 | skewed | 256 | 63,037 | 61,260 | 61,649 | 62,892 | 61,714 | 92,266 | +2.10% |
| OLMoE | 4 | aligned | 8 | 111,568 | 111,568 | 111,568 | 110,277 | 111,507 | 110,823 | +0.05% |
| OLMoE | 4 | aligned | 64 | 111,568 | 111,538 | 110,748 | 98,587 | 107,904 | 104,476 | +3.28% |
| OLMoE | 4 | aligned | 256 | 111,568 | 83,875 | 75,538 | 67,142 | 71,117 | 80,848 | +36.26% |
| OLMoE | 4 | skewed | 8 | 138,907 | 143,769 | 143,799 | 143,584 | 143,703 | 146,182 | -3.45% |
| OLMoE | 4 | skewed | 64 | 134,959 | 121,506 | 119,478 | 117,511 | 118,679 | 136,785 | +12.06% |
| OLMoE | 4 | skewed | 256 | 109,497 | 82,656 | 77,686 | 74,445 | 75,955 | 105,797 | +30.63% |
| OLMoE | 8 | aligned | 8 | 74,256 | 74,256 | 74,256 | 73,956 | 74,246 | 73,735 | +0.01% |
| OLMoE | 8 | aligned | 64 | 74,256 | 74,256 | 74,256 | 70,333 | 73,983 | 69,513 | +0.37% |
| OLMoE | 8 | aligned | 256 | 74,256 | 74,256 | 71,563 | 53,338 | 65,935 | 55,163 | +11.21% |
| OLMoE | 8 | skewed | 8 | 131,046 | 127,820 | 127,867 | 127,805 | 127,841 | 130,142 | +2.45% |
| OLMoE | 8 | skewed | 64 | 112,056 | 107,199 | 106,163 | 105,320 | 105,962 | 122,174 | +5.44% |
| OLMoE | 8 | skewed | 256 | 92,040 | 73,433 | 70,033 | 67,242 | 69,372 | 95,943 | +24.63% |
| OLMoE | 12 | aligned | 8 | 67,449 | 67,449 | 67,449 | 67,219 | 67,444 | 66,986 | +0.01% |
| OLMoE | 12 | aligned | 64 | 67,449 | 67,449 | 67,449 | 63,929 | 67,325 | 63,147 | +0.18% |
| OLMoE | 12 | aligned | 256 | 67,449 | 67,449 | 67,449 | 52,313 | 66,317 | 50,298 | +1.68% |
| OLMoE | 12 | skewed | 8 | 147,451 | 144,236 | 144,013 | 143,686 | 143,963 | 146,386 | +2.37% |
| OLMoE | 12 | skewed | 64 | 146,743 | 120,925 | 119,572 | 118,386 | 119,286 | 137,851 | +18.71% |
| OLMoE | 12 | skewed | 256 | 106,666 | 83,975 | 80,142 | 77,878 | 79,640 | 109,191 | +25.34% |
| OLMoE | 16 | aligned | 8 | 49,540 | 49,540 | 49,540 | 49,348 | 49,537 | 49,206 | +0.01% |
| OLMoE | 16 | aligned | 64 | 49,540 | 49,540 | 49,540 | 46,900 | 49,454 | 46,429 | +0.17% |
| OLMoE | 16 | aligned | 256 | 49,540 | 49,540 | 49,540 | 38,152 | 49,071 | 36,988 | +0.95% |
| OLMoE | 16 | skewed | 8 | 131,070 | 128,736 | 128,249 | 127,514 | 128,136 | 130,118 | +2.24% |
| OLMoE | 16 | skewed | 64 | 130,802 | 108,102 | 106,341 | 105,132 | 106,105 | 122,599 | +18.88% |
| OLMoE | 16 | skewed | 256 | 92,577 | 74,741 | 71,508 | 69,634 | 71,143 | 96,969 | +23.15% |
| Granite | 1 | aligned | 8 | 27,648 | 27,603 | 27,603 | 26,850 | 26,949 | 27,325 | +2.53% |
| Granite | 1 | aligned | 64 | 27,648 | 25,683 | 25,231 | 23,099 | 23,443 | 24,709 | +15.21% |
| Granite | 1 | aligned | 192 | 18,842 | 18,222 | 17,649 | 16,118 | 16,601 | 18,488 | +11.89% |
| Granite | 1 | skewed | 8 | 27,648 | 27,603 | 27,603 | 26,850 | 26,949 | 27,325 | +2.53% |
| Granite | 1 | skewed | 64 | 27,648 | 25,683 | 25,231 | 23,099 | 23,443 | 24,709 | +15.21% |
| Granite | 1 | skewed | 192 | 18,842 | 18,222 | 17,649 | 16,118 | 16,601 | 18,488 | +11.89% |
| Granite | 4 | aligned | 8 | 15,783 | 15,783 | 15,783 | 15,673 | 15,768 | 15,615 | +0.10% |
| Granite | 4 | aligned | 64 | 15,783 | 15,783 | 15,774 | 14,566 | 15,509 | 14,505 | +1.74% |
| Granite | 4 | aligned | 192 | 15,783 | 15,765 | 15,378 | 11,459 | 13,924 | 11,751 | +11.78% |
| Granite | 4 | skewed | 8 | 27,648 | 27,613 | 27,549 | 26,938 | 27,237 | 27,381 | +1.49% |
| Granite | 4 | skewed | 64 | 27,586 | 24,597 | 23,811 | 22,772 | 23,377 | 25,021 | +15.26% |
| Granite | 4 | skewed | 192 | 19,278 | 17,822 | 17,005 | 16,044 | 16,604 | 19,875 | +13.87% |
| Granite | 8 | aligned | 8 | 6,942 | 6,942 | 6,942 | 6,912 | 6,939 | 6,871 | +0.04% |
| Granite | 8 | aligned | 64 | 6,942 | 6,942 | 6,942 | 6,395 | 6,887 | 6,409 | +0.79% |
| Granite | 8 | aligned | 192 | 6,942 | 6,942 | 6,942 | 5,296 | 6,768 | 5,281 | +2.51% |
| Granite | 8 | skewed | 8 | 18,432 | 18,306 | 18,136 | 17,980 | 18,070 | 18,255 | +1.96% |
| Granite | 8 | skewed | 64 | 18,319 | 15,989 | 15,630 | 15,255 | 15,532 | 16,690 | +15.21% |
| Granite | 8 | skewed | 192 | 14,137 | 11,106 | 10,613 | 10,481 | 10,562 | 13,260 | +25.29% |
| Granite | 12 | aligned | 8 | 7,806 | 7,806 | 7,806 | 7,785 | 7,805 | 7,737 | +0.01% |
| Granite | 12 | aligned | 64 | 7,806 | 7,806 | 7,806 | 7,176 | 7,751 | 7,217 | +0.70% |
| Granite | 12 | aligned | 192 | 7,806 | 7,806 | 7,806 | 5,898 | 7,589 | 6,021 | +2.78% |
| Granite | 12 | skewed | 8 | 27,648 | 27,442 | 27,171 | 26,920 | 27,083 | 27,423 | +2.04% |
| Granite | 12 | skewed | 64 | 27,505 | 24,145 | 23,495 | 22,745 | 23,359 | 25,239 | +15.07% |
| Granite | 12 | skewed | 192 | 19,325 | 17,007 | 16,285 | 15,781 | 16,168 | 20,376 | +16.34% |
