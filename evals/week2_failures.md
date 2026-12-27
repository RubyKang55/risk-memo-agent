# Week 2 failure log

Read every memo and its trace (`traces/`). Record each problem here, even small ones.
These become the test cases and the fixes for v2 and v3 (Weeks 3-4).

**Failure types**
- **Wrong citation**: the fact is true, but the cited passage doesn't say it.
- **Unsupported claim**: no tool output supports the fact at all (hallucination).
- **Wrong number**: a number differs from the tool output.
- **Tool error**: a tool failed or returned nothing useful.
- **Template/prompt issue**: the instructions make the agent do something wrong or awkward.

## Run 1 - AAPL (Dec 15, 2026, claude-sonnet-5-5)

Trace: `traces/AAPL-20261215-123951.jsonl` · 2 model calls · 4 tool calls · ~7.8K input + 2.7K output tokens · 32 s

**What went well:** all checked facts are true; ratios correct (D/E 68.2 / 112.1 = 0.608, net margin 27.6%); wrote "Not found" for interest coverage instead of guessing (Apple no longer reports interest expense).

| # | Type | What happened | Evidence | Fix idea |
|---|---|---|---|---|
| 1 | Wrong citation | "New tariffs began in the second quarter of 2025" cited to `Item 7 · #3`, which doesn't contain it | The sentence is in `Item 1A · #5` and `Item 7 · #2` | Week 3 claim checker should catch this; v3 verifier re-checks each citation |
| 2 | Wrong citation | Overall-risk sentence mentions tariffs and antitrust but cites only the XBRL source | XBRL data has no tariff or antitrust facts | Prompt: summary sentences must cite the passages behind each risk |
| 3 | Tool error | News check empty: `get_news` failed with "Expecting value" (GDELT sent non-JSON text) | Trace: `news unavailable: Expecting value: line 1 column 1` | Cause found: GDELT rate limit (HTTP 429, "one request every 5 seconds"), likely shared network. Tool now backs off 10/20/40 s and caches news for 24 h |
| 4 | Template/prompt issue | Prompt rule 1 says every number must come from `get_financials`, but the agent (correctly) used Greater China sales $82.4B, up 28%, from the 10-K segment table | `Item 7 · #4` has the table | Change rule to "every number must come from a tool result and be cited" |
| 5 | Template/prompt issue | Ratios shown with 3 decimals (1.023, 0.608) | - | Format: 2 decimals for ratios, % for margins/growth |

**Change after run 1:** GDELT stayed blocked (HTTP 429 on every retry), so the news tool was replaced by `get_recent_events` (SEC 8-K filings, last 180 days, risk items flagged). The memo section is now "Recent SEC events". Runs from here on use the new tool.

## Run 2 - JPM (Dec 15, 2026)

Trace: `traces/JPM-20261215-125151.jsonl` · 4 tool calls (financials, 8-K events, 2 searches) · ~15.7K input + 3.1K output tokens · 19 s

**What went well:** all numbers match the tool output; it correctly explained that negative operating cash flow is normal for a bank; 8-K section lists the filings without inventing details; it named the missing bank measures itself (capital ratios, loan-loss reserves, liquidity coverage).

| # | Type | What happened | Evidence | Fix idea |
|---|---|---|---|---|
| 6 | Template/prompt issue | 3 of 6 template ratios are "Not found" (current ratio, interest coverage, free cash flow): banks don't report them | Expected (see Week 1 notes) | Industry-aware template: for banks use capital (CET1), liquidity (LCR), credit-loss reserves, net interest income |
| 7 | Retrieval | Both searches returned only MD&A passages, even the query starting "Item 1A risk factors". Top 3 risks therefore aren't from the Risk Factors section | Trace: all hits are `Item 7`. JPM's MD&A has ~360 chunks vs ~100 for Item 1A, so it crowds out 1A | Add a `section` filter to `search_filing` (v2 retrieval), or return the best hits from each section |
| 8 | ~~Wrong citation / unsupported~~ **Not an error (corrected in Week 3)** | "Mortgage servicing rights and mortgage commitments" cited to `Item 7 · #289` | My keyword check searched for "mortgage servicing" and missed that the passage says "**MSRs**" (the standard abbreviation) and "Mortgage commitments". The Week 3 judge caught this. | Lesson: keyword checks miss abbreviations; use the model judge plus human grading |
| 9 | Weak reasoning | "Why it matters now" links don't follow: credit risk "matters now because revenue growth slowed"; principal-investment risk "because debt-to-equity rose" | Memo text | Rubric item for "why now" quality; prompt: the "why now" must come from the filing, not a loosely related ratio |
| 10 | Template/prompt issue | Same as #4: rule 1 says all numbers come from `get_financials`, but the best facts ($774.0B portfolio, AA+) come from the 10-K | `Item 7 · #282` | Fix rule 1 (already logged) |

