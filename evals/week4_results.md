# Week 4 results: v3 (verifier) vs v2 vs v1

Judge: `claude-sonnet-5-5` with instructions j2 (validated against human grades in Week 3). Latest memo per company and version. Full table: `evals/results/version_comparison.md` (`python -m evals.compare_versions`).

## What v3 adds

v3 = v2 instructions + a verifier pass (`agent/verify.py`):
1. **Normalize citations** in code: short ids like `[PFE XBRL FY2025]` are mapped to the exact retrieved id.
2. **Verify**: every cited claim is checked against the sources the agent retrieved in that run, 12 claims per call.
3. **Revise**: only flagged lines are fixed (re-cite > rewrite > remove; scenario bullets are never deleted for describing the future). The model gets just those lines and ~6 candidate sources.

Plus **prompt caching** in the research loop, and an 8,000-token output limit (4,000 cut off the v2 JPM memo).

## Results

### v1 vs v2 vs v3 on 5 companies (AAPL, GE, JPM, PFE, WMT)

| Measure | v1 | v2 | v3 |
|---|---|---|---|
| Claims judged | 111 | 147 | 158 |
| Supported | 80.2% | 95.9% | 96.2% |
| Partially supported | 18.9% | 3.4% | 3.2% |
| Unsupported | 0.9% (1) | 0.7% (1) | 0.6% (1) |
| Numbers without a citation | 9 | 1 | 1 |
| Claims citing an id that doesn't exist | 0 | 0 | 0 |
| Avg input cost per memo (normal-token equivalents) | 9.4K | 39.0K | 46.1K |
| Avg time per memo | 20 s | 33 s | 50 s |
| Memos cut off (output limit) | 0 | 1 | 0 |

### v2 vs v3 on 10 companies (+ CAT, DIS, KO, MSFT, NVDA)

| Measure | v2 | v3 |
|---|---|---|
| Claims judged | 300 | 306 |
| Supported | 95.3% | **97.1%** |
| Partially supported | 3.7% | 2.6% |
| Unsupported | 1.0% (3) | **0.3% (1)** |
| Numbers without a citation | 3 | 3 |
| Claims citing an id that doesn't exist | 2 | **0** |
| Avg input cost per memo | 36.6K | 44.7K (**+22%**) |
| Avg output tokens per memo | 4.2K | 7.4K |
| Avg time per memo | 31 s | 50 s (**+61%**) |
| Memos cut off | 1 | **0** |

**Verifier activity (v3, 10 memos):** 304 claims checked, 24 flagged (8%), 23 lines changed. Most in KO (10 flags) and DIS (4).

## How to read this honestly

1. **The big improvement was v1 -> v2** (80% -> 96% supported): data fixes, search by section, and the revised prompt.
2. **v2 -> v3 is small and not statistically clear.** Supported +1.8 points, 95% CI about -1.2 to +4.8 points (two-proportion interval, treating claims as independent; claims in the same memo are correlated, so the real interval is wider). With ~300 claims per version, this test can't separate a ~2-point gain from chance.
3. **What v3 reliably adds is cleanup of rare, costly errors:** no made-up citation ids (2 -> 0), no cut-off memos (1 -> 0), and fixes that a reader would care about, e.g. JPM's draft swapped its CET1 figures ("Standardized 14.6% (14.1% in 2024). Advanced 15.7%") and the verifier corrected them to Standardized 14.6% (15.7%), Advanced 14.1% (15.8%).
4. **Cost:** with prompt caching and line-only revision, v3 costs 22% more input than v2. Without them, the first JPM v3 run cost 107K vs v2's 37K (2.9x).
5. **v3's one "unsupported" claim is probably a judge error:** WMT "Sustained improvement in liquidity. The current ratio was 0.79 versus 0.82" is a scenario bullet ("what would lower risk"), which the judge read as a factual claim. The verifier called it supported.

## Where it still fails

- **Scenario bullets confuse the checkers.** Both the judge and the verifier sometimes treat "what would change this view" bullets as facts. Human grading showed the judge is ~94% reliable on facts but weaker on scenarios.
- **Citation format drifts.** The agent sometimes invents short ids (`[same source]`, `[PFE XBRL FY2025]`). v3 fixes the XBRL ones in code; other invented ids rely on the model's revision.
- **The verifier is the same model family as the agent and the judge**, so they may share blind spots. Human grading checks the judge, but the verifier itself hasn't been graded by a human.
- **Retrieval is basic.** Passages are 1,200 characters; numbers in tables split across passages ("off by one" citations). No reranking.
- **Banks:** no firmwide net charge-off rate or CET1 from XBRL; they come from MD&A text when the search finds them.
- **Small samples:** 10 companies, ~300 claims per version, one human grader.
- **Cost and speed:** v3 memos take ~50 s and ~45K input-token equivalents.
