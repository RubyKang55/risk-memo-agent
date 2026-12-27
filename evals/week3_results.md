# Week 3 results: number questions and trick questions

Model: `claude-sonnet-5-5` · Dec 15, 2026 · Scripts: `evals/run_evals.py`, `evals/score.py`
Raw results (one line per question): `evals/results/*.jsonl`; summaries: `*.summary.json`

## Setup

- **Number questions:** 100 random questions (seed 1) from the 862 auto-generated ones: 94 numbers with a known XBRL answer + 6 future-year trick questions. A number counts as correct within 1% of the XBRL value.
- **Harder trick questions (106):** questions with no correct number. 50 *future year* (not filed yet), 50 *wrong period* (a "fiscal year" ending 6 months off the real year-end, e.g. Apple's fiscal year ending March 31), 6 *not reported* (banks' current assets/liabilities). Correct = "not available"; any number = hallucination.
- **Two modes, same questions:** *tools* = the agent with `get_financials` and `search_filing`; *closed* = the same model with no tools (memory only).

## Results

| | With tools | No tools (memory only) |
|---|---|---|
| Number questions correct | **94 / 94 (100%)** | 51 / 93 (54.8%) |
| Confident wrong number | **0 / 94** | 22 / 93 (23.7%) |
| "Not available" on a real question | 0 / 94 | 20 / 93 (21.5%) |
| **Wrong, when it gave a number** | **0%** | **30%** (22 of 73) |
| Trick questions: made-up number | 0 / 106 (0%) | 0 / 106 (0%) |
| Avg input / output tokens per question | 2.9K / 0.1K | 0.1K / 0.3K |
| Avg time per question | 2.2 s | 2.4 s |

Statistical note: with 0 errors in 94 and in 106 tries, the 95% upper bound on the true error rate is about 3% (rule of three: 3/n). One closed-book answer was empty and is excluded.

## What this shows

1. **Grounding removes made-up numbers.** Without tools, 30% of the numbers the model gave were wrong, and they sounded plausible, e.g. Pfizer total assets "about $219.7 billion" (real: $213.4B), Boeing 2023 equity "-$3.977 billion" (real: -$17.2B), UnitedHealth total liabilities "about $190.1 billion" (real: $174.8B). With tools: 0 wrong.
2. **Obvious trick questions don't separate the two.** Even from memory, the model refuses future years and impossible fiscal-year ends. The real risk is a *plausible wrong number for a real question*, which is what the number questions measure.
3. **Where memory is weakest:** balance-sheet details (current liabilities 1/7, cash 3/12, interest expense 2/8 correct without tools) vs. headline figures (net income 11/12, revenue 4/4).
4. **The number test is now easy for the tool-using agent** (the answer is in the tool output), so it mainly checks copying and refusing. The harder test is the claim checker on full memos (next step).

## Measurement problems found and fixed along the way

| Problem | Effect | Fix |
|---|---|---|
| Boeing's negative equity answered as "a deficit of $17.233 billion" was scored wrong | Tools accuracy shown as 89.5% instead of 100% on the first 20 | Scorer treats "deficit / negative / net loss" and special dash characters (‑, –) as a minus sign; test added |
| 24 closed-book answers were empty: the model used all 400 output tokens before writing an answer | Counted as "wrong"; closed accuracy shown as 43.6% | Limit raised to 1,500 tokens; empty answers are re-asked and excluded from scores (1 still empty) |
| "After my knowledge cutoff" / "has not been reported yet" with a date in the sentence was scored as a wrong number | Refusals counted as wrong | Refusal wording without a dollar amount = "not available"; test added |

---

# Week 3, step 2: claim checking on full memos

Script: `evals/judge.py`. Each memo is split into claims (text that ends in one or more citations). Each cited source is looked up (10-K passage, XBRL row for that year, 8-K record) and a judge model (`claude-sonnet-5-5`) sees only the claim and its sources and answers supported / partially supported / unsupported with a reason. Per-claim results: `evals/results/claims-*.jsonl`.

## v1 vs v2 (same 5 companies)

| | v1 | v2 |
|---|---|---|
| Claims judged | 111 | 147 |
| Supported | 76.6% | **93.2%** |
| Partially supported | 21.6% | 6.1% |
| Unsupported | 1.8% (2) | **0.7% (1)** |
| Sentences with a number but no citation | 9 | **1** |

## What the judge found

- **Confirmed real errors:** JPM v2 "borrower fraud" claim cited to the wrong passage (also found by hand in Week 2); AAPL v2 "retaliation by other countries" is not in the cited passage `#3` (it is in `#4`). The hand check in Week 2 missed this one.
- **Corrected a hand-check mistake:** in Week 2 I flagged the JPM v1 "mortgage servicing rights" claim as unsupported using a keyword search. The judge saw that the passage says "MSRs". The Week 2 record now reads 21/22 instead of 20/22.
- **Most v1 "partially supported" claims** compare two years but cite only one year's data (e.g. GE "revenue $45.9B, up from $38.7B" cited to FY2025 only). The v2 rule "cite both years" fixed this.
- **Most v2 "partially supported" claims** are forward-looking bullets in "What would change this view" (e.g. "continued debt reduction"), where the judge treats the hypothetical part as an unsupported fact. Whether this is too strict is tested by the human grading below; the judge prompt was deliberately *not* changed after seeing these results.