## Runs 3-5 - WMT, PFE, GE (Dec 15, 2026)

Traces: `traces/WMT-20261215-125412.jsonl`, `traces/PFE-20261215-125443.jsonl`, `traces/GE-20261215-125509.jsonl`

**What went well:** all 12 cited 10-K passages checked contain the stated facts (WMT tariffs/fiscal 2027, under one-third imported, 19% international, Canada/Mexico/Flipkart; PFE 2026-2030 exclusivity losses, $1.5B 2026 impact, Sept 2025 MFN agreement, Seagen/Metsera debt; GE airline concentration, run-off insurance). Item 1A was found for all three (unlike JPM). PFE's Medium rating is well argued from the filing.

| # | Type | What happened | Evidence | Fix idea |
|---|---|---|---|---|
| 11 | Data gap | WMT total liabilities "not reported" | WMT has no `Liabilities` tag; it reports `LiabilitiesAndStockholdersEquity` and equity incl. noncontrolling interests | Compute total liabilities = liabilities-and-equity minus total equity when the tag is missing |
| 12 | Data gap | PFE and GE interest coverage "Not found" | Neither tags `OperatingIncomeLoss` (GE stopped in 2012) | Fallback: EBIT = pre-tax income + interest expense |
| 13 | Data gap | GE free cash flow "Not found (capex not reported)" | GE uses `PaymentsToAcquireProductiveAssets` (to 2025), not `PaymentsToAcquirePropertyPlantAndEquipment` (stops 2022) | Add the tag to the lookup table |
| 14 | Data gap | GE interest expense missing too | GE's `InterestExpense` stops in 2012; needs its current tag | Find GE's interest tag and add it |
| 15 | Rating affected by gaps | GE rated Medium partly because "the tools returned no interest coverage or free cash flow" | Overall-risk sentence | Fixing #12-14 changes the inputs; re-run and compare |
| 16 | Weak reasoning | Same as #9: GE "revenue grew 18.5%, and that growth raises the cost of any quality lapse"; "current ratio fell, so little cushion if customers weaken" | Memo text | Same fix as #9 |
| 17 | Missing citations | Some "What would change this view" bullets (PFE, GE) have no citation; GE cites only the FY2025 source for FY2024 numbers | Memo text | Prompt: cite every bullet that states a fact; cite each year's source |
| 18 | Name | GE memo is titled "General Electric Company"; the company is now GE Aerospace | `get_financials` returns the SEC name | Return `DISPLAY_NAMES` from `get_financials` |
| 19 | Formatting | Ratios with 3 decimals again (WMT 0.79 vs 0.823, 12.867) | Same as #5 | Round ratios in the tool output |

## Baseline summary (v1, 5 memos)

- **Citation accuracy (spot check):** 21 of 22 checked 10-K citations support the claim (AAPL 4/5, JPM 5/5, WMT 4/4, PFE 6/6, GE 2/2). All numbers matched the tool output. *(Originally reported as 20/22; corrected in Week 3: the JPM "mortgage servicing" claim was correct; the passage says "MSRs".)* 2 citation errors: AAPL #1 (true fact, wrong passage), JPM #8 (passage doesn't mention mortgage servicing).
- **Biggest quality problem:** retrieval (JPM never reached Risk Factors) and weak "why it matters now" reasoning.
- **Data gaps:** 4 missing XBRL fields across WMT, PFE and GE make ratios "Not found" and affected one rating.
- **Template:** doesn't fit banks.
- **Cost:** about 10K-20K tokens and 20-35 s per memo.

## Fixes for v2

### Data fixes (Dec 15, 2026) - affect every version, so done first

