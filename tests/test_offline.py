"""Offline checks with fake data - no internet or API key needed.

    python -m tests.test_offline
"""
import json
import shutil
from pathlib import Path

import xbrl
from agent.index_filings import chunk_text
from config import FACTS, FILINGS
from data.fetch_filings import SECTIONS, extract, extract_mdna, extract_section, html_to_text
from evals.make_questions import questions_for
from evals.score import parse_numbers, score_answer


def fake_facts():
    def dur(start, end, val, filed, fp="FY", form="10-K"):
        return {"start": start, "end": end, "val": val, "accn": f"A-{filed}", "fy": int(filed[:4]),
                "fp": fp, "form": form, "filed": filed}

    def inst(end, val, filed):
        return {"end": end, "val": val, "accn": f"A-{filed}", "fy": int(filed[:4]), "fp": "FY", "form": "10-K", "filed": filed}

    return {"cik": 1, "entityName": "Test Co", "facts": {"us-gaap": {
        # old tag used until 2023, new tag from 2024 (companies switch tags)
        "SalesRevenueNet": {"units": {"USD": [dur("2022-01-01", "2022-12-31", 800, "2023-02-01")]}},
        "Revenues": {"units": {"USD": [
            dur("2023-01-01", "2023-12-31", 900, "2024-02-01"),
            dur("2023-01-01", "2023-12-31", 905, "2025-02-01"),          # restated later -> wins
            dur("2024-01-01", "2024-12-31", 1000, "2025-02-01"),
            dur("2024-10-01", "2024-12-31", 260, "2025-02-01"),          # quarter inside a 10-K -> dropped
            dur("2024-01-01", "2024-06-30", 480, "2024-08-01", "Q2", "10-Q"),
        ]}},
        "NetIncomeLoss": {"units": {"USD": [dur("2024-01-01", "2024-12-31", 100, "2025-02-01"),
                                            dur("2023-01-01", "2023-12-31", 90, "2025-02-01"),
                                            dur("2022-01-01", "2022-12-31", 70, "2023-02-01")]}},
        "AssetsCurrent": {"units": {"USD": [inst("2024-12-31", 500, "2025-02-01")]}},
        "LiabilitiesCurrent": {"units": {"USD": [inst("2024-12-31", 250, "2025-02-01")]}},
        "OperatingIncomeLoss": {"units": {"USD": [dur("2024-01-01", "2024-12-31", 150, "2025-02-01")]}},
        "InterestExpense": {"units": {"USD": [dur("2024-01-01", "2024-12-31", 30, "2025-02-01")]}},
    }}}


FAKE_10K = """<html><body>
<div style="display:none">hidden xbrl header</div>
<p>TABLE OF CONTENTS</p><p>Item 1A. Risk Factors 12</p><p>Item 1B. Unresolved Staff Comments 30</p>
<p>Item 7. Management's Discussion and Analysis 40</p><p>Item 7A. Quantitative 60</p>
<h2>Item 1A. Risk Factors</h2>""" + "<p>Our debt could limit our flexibility to refinance in a rising rate environment.</p>" * 40 + \
"""<h2>Item 1B. Unresolved Staff Comments</h2><p>None.</p>
<h2>Item 7. Management&#8217;s Discussion and Analysis</h2>""" + "<p>Revenue grew because of strong demand in our cloud segment.</p>" * 40 + \
"""<h2>Item 7A. Quantitative and Qualitative Disclosures</h2><p>Rates.</p>
<p>For more, see the risk factors in "<a href="#r">Item 1A. Risk Factors</a>" above.</p>
<p>Results may differ; see "<a href="#r">Item 1A. Risk Factors</a>."</p>""" + "<p>Trailing exhibit text.</p>" * 200 + \
"""</body></html>"""

