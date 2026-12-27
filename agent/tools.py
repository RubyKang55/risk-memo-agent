"""The agent's three tools. Each returns plain JSON-able data with a source id
on every piece, so every claim in the memo can be traced back.

Test them by hand before any AI is involved:
    python -m agent.tools AAPL
"""
import json
import math
import re
import sys
import time
from collections import Counter

import requests

import xbrl
from config import CHROMA, FACTS

# ---------- 1. exact numbers from XBRL ----------

def get_financials(ticker: str, years: int = 3) -> dict:
    """Last `years` fiscal years of key numbers and ratios, from SEC XBRL data."""
    path = FACTS / f"{ticker.upper()}.json"
    if not path.exists():
        return {"error": f"No data for {ticker}. Run: python -m data.fetch_filings {ticker}"}
    snap = xbrl.snapshot(json.loads(path.read_text(encoding="utf-8")), years)
    for row in snap["years"]:
        row["source"] = f"{ticker.upper()} XBRL · FY ending {row['period_end']} · accn {row['source_accession']}"
    from config import DISPLAY_NAMES
    snap["company"] = DISPLAY_NAMES.get(ticker.upper(), snap["company"])
    snap["note"] = ("Values are in US dollars (not thousands or millions). Ratios are computed from these values. "
                    "Fields listed in 'derived' were calculated (e.g. total liabilities = total liabilities "
                    "and equity minus total equity) because the company does not report that line directly. "
                    "A null value means the company does not report it in XBRL: write 'Not found in the filings'.")
    return snap


# ---------- 2. search the 10-K text ----------

_WORD = re.compile(r"[a-z0-9]+")


SECTIONS = {"risk_factors": "Item 1A", "mdna": "Item 7"}


def _keyword_search(ticker, query, k, section=None):
    """Fallback when ChromaDB isn't installed or indexed yet: simple TF-IDF-style ranking."""
    from agent.index_filings import iter_chunks
    docs = [(cid, text, meta) for cid, text, meta in iter_chunks()
            if meta["ticker"] == ticker and (section is None or meta["section"] == section)]
    if not docs:
        return []
    q = _WORD.findall(query.lower())
    df = Counter(w for _, t, _ in docs for w in set(_WORD.findall(t.lower())))
    scored = []
    for cid, text, meta in docs:
        tf = Counter(_WORD.findall(text.lower()))
        s = sum(tf[w] * math.log(1 + len(docs) / (1 + df[w])) for w in q)
        scored.append((s, cid, text))
    scored.sort(reverse=True)
    return [{"source": cid, "text": text} for s, cid, text in scored[:k] if s > 0]


def _search_one(ticker, query, k, section):
    """k passages from one section ("Item 1A" / "Item 7"), or from both if section is None."""
    try:
        import chromadb
        col = chromadb.PersistentClient(path=str(CHROMA)).get_collection("filings")
        where = {"ticker": ticker} if section is None else {"$and": [{"ticker": ticker}, {"section": section}]}
        res = col.query(query_texts=[query], n_results=k, where=where)
        return [{"source": m["cite"], "text": d} for d, m in zip(res["documents"][0], res["metadatas"][0])]
    except Exception:
        return _keyword_search(ticker, query, k, section)