| Issue | Fix | Result |
|---|---|---|
| #11 WMT total liabilities | If `Liabilities` is missing, total liabilities = `LiabilitiesAndStockholdersEquity` - total equity (incl. noncontrolling interests). Marked as `derived`; test questions skip derived values | WMT $178.8B (= $284.7B - $105.9B, the equity hand-checked in Week 1) |
| #12 PFE/GE interest coverage | If operating income is missing, coverage = (pre-tax income + interest expense) / interest expense; the basis is returned with the ratio | PFE 3.8x |
| #12b (new) JPM coverage after the fix showed 1.7x, which is misleading | Banks (no current/non-current split) get no coverage: "not meaningful for banks (interest is mostly paid to depositors)" | JPM, GS, AXP: not meaningful; V (payments, not a bank) 37.1x |
| #13 GE capex | Added `PaymentsToAcquireProductiveAssets` | GE free cash flow $7.3B (= $8.5B - $1.3B) |
| #14 GE interest expense | GE reports it under a company-specific tag, which the SEC's companyfacts data doesn't include | Left as "Not found" (honest); documented |
| #18 GE name | `get_financials` returns plain names (`DISPLAY_NAMES`) | "GE Aerospace", "Walmart", ... |
| #19 Ratio decimals | Current ratio and D/E rounded to 2 decimals, coverage to 1 | 0.79, 0.35, 12.9x |

Tests: 27 offline checks (2 new: bank coverage, pre-tax fallback).

### Retrieval fix (Dec 15, 2026)

| Issue | Fix | Result |
|---|---|---|
| #7 JPM searches returned only MD&A; Top 3 risks never came from Risk Factors | `search_filing` takes `section`: `risk_factors` (Item 1A), `mdna` (Item 7) or `both` (default). `both` returns the best half from each section, so a long MD&A can't crowd out Item 1A. The tool description tells the agent when to use each | Same JPM query as run 2: before 0 of 5 hits from Item 1A; now 3 of 6 with `both`, 6 of 6 with `risk_factors` |

Tests: 28 offline checks (new: section filter).

### Prompt v2 (Dec 15, 2026) - `agent/prompts/memo_v2.md`

v1 (`memo_system.md`) is kept unchanged. Run either with `python -m agent.agent JPM --prompt v1` or `--prompt v2` (default). Trace file names now include the prompt version.

| Issue | Change in v2 |
|---|---|
| #4, #10 rule 1 forbade 10-K numbers | Numbers may come from any tool result (financials, 10-K passage, 8-K), copied exactly and cited |
| #1, #2, #8 wrong or missing citations | "The cited source must itself contain that fact. If you can't point to a retrieved passage that says it, don't write it." Overall-risk sentence must cite the passages behind each reason |
| #7 risks not from Risk Factors | Step 2: search `section="risk_factors"` at least twice; pick the 3 risks that matter most now |
| #9, #16 weak "why now" | Step 3: "why now" must be MD&A or 8-K evidence about that same risk; linking to an unrelated ratio is explicitly forbidden; otherwise say the filing gives no specific recent development |
| #6 template doesn't fit banks | Bank version (null current assets/liabilities): no current ratio, coverage or FCF; adds CET1, LCR, allowance for credit losses, net charge-off rate from the MD&A |
| #17 uncited bullets, one-year citations | Cite every factual bullet; cite both years' sources when comparing |
| #5, #19 decimals | Ratios as given by the tool (now rounded); margins and growth as % |

Also: `max_steps` raised from 12 to 15 (v2 does more searches).

## Next: re-run the same 5 companies with v2 and compare with the baseline above.

## v2 results

### AAPL v2 (Dec 15, 2026)

Trace: `traces/AAPL-v2-20261215-163036.jsonl` · 8 tool calls (searches: risk_factors, risk_factors, risk_factors, mdna, mdna, mdna) · 36.1K input + 4.0K output tokens · 34 s

- **Citations: 13 of 13 checked support the claim** (v1: 4 of 5). The v1 wrong citation (Q2 2025 tariffs) is now cited to `Item 1A · #5`, which contains it.
- **New risk with real "why now":** rising memory and storage costs that Apple "expects to intensify", partly offsetting the gross-margin gain (`Item 7 · #1`, `#7`). v1 missed this.
- Structure works: each risk cites Risk Factors for "what it is" and the MD&A for "why now"; both years cited when comparing; ratios rounded.

| # | Type | What happened | Fix idea |
|---|---|---|---|
| 20 | Prompt too strict | Antitrust risk: "The filing gives no specific recent development", but Risk Factors `Item 1A · #70` has one (Google search ruling under appeal by DOJ and Google), which v1 used | Allow dated, recent events stated in Risk Factors to count as "why now" (v2.1) |

