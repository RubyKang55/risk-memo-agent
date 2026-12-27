"""Turn SEC companyfacts JSON into clean annual numbers and ratios.

This file is the "ground truth" for the whole project: the agent's get_financials
tool uses it, and evals/make_questions.py uses it to write questions whose
answers we already know.

Traps handled here:
- Companies use different tags for the same thing (several "revenue" tags).
- A 10-K also repeats older years' numbers, so we dedupe by period end date.
- Duration facts (revenue) must cover ~1 year; quarterly values are dropped.
- Fiscal years differ (Apple's FY ends in September), so we label each value
  by its period end date and keep the end date in the output.
"""
from datetime import date

# metric -> candidate us-gaap tags, most common first
METRICS = {
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet"],
    "net_income": ["NetIncomeLoss"],
    "operating_income": ["OperatingIncomeLoss"],
    "total_assets": ["Assets"],
    "total_liabilities": ["Liabilities"],
    "current_assets": ["AssetsCurrent"],
    "current_liabilities": ["LiabilitiesCurrent"],
    "equity": ["StockholdersEquity",
               "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "long_term_debt": ["LongTermDebtNoncurrent", "LongTermDebt",
                       "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities",  # banks (JPM)
                       "LongTermDebtAndCapitalLeaseObligations"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue",
             "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
             "CashAndDueFromBanks"],                                                # banks
    "operating_cash_flow": ["NetCashProvidedByUsedInOperatingActivities"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment",
              "PaymentsToAcquireProductiveAssets"],                                  # GE
    "interest_expense": ["InterestExpense", "InterestExpenseOperating",          # new tag from FY2024
                         "InterestExpenseNonoperating", "InterestExpenseDebt"],
    # Helpers for derived values (not shown to the agent; see snapshot()).
    "pretax_income": ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
                      "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"],
    "liabilities_and_equity": ["LiabilitiesAndStockholdersEquity"],
    "equity_incl_nci": ["StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
}
HELPERS = {"liabilities_and_equity", "equity_incl_nci"}   # used for calculations, then dropped

LABELS = {
    "revenue": "total revenue", "net_income": "net income", "operating_income": "operating income",
    "total_assets": "total assets", "total_liabilities": "total liabilities",
    "current_assets": "total current assets", "current_liabilities": "total current liabilities",
    "equity": "total stockholders' equity", "long_term_debt": "long-term debt",
    "cash": "cash and cash equivalents", "operating_cash_flow": "net cash from operating activities",
    "capex": "capital expenditures (purchases of property, plant and equipment)",
    "interest_expense": "interest expense",
    "pretax_income": "income before income taxes",
}


def _d(s):
    return date.fromisoformat(s)


def _annual_points(fact: dict):
    """Annual values from one tag: {end_date: {val, filed, accn, tag}}."""
    out = {}
    for unit, rows in fact.get("units", {}).items():
        if unit != "USD":
            continue
        for r in rows:
            if r.get("form") not in ("10-K", "10-K/A") or r.get("fp") != "FY":
                continue
            if "start" in r:  # duration fact: keep only ~1-year periods
                days = (_d(r["end"]) - _d(r["start"])).days
                if not 330 <= days <= 400:
                    continue
            prev = out.get(r["end"])
            if prev is None or r["filed"] > prev["filed"]:  # latest filing wins (restatements)
                out[r["end"]] = {"val": r["val"], "filed": r["filed"], "accn": r["accn"]}
    return out


def annual_series(facts_json: dict, metric: str) -> dict:
    """{end_date: {val, filed, accn, tag}} for a metric, merging candidate tags.

    If several tags report the same year, the first tag in METRICS wins, unless a
    later tag has data for years the first one lacks (companies switch tags).
    """
    gaap = facts_json.get("facts", {}).get("us-gaap", {})
    merged = {}
    for tag in METRICS[metric]:
        if tag not in gaap:
            continue
        for end, p in _annual_points(gaap[tag]).items():
            if end not in merged:
                merged[end] = {**p, "tag": tag}
    return dict(sorted(merged.items()))


def snapshot(facts_json: dict, years: int = 3) -> dict:
    """Last few fiscal years of every metric plus computed ratios."""
    series = {m: annual_series(facts_json, m) for m in METRICS}
    ends = sorted({e for s in series.values() for e in s}, reverse=True)
    # keep fiscal-year ends that have revenue or net income (skips odd stub periods)
    core = [e for e in ends if e in series["revenue"] or e in series["net_income"]][:years]
    table = []
    for e in core:
        row = {"period_end": e}
        for m, s in series.items():
            row[m] = s[e]["val"] if e in s else None
        row["source_accession"] = (series["net_income"].get(e) or series["revenue"].get(e) or {}).get("accn")
        # Derived values, used only when the company doesn't tag the line itself.
        # They are listed in row["derived"] so the test questions can skip them.
        row["derived"] = []
        total_equity = row["equity_incl_nci"] if row["equity_incl_nci"] is not None else row["equity"]
        if row["total_liabilities"] is None and row["liabilities_and_equity"] is not None and total_equity is not None:
            row["total_liabilities"] = row["liabilities_and_equity"] - total_equity   # e.g. Walmart
            row["derived"].append("total_liabilities")
        for h in HELPERS:
            row.pop(h, None)
        table.append(row)
    for i, row in enumerate(table):
        row["ratios"] = ratios(row, table[i + 1] if i + 1 < len(table) else None)
    return {"company": facts_json.get("entityName"), "cik": facts_json.get("cik"), "years": table}


def _div(a, b, digits=3):
    return round(a / b, digits) if a is not None and b not in (None, 0) else None


def ratios(row: dict, prev: dict | None) -> dict:
    fcf = (row["operating_cash_flow"] - row["capex"]
           if row["operating_cash_flow"] is not None and row["capex"] is not None else None)
    growth = (_div(row["revenue"] - prev["revenue"], prev["revenue"])
              if prev and row["revenue"] is not None and prev["revenue"] is not None else None)
    # Interest coverage = operating income / interest expense. Companies that don't report
    # operating income (Pfizer, GE) use EBIT = pre-tax income + interest expense instead.
    # Banks don't split assets into current/non-current, and their interest expense is mostly
    # paid to depositors, so "interest coverage" would be misleading for them.
    is_bank_style = row["current_assets"] is None and row["current_liabilities"] is None
    if is_bank_style:
        ebit, basis = None, None
    elif row["operating_income"] is not None:
        ebit, basis = row["operating_income"], "operating income / interest expense"
    elif row.get("pretax_income") is not None and row["interest_expense"] is not None:
        ebit, basis = row["pretax_income"] + row["interest_expense"], "(pre-tax income + interest expense) / interest expense"
    else:
        ebit, basis = None, None
    return {
        "current_ratio": _div(row["current_assets"], row["current_liabilities"], 2),
        "debt_to_equity": _div(row["long_term_debt"], row["equity"], 2),
        "liabilities_to_assets": _div(row["total_liabilities"], row["total_assets"]),
        "interest_coverage": _div(ebit, row["interest_expense"], 1),
        "interest_coverage_basis": (basis if ebit is not None and row["interest_expense"] else
                                    "not meaningful for banks (interest is mostly paid to depositors)"
                                    if is_bank_style else None),
        "net_margin": _div(row["net_income"], row["revenue"]),
        "free_cash_flow": fcf,
        "revenue_growth": growth,
    }
