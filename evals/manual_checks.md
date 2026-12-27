# Manual checks: XBRL answer key vs. the 10-K

The XBRL answer key was manually verified against the consolidated financial statements in each company's SEC 10-K filing. 10-K amounts are in millions of USD and were compared after rounding to the nearest $0.1B.

**Validation date:** December 14, 2026 · **Status: PASSED (15 / 15)**

## AAPL — Apple Inc. (fiscal year ending 2026-09-26)

10-K: https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/aapl-20260926.htm

| Item | Our XBRL value | 10-K says | Match? | Note |
|---|---|---|---|---|
| Revenue | $478.8B | $478,834M | ✓ | Total net sales |
| Net income | $132.2B | $132,175M | ✓ | Net income |
| Total assets | $404.5B | $404,548M | ✓ | Total assets |
| Equity | $112.1B | $112,093M | ✓ | Total shareholders' equity |
| Long-term debt | $68.2B | $68,208M | ✓ | Noncurrent term debt; excludes $9,906M current term debt |

## JPM — JPMorgan Chase & Co. (fiscal year ending 2025-12-31)

10-K: https://www.sec.gov/Archives/edgar/data/19617/000162828026008131/jpm-20251231.htm

| Item | Our XBRL value | 10-K says | Match? | Note |
|---|---|---|---|---|
| Revenue | $182.4B | $182,447M | ✓ | Total net revenue |
| Net income | $57.0B | $57,048M | ✓ | Net income |
| Total assets | $4,424.9B | $4,424,900M | ✓ | Total assets |
| Equity | $362.4B | $362,438M | ✓ | Total stockholders' equity |
| Long-term debt | $435.2B | $435,206M | ✓ | Long-term debt as reported on the balance sheet |

## WMT — Walmart Inc. (fiscal year ending 2026-01-31)

10-K: https://www.sec.gov/Archives/edgar/data/104169/000010416926000055/wmt-20260131.htm

| Item | Our XBRL value | 10-K says | Match? | Note |
|---|---|---|---|---|
| Revenue | $713.2B | $713,163M | ✓ | Total revenues, including membership and other income |
| Net income | $21.9B | $21,893M | ✓ | Net income attributable to Walmart |
| Total assets | $284.7B | $284,668M | ✓ | Total assets |
| Equity | $99.6B | $99,617M | ✓ | Walmart shareholders' equity, excluding noncontrolling interests |
| Long-term debt | $34.6B | $34,624M | ✓ | Excludes $3,542M due within one year |

## Notes

- **Revenue terminology:** Apple reports total net sales, JPMorgan total net revenue, and Walmart total revenues. The XBRL answer key captures each company's own revenue measure.
- **Walmart net income:** consolidated net income was $22,270M; net income attributable to Walmart was $21,893M. The XBRL value matches the latter.
- **Walmart equity:** total shareholders' equity was $105,887M including noncontrolling interests. The XBRL value matches Walmart shareholders' equity of $99,617M.
- **Long-term debt:** Apple and Walmart report current and noncurrent debt separately, and the XBRL values match the noncurrent portions.
- **Known inconsistency (from the code side):** for JPM, the only long-term debt tag available (`LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities`) *includes* debt due within a year, while Apple and Walmart use noncurrent-only tags. So debt-to-equity is not perfectly comparable across companies. The test questions are unaffected (each answer matches that company's 10-K), but memos should not compare debt ratios across industries without noting this.
- **Rounding:** all 15 values match after converting millions to billions and rounding to one decimal place.

## Validation summary

| Company | Checked | Matched | Mismatched | Accuracy |
|---|---|---|---|---|
| AAPL | 5 | 5 | 0 | 100% |
| JPM | 5 | 5 | 0 | 100% |
| WMT | 5 | 5 | 0 | 100% |
| **Total** | **15** | **15** | **0** | **100%** |