### JPM v2 (Dec 15, 2026)

Trace: `traces/JPM-v2-20261215-163320.jsonl` · 8 tool calls (6 searches: 2 risk_factors, 4 mdna) · 37.2K input + 4.8K output tokens · 36 s

- **Citations: 14 of 15 checked support the claim** (v1: 4 of 5). The one miss is "off by one": "estimated losses related to borrower fraud" is cited to `Item 7 · #24` but is in the next passage, `#25`.
- **Top 3 risks now come from Risk Factors** (`Item 1A · #35, #48, #55, #37`); v1 had none.
- **Bank template works:** no current ratio, coverage or FCF. CET1 14.6% (Standardized) / 14.1% (Advanced) vs 11.5% required, down from 15.7% / 15.8% (`#154`); average LCR 111% vs 113% (`#187`), lower "primarily because of stock repurchases and dividends" (`#188`); allowance for credit losses $31.2B (`#273`); SLR 5.8% vs 5.0% (`#156`). Net charge-off *rate* honestly "Not found as a rate" (dollar amounts given instead).
- **"Why now" is now real evidence about the same risk:** provision for credit losses $14.2B vs $10.7B, credit card $10.8B vs $9.3B (`#24`, `#25`); RWA up to $1.98T incl. ~$23B from the Apple Card transaction (`#154`); net yield down 13 bps to 2.50% on deposit margin compression (`#23`). v1 linked credit risk to slower revenue growth.

| # | Type | What happened | Fix idea |
|---|---|---|---|
| 21 | Wrong citation (off by one) | Borrower-fraud remark cited to `#24`, actually in `#25` | Claim checker (Week 3) will catch these; v3 verifier can re-cite to the passage that contains the fact |

### WMT, PFE, GE v2 (Dec 15, 2026)

