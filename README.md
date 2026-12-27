# Risk Memo Agent

An AI analyst that reads SEC filings and writes a one-page company risk memo where every claim cites its source, plus the tests that measure how often it is right, how often it makes things up, and what each memo costs.

**[Open the live app →](https://risk-memo-agent.streamlit.app)** (saved memos for 10 companies, no sign-in needed)

**[See the presentation →](docs/Risk_Memo_Agent.pptx)** (14 slides: problem, approach, results)

**Author:** Ruby Kang · University of Chicago

## Project Overview

**Problem:** AI models write confident financial analysis, but a wrong number reads exactly like a right one. Answering from memory, the model in this project got 24% of financial line items wrong, and about 30% of the numbers it actually gave were wrong. Typical AI answers also don't say where a number came from, so an analyst can't check them quickly.

**Solution:** An agent that writes a short risk memo only from SEC data it looks up with tools, cites a source for every claim, and logs every step. Around it sits a test suite: questions with known answers, trick questions with no correct answer, an independent judge model that checks every cited claim, and hand grades that check the judge. The data comes from:

- **XBRL financial data** (SEC Company Facts) for 25 companies in 6 industries, 3 fiscal years each
- **10-K text**: Item 1A Risk Factors and Item 7 MD&A, split into 4,461 searchable passages
- **8-K filings** from the last 180 days, with event codes in plain English and risk events flagged

Every number in a memo comes from a tool call, never from the model's memory.

## Key Findings

### With tools, every number was right
**94 of 94 number questions correct with tools, against 54.8% from memory.**

From memory, the model was wrong on 23.7% of questions and said "I don't know" on 21.5%. It knew headline revenue (100%) but not balance-sheet details (current liabilities: 14%). Neither mode made up an answer to the 212 trick questions (106 per mode).

### Better data beat more AI
**Claims supported by their sources: 80.2% (v1) → 95.9% (v2) → 96.2% (v3)** on the same 5 companies.

The big jump, v1 to v2, came from data fixes, search by 10-K section and a clearer prompt. The v3 verifier added +1.8 points on 10 companies (97.1% vs 95.3%), within noise (95% CI about -1 to +5 points), for 22% more cost. What it reliably adds is cleanup of rare, costly errors: it caught a draft that swapped JPMorgan's CET1 ratios.

### The judge can be trusted on facts, after checking
**94% agreement with my hand grades on factual claims (Cohen's κ 0.89); 10 of 10 on a held-out sample.**

The judge was too strict on forward-looking scenario bullets (38% agreement). A revised judge raised that to 90% on 20 new claims it had never seen. My first sample overstated the judge's errors because it included every claim the judge had flagged.

## Architecture

| Step | Job | Checks |
|---|---|---|
| Fetch | Download XBRL facts, 10-K and 8-K filings from SEC EDGAR, cached and rate-limited | 15 of 15 values checked by hand against the 10-Ks |
| Extract | Pull Item 1A and Item 7 out of each 10-K, including bank layouts and run-in headings | Every section above a minimum length, with regression tests per fix |
| Index | Split sections into 1,200-character passages at word boundaries; ChromaDB with all-MiniLM-L6-v2 | 4,461 passages, searchable by section |
| Agent | Claude with 3 tools writes the memo; every step goes to a JSONL trace | Memo cut-off warnings; token and time totals per run |
| Verify (v3) | Check every claim against its sources, rewrite only the flagged lines | Citation ids normalized to real source ids |
| Evaluate | Number and trick questions, claim judge, human grades, version comparison | Judge agreement measured on a held-out sample |

**Agent tools**

- `get_financials`: 3 years of XBRL line items and ratios (bank-aware: no current ratio or interest coverage for banks)
- `search_filing`: passages from Risk Factors, MD&A or both, each with a citable id
- `get_recent_events`: recent 8-K filings, with risk events (impairments, auditor changes, restructuring) flagged

### Design decisions

| Decision | Why |
|---|---|
| Numbers from XBRL tools, never from memory | From memory, 30% of the numbers the model gave were wrong |
| Search by 10-K section | Banks' MD&A is about 4 times longer than their Risk Factors, so unfiltered search never returned Item 1A |
| SEC 8-K filings instead of a news API | The news API kept hitting rate limits; 8-Ks are official, free and citable |
| Every claim carries a source id | A reviewer, or the judge, can check each line against its passage |
| Judge validated against my own hand grades | A judge model is only useful if it agrees with a person |
| Held-out sample for the revised judge | The revision was written after seeing my grades, so it had to be tested on new claims |
| Prompt caching in v3 | Re-reading cached context cut the verifier's extra cost from 2.9x to +22% |
| Traces and results committed to Git | They are the evidence behind every number in this README |

## Features

### Streamlit app

**[Open the live app →](https://risk-memo-agent.streamlit.app)**

Browse every saved memo (10 companies, agent v1, v2 and v3) with no sign-in. The app opens on JPMorgan v3, where the verifier caught a real error. **Write a new memo** in the sidebar runs the agent live and works only on a local copy with your own API key.

| Tab | What it shows |
|---|---|
| Memo | The memo with [n] source markers; claims the judge didn't fully support are highlighted, with the reason on hover; a Sources panel shows each cited passage or data row |
| Financials | 3-year revenue and net income, ratio changes year over year, and for banks CET1 and LCR against their regulatory minimums |
| Claim check | Each claim's verdict by memo section, with the judge's reason |
| Verifier changes | Draft and final memo side by side (v3) |
| Step-by-step trace | Timeline of every model and tool call, and input tokens saved by caching |
| Results page | Headline metrics, accuracy vs cost by version, tools vs memory, judge agreement |

### Agent versions

| Version | What changed |
|---|---|
| v1 baseline | First prompt and tools |
| v2 improved | Data fixes, search by section, revised prompt, bank-specific measures |
| v3 with verifier | v2 plus a check of every claim and a rewrite of flagged lines only |

## Results

### Number and trick questions (with tools vs memory only)

Same model, same questions. Details: [`evals/week3_results.md`](evals/week3_results.md).

| | With tools | Memory only |
|---|---|---|
| Number questions correct | **94 / 94 (100%)** | 51 / 93 (54.8%) |
| Wrong, when it gave a number | **0%** | 30% (22 of 73) |
| Trick questions answered with a made-up number | 0 / 106 | 0 / 106 |

Wrong numbers from memory sound plausible: Pfizer total assets "about $219.7 billion" (real: $213.4B).

### Agent versions compared (same judge)

Details: [`evals/week4_results.md`](evals/week4_results.md) and [`evals/results/version_comparison.md`](evals/results/version_comparison.md).

| 5 companies (AAPL, GE, JPM, PFE, WMT) | v1 | v2 | v3 |
|---|---|---|---|
| Claims supported | 80.2% | 95.9% | **96.2%** |
| Numbers without a citation | 9 | 1 | 1 |
| Input cost per memo (normal-token equivalents) | 9.4K | 39.0K | 46.1K |
| Time per memo | 20 s | 33 s | 50 s |

| 10 companies | v2 | v3 |
|---|---|---|
| Claims supported | 95.3% | **97.1%** |
| Unsupported claims | 3 | **1** |
| Made-up citation ids | 2 | **0** |
| Memos cut off | 1 | **0** |
| Input cost per memo | 36.6K | 44.7K (+22%) |

### Can the judge be trusted? (validation)

I graded claims by hand without seeing the judge's verdicts. Details: [`evals/week3_results.md`](evals/week3_results.md).

| Sample | Claims | Agreement with me | Cohen's κ |
|---|---|---|---|
| First 50, factual | 34 | **94% (32/34)** | **0.89** |
| First 50, scenario bullets | 16 | 38% (6/16) | – |
| Held-out 20, factual (judge v1 and v2) | 10 | **100%** | 1.0 |
| Held-out 20, scenario bullets, judge v1 → v2 | 10 | 80% → **90%** | – |

The first sample included every claim the judge had flagged, so it overstated the judge's error rate. On a random held-out sample the judge was never more lenient than me.

## Data Quality

Real filings broke the first version in ways fake test data did not. Each fix has a regression check in `tests/test_offline.py` (44 checks, no internet needed).

| Problem | Fix |
|---|---|
| SEC returned 403 "Undeclared Automated Tool" | `tests/check_sec.py` compared 4 request styles; the client now sends the accepted `ProjectName Name email` format |
| Microsoft's "RISK FACTORS" heading was split into `RIS` + `K FACTORS` by inline HTML tags | Strip inline tags before extracting text |
| JPMorgan puts only a page pointer under Item 7 | Fallback finds the standalone MD&A heading and stops at the auditor's report |
| GE uses run-in capital headings instead of Item headings | Fallback headings, used only when the Item heading gives a short result |
| Exxon's ticker maps to a new registration with no 10-K | `CIK_OVERRIDES` in `config.py` |
| Missing XBRL lines (Walmart total liabilities, Pfizer and GE operating income) | Derived values, flagged and left out of test questions; coverage from pre-tax income + interest |
| A memo was cut off at the output-token limit | Higher limit and a warning in the trace |
| The judge couldn't read citations like `#187, #186` | Citation parser fixed, then the judge re-run |

All 28 issues found while reading traces are in [`evals/week2_failures.md`](evals/week2_failures.md). Ground truth hand check: [`evals/manual_checks.md`](evals/manual_checks.md) (15 of 15 values match the 10-Ks).

## Getting Started

### Run the app on your computer (Windows PowerShell)

```powershell
git clone https://github.com/RubyKang55/risk-memo-agent.git
cd risk-memo-agent

py -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

streamlit run app.py
```

Saved memos, traces and results are in the repo, so browsing needs no API key. On macOS or Linux, use `python3 -m venv .venv` and `source .venv/bin/activate`.

### Run the pipeline

Copy `.env.example` to `.env` and fill in `SEC_USER_AGENT` (your name and email; the SEC requires it) and `ANTHROPIC_API_KEY`. `.env` is git-ignored.

| Step | Command |
|---|---|
| Offline checks | `python -m tests.test_offline` |
| Download SEC data for 25 companies | `python -m data.fetch_filings` |
| Index 10-K text for search | `python -m agent.index_filings` |
| Try the tools on one company | `python -m agent.tools JPM` |
| Generate questions with known answers | `python -m evals.make_questions` |
| Write a memo (v1, v2 or v3) | `python -m agent.agent JPM --prompt v3` |
| Number questions, with tools vs memory only | `python -m evals.run_evals --n 100 --mode tools` (or `--mode closed`) |
| Trick questions | `python -m evals.run_evals --set traps --mode tools` |
| Judge every claim in the latest memos | `python -m evals.judge --latest v3` |
| Hand-grade claims and compute agreement | `python -m evals.human_grade --grade`, then `--score` |
| Compare versions | `python -m evals.compare_versions` |

If the SEC refuses requests, `python -m tests.check_sec` shows exactly what it returns.

## Security

- **No secrets in Git:** the Claude API key and the SEC contact email live only in `.env`, which is git-ignored. `.env.example` holds placeholders.
- **Read-only hosted app:** the live app shows saved memos, traces and results. It has no API key, so nobody can spend credit through it.
- **Traces checked before publishing:** the committed traces and results were scanned for API keys and email addresses; none are present.
- **Polite SEC access:** requests are cached, rate-limited and identified with a contact, following SEC fair-access rules.

## Project Structure

```
risk-memo-agent/
├── README.md                 # this page
├── docs/Risk_Memo_Agent.pptx # presentation slides
├── config.py                 # settings, company list, model
├── sec_client.py             # cached, rate-limited SEC downloader
├── xbrl.py                   # XBRL -> clean annual numbers + ratios (ground truth)
├── data/fetch_filings.py     # download facts + 10-K Item 1A / Item 7
├── agent/
│   ├── tools.py              # get_financials, search_filing, get_recent_events
│   ├── index_filings.py      # chunk + index filing text (ChromaDB)
│   ├── agent.py              # agent loop with step-by-step traces
│   ├── verify.py             # v3 verifier: check claims, fix flagged lines
│   ├── show_changes.py       # what the verifier changed in a memo
│   └── prompts/              # memo instructions (v1, v2)
├── evals/
│   ├── make_questions.py     # questions with known answers + trick questions
│   ├── score.py              # answer scoring (numbers, refusals, made-up answers)
│   ├── run_evals.py          # with tools vs memory only
│   ├── judge.py              # claim checker
│   ├── human_grade.py        # hand grading + Cohen's kappa
│   ├── compare_versions.py   # v1/v2/v3 accuracy + cost table
│   ├── results/              # raw and summary results
│   └── *.md                  # weekly write-ups, failures, manual checks
├── traces/                   # one .jsonl per agent run (evidence for the results)
├── app.py, app_data.py       # Streamlit app
├── charts.py                 # Vega-Lite chart specs for the app
└── tests/                    # offline checks + SEC connection diagnostic
```

## Skills Demonstrated

**AI engineering:** tool-using agent with Claude · retrieval with section filters (ChromaDB) · source citations for every claim · self-check verifier · prompt caching and cost tracking · step-by-step JSONL traces

**Evaluation:** test set with known answers · trick questions for made-up answers · LLM-as-judge · human grading with Cohen's kappa · held-out validation · confidence intervals · selection-bias check

**Data engineering:** SEC EDGAR (XBRL, 10-K, 8-K) · HTML section extraction across company layouts · bank-specific ratios · regression tests for every data fix

**Product:** Streamlit app with Vega-Lite charts · claim highlighting and source panel · presentation of results

## Use Cases

- **Credit and lending:** a first-pass risk review of a borrower, with every line traceable to a filing.
- **Equity research:** fast, cited summaries of risk factors and key ratios across a coverage list.
- **Compliance and audit:** AI-written reports a reviewer can sign off on, line by line.
- **Any AI report written from documents:** the same test method (known answers, a judge, hand grades) fits legal, insurance or policy write-ups.

## Limitations and Next Steps

- **Small samples:** memos for 10 of 25 companies, about 300 claims per version and one human grader, so confidence intervals are wide.
- **Scenario bullets** ("what would change this view") are harder for both the judge and the verifier than factual claims.
- **Same model family** for agent, verifier and judge, so they may share blind spots; only the judge is validated against human grades.
- **XBRL tag gaps:** some companies report under tags the tool doesn't read yet (e.g. Caterpillar net income).
- **Basic retrieval:** 1,200-character passages and no reranking; table numbers split across passages cause off-by-one citations.
- **Next:** run all 25 companies and grade a larger random sample, add missing tags, add earnings-call transcripts with the same citation rules, and compare models on cost vs accuracy with the same test set.

## Data Sources

All data is free and public from the SEC:

- SEC EDGAR Company Facts (XBRL financial data)
- SEC EDGAR Submissions (filing history, 10-K and 8-K documents)

The downloaded filings are not stored in this repo; `python -m data.fetch_filings` re-downloads them, following SEC fair-access rules.

## Acknowledgments

The U.S. Securities and Exchange Commission for free public access to EDGAR data.

Student project, not affiliated with the U.S. Securities and Exchange Commission. Memos are AI-generated and are not investment advice; always check the cited SEC filing.
