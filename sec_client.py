"""Polite, cached SEC EDGAR client.

- Sends the User-Agent the SEC requires.
- Stays under the 10 requests/second fair-access limit.
- Caches every response on disk, so re-running scripts costs nothing.
"""
import hashlib
import json
import time
from urllib.parse import urlparse

import requests

from config import CIK_OVERRIDES, RAW, SEC_APP_NAME, SEC_MAX_RPS, SEC_USER_AGENT

_last_call = [0.0]


def _headers():
    if not SEC_USER_AGENT or "@" not in SEC_USER_AGENT:
        raise RuntimeError(
            "Set SEC_USER_AGENT in your .env file, e.g.\n"
            '  SEC_USER_AGENT="Your Name your.email@school.edu"\n'
            "The SEC blocks requests without a real contact."
        )
    # The SEC wants "Organization/Tool Name contact@email". A bare "Name email"
    # gets 403 "Undeclared Automated Tool", so put a project name first.
    return {"User-Agent": f"{SEC_APP_NAME} {SEC_USER_AGENT}", "Accept-Encoding": "gzip, deflate"}


def get(url: str, as_json: bool = False, refresh: bool = False, max_age_hours: float | None = None):
    """GET a URL from SEC with caching and rate limiting.

    max_age_hours: re-download if the cached copy is older than this (None = keep forever).
    """
    key = hashlib.sha1(url.encode()).hexdigest()[:20]
    path = RAW / (key + (".json" if as_json else ".html"))
    stale = max_age_hours is not None and path.exists() and \
        time.time() - path.stat().st_mtime > max_age_hours * 3600
    if path.exists() and not refresh and not stale:
        text = path.read_text(encoding="utf-8")
        return json.loads(text) if as_json else text

    wait = 1.0 / SEC_MAX_RPS - (time.time() - _last_call[0])
    if wait > 0:
        time.sleep(wait)
    for attempt in range(4):
        headers = _headers()
        headers["Host"] = urlparse(url).netloc
        r = requests.get(url, headers=headers, timeout=30)
        _last_call[0] = time.time()
        if r.status_code == 200:
            break
        if r.status_code in (429, 503):          # slow down and retry
            time.sleep(2 ** attempt)
            continue
        if r.status_code == 403:
            import re
            body = re.sub(r"<[^>]+>", " ", r.text)
            body = " ".join(body.split())[:400]
            raise RuntimeError(
                f"SEC refused the request (403) for {url}\n"
                f"  SEC says: {body or '(empty response)'}\n"
                "  Common causes: a VPN or proxy, too many requests in the last 10 minutes,\n"
                "  or a User-Agent the SEC doesn't accept. Run: python -m tests.check_sec"
            )
        r.raise_for_status()
    else:
        r.raise_for_status()

    path.write_text(r.text, encoding="utf-8")
    return r.json() if as_json else r.text


_ticker_map = {}


def cik_for(ticker: str) -> str:
    """Ticker -> 10-digit CIK with leading zeros (e.g. AAPL -> 0000320193)."""
    if ticker.upper() in CIK_OVERRIDES:
        return CIK_OVERRIDES[ticker.upper()]
    if not _ticker_map:
        data = get("https://www.sec.gov/files/company_tickers.json", as_json=True)
        for row in data.values():
            _ticker_map[row["ticker"].upper()] = str(row["cik_str"]).zfill(10)
    return _ticker_map[ticker.upper()]


def company_facts(ticker: str) -> dict:
    return get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik_for(ticker)}.json", as_json=True)


def submissions(ticker: str, max_age_hours: float | None = None) -> dict:
    return get(f"https://data.sec.gov/submissions/CIK{cik_for(ticker)}.json", as_json=True,
               max_age_hours=max_age_hours)


def latest_10k(ticker: str) -> dict:
    """Metadata + URL of the most recent 10-K's main document."""
    sub = submissions(ticker)
    recent = sub["filings"]["recent"]
    for i, form in enumerate(recent["form"]):
        if form == "10-K":
            accn = recent["accessionNumber"][i]
            doc = recent["primaryDocument"][i]
            cik = str(int(sub["cik"]))
            return {
                "ticker": ticker.upper(),
                "company": sub.get("name"),
                "accession": accn,
                "filed": recent["filingDate"][i],
                "period": recent["reportDate"][i],
                "url": f"https://www.sec.gov/Archives/edgar/data/{cik}/{accn.replace('-', '')}/{doc}",
            }
    raise LookupError(f"No 10-K found for {ticker} (CIK {sub.get('cik')}, {sub.get('name')}). "
                      "If the company re-registered, add its old CIK to CIK_OVERRIDES in config.py.")