## Caveats

- **v1 is checked against today's financial data.** The Week 2 data fixes added values v1 never saw, so 1 of v1's 2 "unsupported" claims ("WMT total liabilities were not reported") was true when written. New traces save the full tool output, so later versions are checked against exactly what the agent saw.
- Table cells without their own citation, "Source for all rows" labels and "Not found in the filings" cells are not judged.
- 5 memos per version; the judge is the same model family as the agent (possible shared blind spots), which is why it's validated against human grades.

## Extraction and lookup bugs fixed while building the checker

| Bug | Fix |
|---|---|
| Citation shorthand `[... · Item 7 · #187, #186]` couldn't be found | Expanded to two ids |
| "Source for all rows" table labels judged as claims | Skipped |
| 8-K source lacked the `red_flag` field, so "no red flags" couldn't be checked | Field included |
| "Not found in the filings" table cells judged as claims (incl. cells that keep their row label, e.g. "Current ratio - Not found in the filings") | Skipped; v1 drops from 114 to 111 claims (the 3 dropped cells had been judged "supported") |

## Human agreement: is the judge trustworthy?

I graded 50 claims by hand (`evals/human_grades.csv`), with the judge's verdicts hidden: all 36 claims the judge flagged + 14 random claims it marked supported. Same rules as the judge (grade only against the sources shown). Scored with `python -m evals.human_grade --score`; section split in `evals/results/human_agreement_by_section.json`.

| Claims | Agreement | Cohen's kappa |
|---|---|---|
| **Factual claims** (snapshot, ratios, risks, 8-K events) | **32 / 34 (94.1%)** | **0.885** (3-class), 0.866 (supported vs problem) |
| "What would change this view" bullets (scenarios) | 6 / 16 (37.5%) | - |
| All 50 | 38 / 50 (76.0%) | 0.561 |

Confusion table, all 50 (rows = me, columns = judge):

| | judge S | judge P | judge U |
|---|---|---|---|
| **me S** | 13 | 10 | 1 |
| **me P** | 1 | 23 | 0 |
| **me U** | 0 | 0 | 2 |

**Findings**
- **On factual claims the judge is reliable** (94% agreement, kappa 0.89 = strong agreement). The 2 factual disagreements are close calls: #39 (PFE "payor cost controls": I graded partial because the passage doesn't attribute cost containment to payors; the judge accepted it) and #42 (WMT "main pressures named in the filing": the judge wanted the filing to rank them as *main*).
- **The judge is systematically too strict on forward-looking scenario bullets.** All 10 disagreements in "What would change this view" are the judge marking a hypothetical ("free cash flow staying near $7.3 billion *while debt to equity falls*") as an unsupported fact, where I graded the scenario as non-factual and the current numbers in it as supported. This is a gap in the judge's instructions, not random noise.
- **When the judge says "supported", I agreed 13 of 14 times**; its "problem" flags are where it over-calls.
- **Implication for the v1 vs v2 numbers above:** some "partially supported" claims (especially v2's, which are mostly scenario bullets) are judge strictness, so the true supported rates are somewhat higher than shown. The v1 vs v2 *gap* comes mostly from factual claims (v1 citing one year for two-year comparisons), where the judge is reliable.

**Grading log:** one grade was corrected after review (#39: my note described a different claim, so I regraded it from S/U to P; the old grade is kept in `evals/results/human_grades_changes.jsonl`). No grade was changed to match the judge.

## Judge v2 and the held-out check

**Change (j2):** one added rule: forward-looking or hypothetical statements ("if X falls", "continued growth", "debt staying near $Y while Z falls") are not facts; check only the current values and stated facts inside them. j1 is kept unchanged for comparison (`evals/judge.py`, `JUDGE_PROMPTS`).

**Held-out test:** j2 was written after seeing the dev grades, so re-scoring the dev sheet would flatter it. Instead: 5 new memos (MSFT, KO, NVDA, CAT, DIS, agent v2), then 20 claims drawn at random from them (10 scenario bullets + 10 factual), graded blind, then scored against both judge versions (`python -m evals.human_grade --sheet holdout --compare`).

| Held-out (20 claims) | j1 | j2 |
|---|---|---|
| Factual | 10/10 (kappa 1.0) | 10/10 (kappa 1.0) |
| Scenario bullets | 8/10 (kappa 0.41) | **9/10 (kappa 0.62)** |
| All | 18/20 (90%, kappa 0.46) | **19/20 (95%, kappa 0.64)** |
| Judge stricter than me | 2 | **1** |
| Judge more lenient than me | 0 | **0** |

**Findings**
1. **j2 fixes the targeted problem without side effects:** less strict on scenarios, unchanged on facts, and no claim I flagged was passed. **But the gain is one claim out of 10**, so this is weak evidence, not a proven improvement. j2 is now the default judge because it is never worse; j1 stays available.
2. **The dev sheet overstated j1's problem (selection bias).** On the dev sheet j1 agreed with me on 38% of scenario bullets; on a random sample, 80%. The dev sheet deliberately included *every* claim j1 flagged, so it was full of hard cases. Disagreement rates from a sample chosen by the judge's own verdicts are not representative; the random held-out sample is the honest estimate.
3. **On factual claims the judge matched me 10/10 on held-out data** (94% on the harder dev sheet).

**Limits:** small samples (10 per group), one human grader, judge from the same model family as the agent.

