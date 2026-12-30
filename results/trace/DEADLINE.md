# How much sharing fits inside one pass over the lanes?

The Blood scheduler kept the original service bound while favoring work near the current layer. Each parked lane received some service within as many owner turns as there were lanes. The comparison changes only the choice of owner. Both policies group up to four selected experts with eight slots, no intentional waiting and the same graph delays.

In 162 matched cohorts, all **6,679,684** ordered events matched an independent replay, including **2,951,936** rank destinations. Pooled by route set, arrival profile and lane count, ordering cut logical loads in **29** settings, added loads in **2** and tied in **3**. The same trace can contribute to multiple settings. These are CPU replays with synthetic clocks. Neither the weights nor a storage device were timed.

Rate compares the summed time for each setting. Slowest compares the longest individual request across its cohorts, timed from that lane's scheduled arrival. Positive percentages favor the new order. Tight turns had a fully booked prefix shorter than the lane count. The final load column gives a separate comparison with the older sweep, which permits 32 extra turns. A smaller load count need not mean a faster response.

| Model | Profile | Lanes | Cohorts | Cyclic loads | Ordered loads | Ordered ranges | Rate | Slowest | Tight turns | Gap / limit | Relaxed sweep loads |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| olmoe | stagger | 1 | 36 | 147,456 | 147,456 | 132,773 | +0.0% | +0.0% | 0.0% | 1 / 1 | 147,456 |
| olmoe | stagger | 2 | 18 | 147,193 | 147,330 | 132,619 | +0.4% | +0.6% | 70.8% | 2 / 2 | 147,456 |
| olmoe | stagger | 3 | 12 | 141,903 | 142,298 | 124,693 | -0.2% | -0.0% | 80.2% | 3 / 3 | 147,456 |
| olmoe | stagger | 4 | 9 | 138,751 | 132,068 | 110,000 | +5.7% | +5.3% | 78.1% | 4 / 4 | 147,456 |
| olmoe | stagger | 5 | 7 | 127,527 | 121,712 | 97,917 | +5.5% | +4.0% | 75.0% | 5 / 5 | 101,383 |
| olmoe | stagger | 6 | 6 | 129,567 | 123,199 | 97,913 | +5.9% | +3.7% | 76.5% | 6 / 6 | 96,685 |
| olmoe | stagger | 7 | 5 | 123,835 | 117,366 | 92,502 | +6.0% | +2.3% | 75.4% | 7 / 7 | 88,335 |
| olmoe | stagger | 8 | 4 | 111,497 | 105,496 | 81,549 | +6.4% | +4.9% | 75.4% | 8 / 8 | 76,356 |
| olmoe | stagger | 9 | 4 | 124,781 | 116,060 | 87,122 | +8.6% | +5.8% | 73.2% | 9 / 9 | 81,303 |
| olmoe | stagger | 10 | 3 | 102,720 | 85,449 | 57,299 | +24.1% | +15.5% | 58.1% | 10 / 10 | 63,805 |
| olmoe | stagger | 11 | 3 | 110,635 | 94,335 | 64,557 | +19.8% | +7.3% | 63.3% | 11 / 11 | 67,556 |
| olmoe | stagger | 12 | 3 | 121,305 | 87,327 | 52,840 | +44.5% | +28.1% | 46.7% | 12 / 12 | 68,488 |
| olmoe | stagger | 13 | 2 | 86,514 | 56,841 | 30,950 | +60.0% | +30.3% | 39.0% | 13 / 13 | 47,627 |
| olmoe | stagger | 14 | 2 | 90,898 | 50,890 | 22,364 | +90.9% | +46.9% | 15.0% | 14 / 14 | 48,448 |
| olmoe | stagger | 15 | 2 | 96,293 | 51,640 | 21,748 | +99.3% | +49.8% | 9.7% | 15 / 15 | 49,287 |
| olmoe | stagger | 16 | 2 | 102,833 | 55,564 | 24,722 | +96.1% | +44.8% | 19.9% | 16 / 16 | 50,252 |
| olmoe | burst | 16 | 2 | 100,967 | 49,836 | 18,923 | +116.8% | +54.1% | 2.1% | 16 / 16 | 49,540 |
| olmoe | cheap | 16 | 2 | 114,507 | 102,853 | 76,128 | +7.5% | +6.1% | 49.4% | 16 / 16 | 77,165 |
| olmoe | slow_graph | 16 | 2 | 112,030 | 104,961 | 78,630 | +8.2% | +6.0% | 54.9% | 16 / 16 | 85,341 |
| granite | stagger | 1 | 12 | 27,648 | 27,648 | 21,999 | +0.0% | +0.0% | 0.0% | 1 / 1 | 27,648 |
| granite | stagger | 2 | 6 | 27,648 | 27,648 | 21,999 | +0.6% | +0.7% | 68.6% | 2 / 2 | 27,648 |
| granite | stagger | 3 | 4 | 25,009 | 23,666 | 17,522 | +6.3% | -0.1% | 65.1% | 3 / 3 | 27,648 |
| granite | stagger | 4 | 3 | 25,832 | 24,307 | 18,057 | +6.7% | +4.9% | 76.6% | 4 / 4 | 27,648 |
| granite | stagger | 5 | 2 | 18,626 | 17,276 | 11,465 | +7.8% | +5.5% | 61.2% | 5 / 5 | 18,111 |
| granite | stagger | 6 | 2 | 20,822 | 16,982 | 10,170 | +24.2% | +14.1% | 47.6% | 6 / 6 | 13,996 |
| granite | stagger | 7 | 1 | 12,557 | 8,898 | 4,876 | +46.5% | +30.6% | 37.9% | 7 / 7 | 7,137 |
| granite | stagger | 8 | 1 | 14,326 | 9,145 | 4,638 | +60.8% | +37.4% | 34.7% | 8 / 8 | 7,526 |
| granite | stagger | 9 | 1 | 14,989 | 8,405 | 3,925 | +81.4% | +45.7% | 18.6% | 9 / 9 | 7,315 |
| granite | stagger | 10 | 1 | 16,480 | 8,905 | 3,913 | +88.9% | +47.0% | 19.7% | 10 / 10 | 8,778 |
| granite | stagger | 11 | 1 | 17,909 | 8,981 | 3,843 | +103.7% | +50.5% | 18.4% | 11 / 11 | 8,718 |
| granite | stagger | 12 | 1 | 19,783 | 8,404 | 3,318 | +136.9% | +58.9% | 8.2% | 12 / 12 | 8,156 |
| granite | burst | 12 | 1 | 18,627 | 7,806 | 2,713 | +140.7% | +58.4% | 0.5% | 7 / 12 | 7,806 |
| granite | cheap | 12 | 1 | 24,174 | 22,934 | 16,293 | +2.5% | +4.0% | 47.6% | 12 / 12 | 20,504 |
| granite | slow_graph | 12 | 1 | 22,837 | 21,667 | 14,922 | +6.1% | +5.7% | 46.3% | 12 / 12 | 20,343 |

[Order and guarantee](../../docs/service-model.md) · [Every cohort](deadline.json) · [Controls](controller.json) · [Cost and arrival model](../../docs/sweep.md)
