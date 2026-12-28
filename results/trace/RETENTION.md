# Cache replacement on recorded routes

A positive percentage means fewer loads than shared LRU. The dispatch column counts each joint execution once. The rank column gives one vote per consumer. The floor can see the future and bypass the cache. All three online policies must install each miss. [Design](../../docs/retention.md) · [Per-cohort counts](retention.csv) · [Original wave counts](waves.csv)

## Primary comparison

The dispatch counter achieved the 5% reduction threshold in **2 of 4** primary cells. These measurements count expert groups, with no model of execution time.

| Model | Requests | Waves | Slots | Cohorts | LRU | Dispatch | Saving | Rank | Saving | Floor |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| OLMoE | 16 | aligned | 64 | 2 | 49,540 | 49,540 | +0.00% | 47,614 | +3.89% | 45,572 |
| OLMoE | 16 | skewed | 64 | 2 | 130,802 | 108,102 | +17.35% | 108,102 | +17.35% | 86,174 |
| Granite | 12 | aligned | 64 | 1 | 7,806 | 7,806 | +0.00% | 7,639 | +2.14% | 7,102 |
| Granite | 12 | skewed | 64 | 1 | 27,505 | 24,145 | +12.22% | 24,145 | +12.22% | 16,992 |

## All settings

The following rows include the four primary cells. The larger capacity covers a quarter of each model’s expert groups. Each row pools all complete disjoint cohorts.

