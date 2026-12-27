# Agent versions compared (judge j2)

Latest memo per company and version. Cost counts cached input at its discounted rate (cache write 1.25x, cache read 0.05x of normal input). v1 and v2 runs had no caching; v3 uses prompt caching.

## v1 vs v2 vs v3 on 5 companies (AAPL, GE, JPM, PFE, WMT)

| Measure | v1 | v2 | v3 |
|---|---|---|---|
| Claims judged | 111 | 147 | 158 |
| Supported | 80.2% | 95.9% | 96.2% |
| Partially supported | 18.9% | 3.4% | 3.2% |
| Unsupported | 0.9% (1) | 0.7% (1) | 0.6% (1) |
| Numbers without a citation | 9 | 1 | 1 |
| Claims citing an id that doesn't exist (e.g. "[same source]") | 0 | 0 | 0 |
| Avg input cost per memo (normal-token equivalents) | 9.4K | 39.0K | 46.1K |
| Avg output tokens per memo | 2.7K | 4.3K | 7.6K |
| Avg time per memo | 20 s | 33 s | 50 s |
| Avg tool calls per memo | 3.8 | 8.0 | 8.4 |
| Memos cut off (output limit) | 0 | 1 | 0 |


## v2 vs v3 on 10 companies (AAPL, CAT, DIS, GE, JPM, KO, MSFT, NVDA, PFE, WMT)

| Measure | v2 | v3 |
|---|---|---|
| Claims judged | 300 | 306 |
| Supported | 95.3% | 97.1% |
| Partially supported | 3.7% | 2.6% |
| Unsupported | 1.0% (3) | 0.3% (1) |
| Numbers without a citation | 3 | 3 |
| Claims citing an id that doesn't exist (e.g. "[same source]") | 2 | 0 |
| Avg input cost per memo (normal-token equivalents) | 36.6K | 44.7K |
| Avg output tokens per memo | 4.2K | 7.4K |
| Avg time per memo | 31 s | 50 s |
| Avg tool calls per memo | 8.0 | 8.2 |
| Memos cut off (output limit) | 1 | 0 |

