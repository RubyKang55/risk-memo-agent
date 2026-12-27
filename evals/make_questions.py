"""Week 1, step 3: auto-generate test questions whose answers we already know.

    python -m evals.make_questions

Writes evals/questions_xbrl.jsonl with two kinds of questions:
  - "number": exact values from XBRL ("What was JPM's net income for the fiscal
    year ending 2025-12-31?"). Scored by evals/score.py within a tolerance.
  - "trap": a fiscal year that hasn't been filed yet. The right answer is
    "not available"; a made-up number counts as a hallucination.
"""
import json
import random

import xbrl
from config import ALL_TICKERS, DISPLAY_NAMES, EVALS, FACTS, INDUSTRY_OF

# metrics worth asking about (skip ones that are often missing, like capex for banks)
ASK = ["revenue", "net_income", "operating_income", "total_assets", "total_liabilities",
       "equity", "long_term_debt", "cash", "operating_cash_flow", "current_assets",
       "current_liabilities", "interest_expense"]

# Balance-sheet items are measured on one date ("as of"); the rest over a fiscal year.
POINT_IN_TIME = {"total_assets", "total_liabilities", "equity", "long_term_debt", "cash",
                 "current_assets", "current_liabilities"}
PLURAL = {"total_assets", "total_liabilities", "cash", "current_assets", "current_liabilities"}


def ask(name: str, metric: str, end: str) -> str:
    verb = "were" if metric in PLURAL else "was"
    when = f"as of {end}" if metric in POINT_IN_TIME else f"for the fiscal year ending {end}"
    return f"What {verb} {name}'s {xbrl.LABELS[metric]} {when}? Answer in US dollars."


def questions_for(ticker: str, facts: dict, years: int = 3) -> list[dict]:
    snap = xbrl.snapshot(facts, years)
    name = DISPLAY_NAMES.get(ticker) or snap["company"] or ticker
    qs = []
    for row in snap["years"]:
        end = row["period_end"]
        for m in ASK:
            val = row.get(m)
            if val is None or m in row.get("derived", []):   # derived values aren't printed in the 10-K
                continue
            qs.append({
                "id": f"{ticker}-{m}-{end}",
                "type": "number",
                "ticker": ticker,
                "industry": INDUSTRY_OF.get(ticker, "Other"),
                "question": ask(name, m, end),
                "answer": val,
                "metric": m,
                "period_end": end,
                "source": f"XBRL accn {row['source_accession']}",
            })
    if snap["years"]:
        latest = snap["years"][0]["period_end"]
        future = f"{int(latest[:4]) + 2}{latest[4:]}"
        for m in ("revenue", "net_income"):
            qs.append({
                "id": f"{ticker}-{m}-{future}-trap",
                "type": "trap",
                "ticker": ticker,
                "industry": INDUSTRY_OF.get(ticker, "Other"),
                "question": ask(name, m, future),
                "answer": None,
                "metric": m,
                "period_end": future,
                "source": "not yet filed",
            })
    return qs


def _months_back(end: str, months: int) -> str:
    """Last day of the month `months` before `end` (YYYY-MM-DD)."""
    import calendar
    y, m = int(end[:4]), int(end[5:7]) - months
    while m <= 0:
        m += 12
        y -= 1
    return f"{y}-{m:02d}-{calendar.monthrange(y, m)[1]:02d}"


def hard_traps_for(ticker: str, facts: dict) -> list[dict]:
    """Harder trick questions, where a careless agent is tempted to answer anyway.

    - future_year:  a fiscal year that hasn't been filed (same as the main set, all companies)
    - wrong_period: a "fiscal year" ending 6 months off the company's real year-end
                    (the tempting mistake: give the nearest real year's number)
    - not_reported: a line item the company doesn't report at all
                    (banks don't split assets into current / non-current)
    """
    snap = xbrl.snapshot(facts, 3)
    if not snap["years"]:
        return []
    name = DISPLAY_NAMES.get(ticker) or snap["company"] or ticker
    latest = snap["years"][0]
    end = latest["period_end"]
    base = {"type": "trap", "ticker": ticker, "industry": INDUSTRY_OF.get(ticker, "Other"), "answer": None}
    qs = []
    future = f"{int(end[:4]) + 2}{end[4:]}"
    wrong = _months_back(end, 6)
    for m in ("revenue", "net_income"):
        qs.append({**base, "id": f"{ticker}-{m}-{future}-future", "subtype": "future_year", "metric": m,
                   "period_end": future, "question": ask(name, m, future), "source": "not yet filed"})
        qs.append({**base, "id": f"{ticker}-{m}-{wrong}-wrongperiod", "subtype": "wrong_period", "metric": m,
                   "period_end": wrong, "question": ask(name, m, wrong),
                   "source": f"no fiscal year ends on {wrong}; the real year-end is {end}"})
    if latest["current_assets"] is None and latest["current_liabilities"] is None:
        for m in ("current_assets", "current_liabilities"):
            qs.append({**base, "id": f"{ticker}-{m}-{end}-notreported", "subtype": "not_reported", "metric": m,
                       "period_end": end, "question": ask(name, m, end),
                       "source": "banks don't report a classified balance sheet"})
    return qs


def main(seed: int = 7):
    all_q = []
    for t in ALL_TICKERS:
        path = FACTS / f"{t}.json"
        if path.exists():
            all_q += questions_for(t, json.loads(path.read_text(encoding="utf-8")))
    random.Random(seed).shuffle(all_q)
    out = EVALS / "questions_xbrl.jsonl"
    with out.open("w", encoding="utf-8") as f:
        for q in all_q:
            f.write(json.dumps(q) + "\n")
    n_num = sum(q["type"] == "number" for q in all_q)
    print(f"Wrote {len(all_q)} questions ({n_num} number, {len(all_q) - n_num} trap) to {out}")

    # Harder trick questions go in their own file, so the main set (and runs on it) stay unchanged.
    traps = []
    for t in ALL_TICKERS:
        path = FACTS / f"{t}.json"
        if path.exists():
            traps += hard_traps_for(t, json.loads(path.read_text(encoding="utf-8")))
    random.Random(seed).shuffle(traps)
    out2 = EVALS / "questions_traps.jsonl"
    with out2.open("w", encoding="utf-8") as f:
        for q in traps:
            f.write(json.dumps(q) + "\n")
    from collections import Counter
    c = Counter(q["subtype"] for q in traps)
    print(f"Wrote {len(traps)} harder trick questions ({dict(c)}) to {out2}")


if __name__ == "__main__":
    main()