| Model | Requests | Waves | Slots | Cohorts | LRU | Dispatch | Saving | Rank | Saving | Floor |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| OLMoE | 1 | aligned | 8 | 36 | 147,456 | 146,082 | +0.93% | 146,082 | +0.93% | 138,554 |
| OLMoE | 1 | aligned | 64 | 36 | 147,456 | 111,609 | +24.31% | 111,609 | +24.31% | 85,558 |
| OLMoE | 1 | aligned | 256 | 36 | 63,037 | 61,260 | +2.82% | 61,260 | +2.82% | 38,434 |
| OLMoE | 1 | skewed | 8 | 36 | 147,456 | 146,082 | +0.93% | 146,082 | +0.93% | 138,554 |
| OLMoE | 1 | skewed | 64 | 36 | 147,456 | 111,609 | +24.31% | 111,609 | +24.31% | 85,558 |
| OLMoE | 1 | skewed | 256 | 36 | 63,037 | 61,260 | +2.82% | 61,260 | +2.82% | 38,434 |
| OLMoE | 4 | aligned | 8 | 9 | 111,568 | 111,568 | +0.00% | 111,185 | +0.34% | 109,336 |
| OLMoE | 4 | aligned | 64 | 9 | 111,568 | 111,538 | +0.03% | 102,154 | +8.44% | 93,712 |
| OLMoE | 4 | aligned | 256 | 9 | 111,568 | 83,875 | +24.82% | 76,422 | +31.50% | 44,729 |
| OLMoE | 4 | skewed | 8 | 9 | 138,907 | 143,769 | -3.50% | 143,769 | -3.50% | 130,509 |
| OLMoE | 4 | skewed | 64 | 9 | 134,959 | 121,506 | +9.97% | 121,506 | +9.97% | 97,377 |
| OLMoE | 4 | skewed | 256 | 9 | 109,497 | 82,656 | +24.51% | 82,656 | +24.51% | 45,382 |
| OLMoE | 8 | aligned | 8 | 4 | 74,256 | 74,256 | +0.00% | 74,148 | +0.15% | 73,264 |
| OLMoE | 8 | aligned | 64 | 4 | 74,256 | 74,256 | +0.00% | 70,348 | +5.26% | 66,320 |
| OLMoE | 8 | aligned | 256 | 4 | 74,256 | 74,256 | +0.00% | 58,506 | +21.21% | 42,512 |
| OLMoE | 8 | skewed | 8 | 4 | 131,046 | 127,820 | +2.46% | 127,820 | +2.46% | 115,624 |
| OLMoE | 8 | skewed | 64 | 4 | 112,056 | 107,199 | +4.33% | 107,199 | +4.33% | 83,932 |
| OLMoE | 8 | skewed | 256 | 4 | 92,040 | 73,433 | +20.22% | 73,433 | +20.22% | 43,243 |
| OLMoE | 12 | aligned | 8 | 3 | 67,449 | 67,449 | +0.00% | 67,396 | +0.08% | 66,705 |
| OLMoE | 12 | aligned | 64 | 3 | 67,449 | 67,449 | +0.00% | 64,598 | +4.23% | 61,497 |
| OLMoE | 12 | aligned | 256 | 3 | 67,449 | 67,449 | +0.00% | 56,237 | +16.62% | 43,641 |
| OLMoE | 12 | skewed | 8 | 3 | 147,451 | 144,236 | +2.18% | 144,236 | +2.18% | 135,001 |
| OLMoE | 12 | skewed | 64 | 3 | 146,743 | 120,925 | +17.59% | 120,925 | +17.59% | 95,511 |
| OLMoE | 12 | skewed | 256 | 3 | 106,666 | 83,975 | +21.27% | 83,975 | +21.27% | 47,902 |
| OLMoE | 16 | aligned | 8 | 2 | 49,540 | 49,540 | +0.00% | 49,506 | +0.07% | 49,044 |
| OLMoE | 16 | aligned | 64 | 2 | 49,540 | 49,540 | +0.00% | 47,614 | +3.89% | 45,572 |
| OLMoE | 16 | aligned | 256 | 2 | 49,540 | 49,540 | +0.00% | 42,132 | +14.95% | 33,668 |
| OLMoE | 16 | skewed | 8 | 2 | 131,070 | 128,736 | +1.78% | 128,736 | +1.78% | 122,712 |
| OLMoE | 16 | skewed | 64 | 2 | 130,802 | 108,102 | +17.35% | 108,102 | +17.35% | 86,174 |
| OLMoE | 16 | skewed | 256 | 2 | 92,577 | 74,741 | +19.27% | 74,741 | +19.27% | 41,981 |
| Granite | 1 | aligned | 8 | 12 | 27,648 | 27,603 | +0.16% | 27,603 | +0.16% | 26,592 |
| Granite | 1 | aligned | 64 | 12 | 27,648 | 25,683 | +7.11% | 25,683 | +7.11% | 19,909 |
| Granite | 1 | aligned | 192 | 12 | 18,842 | 18,222 | +3.29% | 18,222 | +3.29% | 11,367 |
| Granite | 1 | skewed | 8 | 12 | 27,648 | 27,603 | +0.16% | 27,603 | +0.16% | 26,592 |
| Granite | 1 | skewed | 64 | 12 | 27,648 | 25,683 | +7.11% | 25,683 | +7.11% | 19,909 |
| Granite | 1 | skewed | 192 | 12 | 18,842 | 18,222 | +3.29% | 18,222 | +3.29% | 11,367 |
| Granite | 4 | aligned | 8 | 3 | 15,783 | 15,783 | +0.00% | 15,783 | +0.00% | 15,519 |
| Granite | 4 | aligned | 64 | 3 | 15,783 | 15,783 | +0.00% | 15,230 | +3.50% | 13,671 |
| Granite | 4 | aligned | 192 | 3 | 15,783 | 15,765 | +0.11% | 13,412 | +15.02% | 9,517 |
| Granite | 4 | skewed | 8 | 3 | 27,648 | 27,613 | +0.13% | 27,613 | +0.13% | 26,215 |
| Granite | 4 | skewed | 64 | 3 | 27,586 | 24,597 | +10.84% | 24,597 | +10.84% | 18,167 |
| Granite | 4 | skewed | 192 | 3 | 19,278 | 17,822 | +7.55% | 17,822 | +7.55% | 9,995 |
| Granite | 8 | aligned | 8 | 1 | 6,942 | 6,942 | +0.00% | 6,937 | +0.07% | 6,854 |
| Granite | 8 | aligned | 64 | 1 | 6,942 | 6,942 | +0.00% | 6,762 | +2.59% | 6,238 |
| Granite | 8 | aligned | 192 | 1 | 6,942 | 6,942 | +0.00% | 6,147 | +11.45% | 4,830 |
| Granite | 8 | skewed | 8 | 1 | 18,432 | 18,306 | +0.68% | 18,306 | +0.68% | 16,121 |
| Granite | 8 | skewed | 64 | 1 | 18,319 | 15,989 | +12.72% | 15,989 | +12.72% | 11,382 |
| Granite | 8 | skewed | 192 | 1 | 14,137 | 11,106 | +21.44% | 11,106 | +21.44% | 6,075 |
| Granite | 12 | aligned | 8 | 1 | 7,806 | 7,806 | +0.00% | 7,806 | +0.00% | 7,718 |
| Granite | 12 | aligned | 64 | 1 | 7,806 | 7,806 | +0.00% | 7,639 | +2.14% | 7,102 |
| Granite | 12 | aligned | 192 | 1 | 7,806 | 7,806 | +0.00% | 7,032 | +9.92% | 5,694 |
| Granite | 12 | skewed | 8 | 1 | 27,648 | 27,442 | +0.75% | 27,442 | +0.75% | 25,248 |
| Granite | 12 | skewed | 64 | 1 | 27,505 | 24,145 | +12.22% | 24,145 | +12.22% | 16,992 |
| Granite | 12 | skewed | 192 | 1 | 19,325 | 17,007 | +11.99% | 17,007 | +11.99% | 9,403 |