- **WMT: 15 of 15 checked citations support the claim.** New, well-evidenced "why now": operating income fell to 4.2% of net sales from 4.4% (`Item 7 · #22`); about $0.9B higher self-insured liability claims (`#25`); open U.S. Attorney's Office money-transfer investigation (`#57`).
- **PFE: 13 of 13.** Product concentration (12 products = 65% of revenue, Eliquis 13%); Eliquis government-set price from Jan 1, 2026 and IRA Part D redesign cutting 2025 revenue by about $1B (`Item 7 · #17`); $9.7B debt proceeds and $6.9B paid for Metsera; ratings A2/A stable.
- **GE: 13 of 13** (several claims cite 2-3 passages; each fact is in one of them; some numbers come from tables in millions, e.g. total RPO $190,564M = $190.6B). Free cash flow now $7.3B (data fix); rating still Medium, but now justified by leverage (D/E 1.1, current ratio 1.04) and the supply-chain evidence, not by missing data (#15 resolved).

## v1 vs v2 - manual review of the same 5 memos

| Measure | v1 (baseline) | v2 |
|---|---|---|
| Checked 10-K citations that support the claim | 21 / 22 (95%)* | **68 / 69 (99%)** |
| Top-3 risks sourced from Risk Factors (Item 1A) | 12 / 15 (JPM 0 / 3) | **15 / 15** |
| "Why now" backed by evidence about the same risk | weak in JPM and GE | **14 / 15** (AAPL antitrust: "no specific recent development", #20) |
| Bank memo uses bank measures | No (3 ratios "Not found") | **Yes** (CET1, LCR, credit-loss allowance, SLR) |
| Ratios "Not found" because of data gaps | 6 (WMT, PFE, GE) | **1** (GE interest coverage, honestly unavailable) |
| Avg input / output tokens per memo | 9.4K / 2.7K | 39.0K / 4.3K (**~4x input**) |
| Avg time per memo | 20 s | 33 s |
| Avg tool calls per memo | 3.8 | 8.0 |

Ratings unchanged (AAPL Low, JPM Low, WMT Low, PFE Medium, GE Medium), but every rating is now explained with cited evidence.

**Caveats:** 5 companies, citations checked by keyword search of the cited passage (not a full reading of every claim). Week 3 replaces this with an automated claim checker on more memos.

**Remaining issues for v3:** #20 (prompt too strict: dated events in Risk Factors should count as "why now"), #21 (off-by-one citation), token cost (~4x; try fewer or shorter passages per search).

## Found in Week 4

| # | Type | What happened | Fix |
|---|---|---|---|
| 22 | Truncation | The v2 JPM memo was cut off mid-sentence ("...or the SLR falling towar"): its last step hit the 4,000 output-token limit (`stop_reason: max_tokens`). The other v2 memos used 3.0-3.5K, close to the limit. Found by checking every trace's last step | Limit raised to 8,000; a cut-off memo now logs a warning in the trace and prints one. The v2 JPM claim results cover the memo as written (the missing tail had no claims checked) |
| 23 | Evaluation bug (mine) | v3's verifier flagged 6 good JPM claims: the citation shorthand `[... · Item 7 · #186; #187]` was expanded to `... · Item 7 · 187` (missing `#`), so that passage "wasn't retrieved" | Fixed in `split_ids`, test added. No earlier judge result or human-graded row used this shorthand, so Week 3 numbers are unaffected. The revision step correctly changed nothing |

## v3 (verifier) on JPM, Dec 19, 2026

| Run | What the verifier did | Input cost (normal-token equivalents) |
|---|---|---|
| v3 try 1 | Flagged 6 good claims: all caused by my citation-shorthand bug (#23). Revision correctly changed nothing | 107K (no caching, full-memo revision) |
| v3 try 2 | 1 real flag: "100% LCR minimum" not in the cited passages; fixed by adding `#186`, which states it (checked) | 107K |
| v3 try 3 | **Caught a real number error**: draft swapped the CET1 figures ("Standardized 14.6% (14.1% in 2024). Advanced 15.7%"); fixed to Standardized 14.6% (15.7%), Advanced 14.1% (15.8%). Also narrowed an over-broad "Basel III, GSIB surcharge and TLAC" claim to what the passage says. **Over-strict**: deleted a correct scenario bullet ("charge-offs returning toward the prior-year 0.12%"), and dropped the 111% LCR from the summary instead of re-citing it | **70K** (prompt caching + line-only revision) |

v2 JPM for comparison: 37K, no verifier. Fixes after try 3: the revision prompt marks scenario lines and never deletes them for describing the future; re-citing is preferred over deleting a correct number.

| # | Type | What happened | Fix |
|---|---|---|---|
| 24 | Bad citation id | DIS v2 memo cited `[same source]` instead of a real id for 2 claims ("Debt to equity is 0.33", "current ratio of 0.74"). The judge can't resolve them, so they were excluded from the supported % | Counted as a separate row in `evals/compare_versions.py`; v3's verifier treats an unknown id as unsupported and re-cites it |
| 25 | Bad citation ids (v3) | PFE v3 draft cited `[PFE XBRL FY2025]` instead of the real id in 19 places. The verifier flagged them, but the model's revision kept the bad ids, so 10 claims stayed unresolvable | Deterministic `normalize_citations` step before verification maps short XBRL ids to the exact retrieved id (replayed on the PFE draft: 19/19 fixed). Lesson: fix fixed-format problems in code, not with the model |
| 26 | Likely judge false positives (j2) | WMT v3 scenario bullets "Sustained improvement in liquidity. The current ratio was 0.79 versus 0.82" and "Capex outpacing operating cash flow..." were judged as factual claims that contradict the data. Read as scenarios (what would lower / raise risk), they are fine; the verifier also called them supported | Recorded as judge errors in my reading; consistent with the human finding that the judge over-flags scenarios. Not counted as v3 errors in the write-up |
| 27 | Evaluation bug (mine) | One judge reply (JPM v2) was cut off mid-JSON and recorded as `judge_error`, and the failure was cached, so it would never be retried | Parser recovers the verdict from a cut-off reply; failures are no longer cached, and earlier cached failures are retried |
| 28 | Credit ran out mid-run | The first `judge --latest v2` stopped with "credit balance is too low". Nothing was lost: completed verdicts were cached and the re-run continued | (Operational) Check API credit before large runs; caching made the restart free |
| 29 | Data gap (found by the app) | CAT net income is null for all 3 years: Caterpillar doesn't use the `NetIncomeLoss` tag the lookup table expects. Memos for CAT therefore lack net income and net margin | Not fixed yet (candidate: add CAT's tag to `xbrl.METRICS`, then re-run CAT). The app now says the value isn't in the XBRL data instead of showing an empty chart |