def search_filing(ticker: str, query: str, section: str = "both", k: int = 6) -> list[dict]:
    """Passages from the company's latest 10-K.

    section: "risk_factors" (Item 1A), "mdna" (Item 7), or "both".
    "both" returns the best k/2 from EACH section, so a very long MD&A (banks have
    ~4x more MD&A text than Risk Factors) can't crowd the Risk Factors out.
    """
    ticker = ticker.upper()
    if section in SECTIONS:
        return _search_one(ticker, query, k, SECTIONS[section])
    half = max(1, k // 2)
    return (_search_one(ticker, query, half, SECTIONS["risk_factors"])
            + _search_one(ticker, query, k - half, SECTIONS["mdna"]))


# ---------- 3. recent news (best effort) ----------

def get_news(company_name: str, days: int = 30, n: int = 10) -> list[dict]:
    """Recent headlines from the free GDELT news API. Headlines only, so the
    agent must treat them as leads, not facts.

    Results are cached for a day in data/raw/, so re-running a memo doesn't call
    GDELT again. GDELT allows about 1 request every 5 seconds per network and
    answers HTTP 429 when busy, so we wait and retry a few times.
    """
    from config import RAW
    cache = RAW / f"news_{re.sub(r'[^A-Za-z0-9]+', '_', company_name)}_{days}d.json"
    if cache.exists() and time.time() - cache.stat().st_mtime < 24 * 3600:
        return json.loads(cache.read_text(encoding="utf-8"))

    url = "https://api.gdeltproject.org/api/v2/doc/doc"
    params = {"query": f'"{company_name}" sourcelang:english', "mode": "artlist",
              "format": "json", "maxrecords": n, "timespan": f"{days}d", "sort": "datedesc"}
    headers = {"User-Agent": "RiskAgentResearch/1.0 (student project)"}
    problem = ""
    for wait in (0, 10, 20, 40):                   # back off: 10 s, 20 s, 40 s
        time.sleep(wait)
        try:
            r = requests.get(url, params=params, headers=headers, timeout=20)
        except Exception as e:
            return [{"error": f"news unavailable (request failed: {e})"}]
        text = r.text.strip()
        if r.status_code == 200 and (not text or text.startswith("{")):
            arts = r.json().get("articles", []) if text else []   # empty body = no articles
            out = [{"source": f"News · {a.get('domain')} · {a.get('seendate', '')[:8]}",
                    "title": a.get("title"), "url": a.get("url")} for a in arts]
            cache.write_text(json.dumps(out), encoding="utf-8")
            return out
        problem = f"HTTP {r.status_code}: {text[:120]}"
        if r.status_code != 429:                   # only rate limits are worth retrying
            break
    return [{"error": f"news unavailable ({problem})"}]


# 8-K item codes (SEC Form 8-K). RED_FLAGS are items that usually signal risk.
ITEMS_8K = {
    "1.01": "Entered a material agreement", "1.02": "Ended a material agreement",
    "1.03": "Bankruptcy or receivership", "1.05": "Material cybersecurity incident",
    "2.01": "Completed an acquisition or disposition", "2.02": "Results of operations (earnings release)",
    "2.03": "New direct financial obligation (debt)", "2.04": "Event that accelerates a financial obligation",
    "2.05": "Exit or restructuring costs", "2.06": "Material impairment",
    "3.01": "Delisting notice or listing problem", "3.02": "Unregistered sale of equity",
    "3.03": "Change to shareholders' rights", "4.01": "Change of auditor",
    "4.02": "Prior financial statements can no longer be relied on",
    "5.01": "Change in control", "5.02": "Director or executive officer change",
    "5.03": "Bylaw or fiscal-year change", "5.07": "Shareholder vote results",
    "7.01": "Regulation FD disclosure", "8.01": "Other events",
}
RED_FLAGS = {"1.03", "1.05", "2.04", "2.05", "2.06", "3.01", "4.01", "4.02", "5.01"}


def events_from_submissions(sub: dict, ticker: str, since: str) -> list[dict]:
    """8-K filings on or after `since` (YYYY-MM-DD), newest first, with plain-English items."""
    rec = sub["filings"]["recent"]
    cik = str(int(sub["cik"]))
    out = []
    for form, date, items, accn in zip(rec["form"], rec["filingDate"], rec["items"], rec["accessionNumber"]):
        if not form.startswith("8-K") or date < since:
            continue
        codes = [c.strip() for c in items.split(",") if c.strip() and c.strip() != "9.01"]
        out.append({
            "source": f"{ticker.upper()} {form} {date} · accn {accn}",
            "date": date,
            "form": form,
            "items": [f"{c} {ITEMS_8K.get(c, 'Other item')}" for c in codes],
            "red_flag": any(c in RED_FLAGS for c in codes),
            "url": f"https://www.sec.gov/Archives/edgar/data/{cik}/{accn.replace('-', '')}/",
        })
    return out


def get_recent_events(ticker: str, days: int = 180) -> list[dict]:
    """Material events the company reported to the SEC on Form 8-K in the last `days` days.
    Official filings, so they can be cited as facts (what was filed, and when)."""
    from datetime import date, timedelta
    import sec_client
    try:
        sub = sec_client.submissions(ticker, max_age_hours=24)   # refresh daily
    except Exception as e:
        return [{"error": f"SEC filings unavailable: {e}"}]
    since = (date.today() - timedelta(days=days)).isoformat()
    events = events_from_submissions(sub, ticker, since)
    return events or [{"note": f"No 8-K filings in the last {days} days."}]


# Tool definitions in the format the Claude API expects (used in Week 2)
TOOL_SPECS = [
    {"name": "get_financials",
     "description": "Exact financial statement numbers and ratios for the last fiscal years, from SEC XBRL data. Use for every number in the memo.",
     "input_schema": {"type": "object", "properties": {"ticker": {"type": "string"}}, "required": ["ticker"]}},
    {"name": "search_filing",
     "description": "Search the company's latest 10-K text. Returns passages with citation ids. "
                    "Use section='risk_factors' (Item 1A) to find the risks the company itself names, "
                    "section='mdna' (Item 7) for what happened this year and management's explanations, "
                    "or 'both' (default: half from each).",
     "input_schema": {"type": "object", "properties": {
         "ticker": {"type": "string"},
         "query": {"type": "string"},
         "section": {"type": "string", "enum": ["risk_factors", "mdna", "both"]}},
                      "required": ["ticker", "query"]}},
    {"name": "get_recent_events",
     "description": "Material events the company reported to the SEC on Form 8-K in the last 180 days "
                    "(executive changes, acquisitions, impairments, restructurings, debt, auditor changes). "
                    "Each event has a citation id. red_flag=true marks items that usually signal risk.",
     "input_schema": {"type": "object", "properties": {"ticker": {"type": "string"}}, "required": ["ticker"]}},
]
# get_news (GDELT headlines) is kept above but not offered to the agent: GDELT rate-limits
# shared networks (HTTP 429). SEC 8-K events replace it.
TOOLS = {"get_financials": get_financials, "search_filing": search_filing, "get_recent_events": get_recent_events}


if __name__ == "__main__":
    t = (sys.argv[1:] or ["AAPL"])[0]
    fin = get_financials(t)
    print(json.dumps(fin, indent=2)[:3000])
    for hit in search_filing(t, "liquidity risk debt refinancing", k=3):
        print("\n---", hit["source"], "\n", hit["text"][:400])