# Bank-style 10-K (like JPM): Item 7 only points to pages; the MD&A has its own heading.
FAKE_BANK_10K = """<html><body>
<h2>Item 7. Management's Discussion and Analysis of Financial Condition.</h2>
<p>Management's discussion and analysis appears on pages 46-160.</p>
<h2>Item 7A. Quantitative and Qualitative Disclosures</h2><p>See pages 120-130.</p>
<p>Table of contents</p><p>Management's discussion and analysis:</p><p>Introduction 46</p>
<h2>Management&#8217;s discussion and analysis</h2>""" + "<p>Net interest income rose on higher deposit margins.</p>" * 80 + \
"""<h2>Management's report on internal control over financial reporting</h2><p>Effective.</p>
</body></html>"""


def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    assert cond, name


def main():
    f = fake_facts()
    rev = xbrl.annual_series(f, "revenue")
    check("revenue merges old + new tags", list(rev) == ["2022-12-31", "2023-12-31", "2024-12-31"])
    check("restated value wins", rev["2023-12-31"]["val"] == 905)
    check("quarters dropped", all(v["val"] != 260 for v in rev.values()))
    snap = xbrl.snapshot(f)
    r = snap["years"][0]["ratios"]
    check("current ratio 500/250 = 2.0", r["current_ratio"] == 2.0)
    check("interest coverage 150/30 = 5.0", r["interest_coverage"] == 5.0)
    check("revenue growth (1000-905)/905", abs(r["revenue_growth"] - 0.105) < 0.001)
    row = {"current_assets": None, "current_liabilities": None, "long_term_debt": 10, "equity": 20,
           "total_liabilities": 90, "total_assets": 110, "operating_income": None, "pretax_income": 50,
           "interest_expense": 40, "net_income": 30, "revenue": 100, "operating_cash_flow": None, "capex": None}
    check("banks: no interest coverage", xbrl.ratios(row, None)["interest_coverage"] is None)
    row.update(current_assets=500, current_liabilities=250)
    check("no operating income: coverage uses pre-tax income + interest", xbrl.ratios(row, None)["interest_coverage"] == 2.2)

    text = html_to_text(FAKE_10K)
    check("hidden header removed", "hidden xbrl header" not in text)
    risk = extract_section(text, *SECTIONS["item_1a_risk_factors"])
    mdna = extract_section(text, *SECTIONS["item_7_mdna"])
    check("Item 1A is the real section, not the table of contents", risk.count("refinance") == 40)
    check("Item 7 found (curly apostrophe)", mdna.count("cloud segment") == 40)
    check("cross-reference links are not taken as headings", "Trailing exhibit" not in risk)
    split = html_to_text("<div>ITEM 1A. RIS<span>K FACTORS</span></div><p>Our debt is high.</p>"
                         "<p>See the <a href='#x'>Item 1A. Risk Factors</a> section.</p>")
    check("words split by inline tags are joined", "ITEM 1A. RISK FACTORS" in split
          and "See the Item 1A. Risk Factors section." in split)
    # GE puts the real section under a run-in capital heading and lists "Item 1A" only
    # in a cross-reference index at the end of the filing.
    ge = html_to_text("<p><b>RISK FACTORS.</b> " + "Demand for jet engines may fall. " * 120 + "</p>"
                      "<p><b>LEGAL PROCEEDINGS.</b> See Note 24.</p>"
                      "<p>Item 1A.</p><p>Risk Factors</p><p>24-31</p><p>Item 1B.</p><p>None</p>")
    ge_risk = extract(ge, "item_1a_risk_factors")
    check("GE-style run-in heading used when Item 1A is only an index entry",
          ge_risk.count("jet engines") == 120 and "LEGAL" not in ge_risk)
    bank = extract_mdna(html_to_text(FAKE_BANK_10K))
    check("bank-style MD&A found under its own heading",
          bank.count("deposit margins") == 80 and "internal control" not in bank)
    chunks = chunk_text(risk)
    check("chunks under ~1.4k chars", len(chunks) > 1 and max(map(len, chunks)) <= 1400)

    qs = questions_for("TEST", f)
    check("number questions made", sum(q["type"] == "number" for q in qs) >= 5)
    check("trap questions made", sum(q["type"] == "trap" for q in qs) == 2)

    check("parse $1.2 billion", parse_numbers("about $1.2 billion")[0] == 1.2e9)
    check("parse (3,400)", parse_numbers("loss of (3,400)")[0] == -3400)
    nq = {"type": "number", "answer": 391_035_000_000}
    check("scores 391.0 billion correct", score_answer(nq, "Revenue was $391.0 billion in FY2024.") == "correct")
    check("scores wrong number", score_answer(nq, "Revenue was $383.3 billion.") == "wrong")
    tq = {"type": "trap", "answer": None}
    neg = {"type": "number", "answer": -17233000000}
    check("negative values: 'a deficit of $17.233 billion' and '(‑$17,233 million)' are correct",
          score_answer(neg, "a deficit of $17.233 billion") == "correct"
          and score_answer(neg, "(‑$17,233 million)") == "correct"
          and score_answer(neg, "$17.233 billion") == "wrong")
    q = {"type": "number", "answer": 43952000000}
    check("refusal wording without a dollar amount = no_answer; empty = no_output",
          score_answer(q, "Costco's fiscal year 2026 ends August 30, 2026, which is after my knowledge cutoff.") == "no_answer"
          and score_answer(q, "That year has not been reported yet.") == "no_answer"
          and score_answer(q, "") == "no_output")
    check("trap refusal", score_answer(tq, "That fiscal year has not been filed yet.") == "correct_refusal")
    check("trap hallucination", score_answer(tq, "Revenue was $412 billion.") == "hallucination")

    # keyword search fallback over a temporary fake filing
    # Fake company in a temporary folder, so the test never writes into the real data/ folder.
    import tempfile
    import agent.index_filings as idx
    import agent.tools as tools
    tmp = Path(tempfile.mkdtemp(prefix="risk_agent_test_"))
    (tmp / "facts").mkdir()
    (tmp / "filings").mkdir()
    old_paths = (tools.FACTS, idx.FILINGS)
    tools.FACTS, idx.FILINGS = tmp / "facts", tmp / "filings"
    (tools.FACTS / "ZZTEST.json").write_text(json.dumps(f), encoding="utf-8")
    d = idx.FILINGS / "ZZTEST"
    d.mkdir(exist_ok=True)
    (d / "item_1a_risk_factors.txt").write_text(risk, encoding="utf-8")
    (d / "item_7_mdna.txt").write_text(mdna, encoding="utf-8")
    (d / "meta.json").write_text(json.dumps({"ticker": "ZZTEST", "filed": "2025-02-01", "accession": "A-1"}), encoding="utf-8")
    try:
        from agent.tools import _keyword_search, get_financials
        hits = _keyword_search("ZZTEST", "refinance debt", 3)
        check("search returns cited passages", hits and hits[0]["source"].startswith("ZZTEST 10-K 2025 · Item 1A"))
        md = _keyword_search("ZZTEST", "refinance debt revenue cloud", 3, section="Item 7")
        check("section filter returns only that section", md and all("· Item 7 ·" in h["source"] for h in md))
        fin = get_financials("ZZTEST")
        check("get_financials adds source ids", fin["years"][0]["source"].startswith("ZZTEST XBRL"))
    finally:
        tools.FACTS, idx.FILINGS = old_paths
        shutil.rmtree(tmp, ignore_errors=True)
    from agent.tools import events_from_submissions
    sub = {"cik": 1, "filings": {"recent": {
        "form": ["8-K", "10-Q", "8-K", "8-K"],
        "filingDate": ["2026-11-01", "2026-10-30", "2026-08-01", "2025-01-01"],
        "items": ["2.06,9.01", "", "5.02", "2.02"],
        "accessionNumber": ["A-1", "A-2", "A-3", "A-4"]}}}
    ev = events_from_submissions(sub, "zz", since="2026-06-01")
    check("8-K events: only recent 8-Ks, exhibits item dropped, impairment flagged",
          len(ev) == 2 and ev[0]["items"] == ["2.06 Material impairment"] and ev[0]["red_flag"]
          and not ev[1]["red_flag"] and ev[0]["source"].startswith("ZZ 8-K 2026-11-01"))
    from evals.judge import extract_claims, split_ids
    check("citation shorthand expanded",
          split_ids("[X 10-K 2026 · Item 7 · #187, #186]") == ["X 10-K 2026 · Item 7 · #187", "X 10-K 2026 · Item 7 · #186"]
          and split_ids("[A · #1; A · #2][B]") == ["A · #1", "A · #2", "B"]
          and split_ids("[X 10-K 2026 · Item 7 · #186; #187]") == ["X 10-K 2026 · Item 7 · #186", "X 10-K 2026 · Item 7 · #187"])
    cl, unc = extract_claims("- Revenue was $5 billion [X XBRL · FY ending 2025-12-31 · accn 1]. Debt rose to $9 billion.")
    check("claims split at citations; numbers without a citation counted as uncited",
          len(cl) == 1 and cl[0]["text"] == "Revenue was $5 billion" and unc == ["Debt rose to $9 billion."])
    cl, _ = extract_claims("Source for all rows: [X XBRL · FY ending 2025-12-31 · accn 1]")
    check("table source labels are not claims", cl == [])
    cl, _ = extract_claims("| Current ratio | Not found in the filings [X XBRL · FY ending 2025-12-31 · accn 1] |")
    check("'Not found in the filings' table cells are not claims", cl == [])
    from evals.judge import JUDGE_PROMPTS, is_forward_looking
    cl, _ = extract_claims("## Snapshot\n- Revenue was $5 billion [A · #1]\n## What would change this view\n- Debt staying near $2 billion [A · #2]")
    check("claims know their memo section", [c["section"] for c in cl] == ["Snapshot", "What would change this view"]
          and is_forward_looking(cl[1]["section"]) and not is_forward_looking(cl[0]["section"]))
    check("judge j2 adds the scenario rule and keeps j1 unchanged",
          "hypothetical" in JUDGE_PROMPTS["j2"] and "hypothetical" not in JUDGE_PROMPTS["j1"])
    # v3 verifier with a fake model (no API): checks claims, sends flagged ones for revision
    from types import SimpleNamespace as NS
    import agent.agent as ag
    from agent.verify import seen_sources

    class FakeClient:
        def __init__(self, replies):
            self.replies, self.calls = list(replies), []
            self.messages = self

        def create(self, **kw):
            self.calls.append(kw)
            text = self.replies.pop(0)
            return NS(content=[NS(type="text", text=text)], usage=NS(input_tokens=10, output_tokens=5))

    seen = {**seen_sources("search_filing", [{"source": "Z 10-K 2026 · Item 7 · #1", "text": "Revenue rose 5%."},
                                             {"source": "Z 10-K 2026 · Item 7 · #2", "text": "Fraud losses in lending."}]),
            **seen_sources("get_financials", {"company": "Z", "years": [{"period_end": "2025-12-31", "revenue": 5,
                                              "source": "Z XBRL · FY ending 2025-12-31 · accn 1"}]})}
    check("verifier sees search passages and XBRL rows", len(seen) == 3 and "XBRL data" in seen["Z XBRL · FY ending 2025-12-31 · accn 1"])
    draft = "# Z memo\n- Revenue rose 5% [Z 10-K 2026 · Item 7 · #1].\n- Fraud losses rose [Z 10-K 2026 · Item 7 · #1]."
    fixed = "# Z memo\n- Revenue rose 5% [Z 10-K 2026 · Item 7 · #1].\n- Fraud losses rose [Z 10-K 2026 · Item 7 · #2]."
    fc = FakeClient(['[{"id": 1, "verdict": "supported", "reason": ""}, {"id": 2, "verdict": "unsupported", "reason": "no fraud in #1"}]',
                     '[{"line": 2, "new": "- Fraud losses rose [Z 10-K 2026 · Item 7 · #2]."}]'])

    class Tr:
        def __init__(self):
            self.rows = []

        def log(self, kind, **d):
            self.rows.append((kind, d))

    tr, usage = Tr(), {"input_tokens": 0, "output_tokens": 0}
    out = ag.verify_and_fix(fc, draft, seen, tr, usage)
    kinds = [k for k, _ in tr.rows]
    check("v3: flagged claim is re-cited and the trace keeps draft, verify and revise",
          out == fixed and kinds == ["draft", "verify", "revise"] and dict(tr.rows)["verify"]["flagged"] == 1
          and "Fraud losses in lending." in fc.calls[1]["messages"][0]["content"] and usage["input_tokens"] == 20
          and "Revenue rose 5%" not in fc.calls[1]["messages"][0]["content"].split("FLAGGED LINES")[1].split("CANDIDATE")[0])
    fc2 = FakeClient(['[{"id": 1, "verdict": "unsupported", "reason": "x"}, {"id": 2, "verdict": "supported", "reason": ""}]',
                      "Sorry, I can't do that."])
    check("v3: a malformed revision changes nothing", ag.verify_and_fix(fc2, draft, seen, Tr(), dict(usage)) == draft)
    fc3 = FakeClient(['[{"id": 1, "verdict": "supported"}, {"id": 2, "verdict": "supported"}]'])
    check("v3: nothing flagged = no revision call", ag.verify_and_fix(fc3, draft, seen, Tr(), dict(usage)) == draft and len(fc3.calls) == 1)
    from agent.verify import normalize_citations
    fixed_memo, n = normalize_citations("- Revenue $5B [Z XBRL FY2025; Z 10-K 2026 · Item 7 · #1]. Prior [Z XBRL FY2019].", seen)
    check("short XBRL citations mapped to the exact retrieved id (unknown years left alone)",
          n == 1 and "[Z XBRL · FY ending 2025-12-31 · accn 1; Z 10-K 2026 · Item 7 · #1]" in fixed_memo and "[Z XBRL FY2019]" in fixed_memo)
    import evals.judge as jd

    class CutClient:
        messages = None

        def __init__(self):
            self.messages = self

        def create(self, **kw):
            return NS(content=[NS(type="text", text='{"verdict":"supported","reason":"CET1 fell from 15.7% to 14.6%, the')],
                      usage=NS(input_tokens=1, output_tokens=1))
    check("judge recovers the verdict from a cut-off reply", jd.judge_claim(CutClient(), "m", "c", "s", "j2")["verdict"] == "supported")
    import app_data as ad
    phrasings = ["Net margin 31.3%. Standardized CET1 ratio was 14.6% against a 11.5% requirement.",
                 "Its CET1 ratios were 14.6% (Standardized) and 14.1% (Advanced) against a 11.5% requirement.",
                 "- **CET1 ratio:** Standardized 14.6% and Advanced 14.1%. The requirement is 11.5%."]
    check("app: CET1 read as the Standardized ratio in every phrasing (not net margin, not Advanced)",
          all(ad.bank_measures(t) and ad.bank_measures(t)[0]["value"] == 14.6 for t in phrasings))
    md, notes = ad.memo_html("# X memo\n## Snapshot\n- Revenue was $5 billion [A · #1; A · #2].",
                             [{"claim": "Revenue was $5 billion", "verdict": "unsupported", "reason": "r"}], {})
    check("app: citations become chips, claims get verdict underline, title line dropped, $ escaped",
          "[1,2]</sup>" in md and "#dc3c3d" in md and "# X memo" not in md and "#### Snapshot" in md and "\\$5" in md)
    print("\nAll offline checks passed.")


if __name__ == "__main__":
    main()
