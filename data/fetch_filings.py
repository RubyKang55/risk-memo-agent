"""Week 1, step 1: download XBRL facts + the latest 10-K's Item 1A and Item 7 text.

Run from the project folder:
    python -m data.fetch_filings            # all companies in config.py
    python -m data.fetch_filings AAPL JPM   # just a few
"""
import json
import re
import sys
import warnings

from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

# 10-Ks are inline-XBRL (XHTML); the HTML parser handles them fine.
warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

import sec_client
from config import ALL_TICKERS, FACTS, FILINGS

# Section headings inside a 10-K. A heading must START a line. A 10-K mentions each
# heading several times (table of contents, cross-references like
# 'see "Item 1A. Risk Factors."', the real section), so we keep only matches that
# look like headings and have an end marker, then take the LONGEST one.
SECTIONS = {
    "item_1a_risk_factors": (r"^[ \t]*item\s*1a\.?[\s:\-–—]*risk\s+factors",
                             r"^[ \t]*(item\s*1b\b|item\s*1c\b|item\s*2\.?[\s:\-–—]*properties)"),
    "item_7_mdna": (r"^[ \t]*item\s*7\.?[\s:\-–—]*management.{0,5}s\s+discussion",
                    r"^[ \t]*(item\s*7a\b|item\s*8\.?[\s:\-–—]*financial\s+statements)"),
}

# Some filers put only a pointer or an index entry under "Item 1A"/"Item 7" and print
# the real section elsewhere under a plain heading. Used only when the Item heading
# gives a short result. Each entry: (start, end, ignore_case).
FALLBACKS = {
    "item_1a_risk_factors": [
        # GE-style run-in capitals: "RISK FACTORS. The following discussion..."
        (r"^[ \t]*RISK FACTORS\b",
         r"^[ \t]*(LEGAL PROCEEDINGS|UNRESOLVED STAFF COMMENTS|PROPERTIES|MANAGEMENT AND AUDITOR)", False),
    ],
    "item_7_mdna": [
        # Bank-style (JPM): standalone "Management's discussion and analysis" heading,
        # ends at the auditor's report.
        (r"^[ \t]*management.{0,5}s\s+discussion\s+and\s+analysis[ \t]*$",
         r"^[ \t]*(management.{0,5}s\s+report\s+on\s+internal\s+control|report\s+of\s+independent\s+registered"
         r"|consolidated\s+statements?\s+of\s+(income|operations)[ \t]*$|item\s*7a\b|item\s*8\b)", True),
        # GE-style run-in capitals: "MANAGEMENT'S DISCUSSION AND ANALYSIS OF ... (MD&A). The ..."
        (r"^[ \t]*MANAGEMENT.{0,5}S DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION",
         r"^[ \t]*(CYBERSECURITY|RISK FACTORS|LEGAL PROCEEDINGS|MANAGEMENT AND AUDITOR|REPORT OF INDEPENDENT REGISTERED)", False),
    ],
}
SHORT_SECTION = 3000  # chars; anything shorter is a pointer or a table-of-contents line


# Inline tags split words and links into separate pieces ("RIS" + "K FACTORS",
# 'see the <a>Item 1A. Risk Factors</a> section'). Dropping just these tags keeps
# that text on one line, so only real block-level headings start a line.
_INLINE_TAGS = re.compile(
    r"</?(?:span|a|b|i|u|font|strong|em|small|sup|sub|ix:nonfraction|ix:nonnumeric|ix:continuation)\b[^>]*>",
    flags=re.I)


def html_to_text(html: str) -> str:
    html = _INLINE_TAGS.sub("", html)
    soup = BeautifulSoup(html, "lxml")
    for t in soup(["script", "style"]):
        t.decompose()
    for t in soup.find_all(style=re.compile(r"display:\s*none")):  # hidden XBRL header
        t.decompose()
    text = soup.get_text("\n")
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def _is_cross_reference(text: str, pos: int) -> bool:
    """True if the heading at `pos` is really a link inside a sentence,
    e.g. 'see "\nItem 1A. Risk Factors\n" under ...' or '...in "\nItem 1A. Risk Factors\n."'."""
    rest = text[pos:pos + 12].lstrip()
    if rest[:1] in '"“”’\',;)':
        return True
    if rest[:1] == "." and rest[1:].lstrip(" ")[:1] in '"“”’\'':
        return True
    return False


def extract_section(text: str, start_pat: str, end_pat: str, ignore_case: bool = True) -> str:
    flags = (re.I | re.M) if ignore_case else re.M
    best, best_no_end = "", ""
    for m in re.finditer(start_pat, text, flags=flags):
        if _is_cross_reference(text, m.end()):
            continue
        end = re.search(end_pat, text[m.end():], flags=flags)
        if end:
            chunk = text[m.start(): m.end() + end.start()]
            if len(chunk) > len(best):
                best = chunk
        elif not best_no_end:
            best_no_end = text[m.start():]   # last resort only
    return (best or best_no_end).strip()


def extract(text: str, name: str) -> str:
    """Item heading first; if that gives only a pointer, try the fallback headings."""
    sec = extract_section(text, *SECTIONS[name])
    if len(sec) < SHORT_SECTION:
        for start, end, ignore_case in FALLBACKS.get(name, []):
            alt = extract_section(text, start, end, ignore_case)
            if len(alt) > len(sec):
                sec = alt
    return sec


def extract_mdna(text: str) -> str:
    return extract(text, "item_7_mdna")


def fetch(ticker: str) -> dict:
    ticker = ticker.upper()
    facts = sec_client.company_facts(ticker)
    (FACTS / f"{ticker}.json").write_text(json.dumps(facts), encoding="utf-8")

    meta = sec_client.latest_10k(ticker)
    text = html_to_text(sec_client.get(meta["url"]))
    out_dir = FILINGS / ticker
    out_dir.mkdir(parents=True, exist_ok=True)
    sizes = {}
    for name, (start, end) in SECTIONS.items():
        sec = extract(text, name)
        (out_dir / f"{name}.txt").write_text(sec, encoding="utf-8")
        sizes[name] = len(sec)
    meta["section_chars"] = sizes
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def main(tickers):
    for t in tickers:
        try:
            m = fetch(t)
            flag = "" if min(m["section_chars"].values()) > SHORT_SECTION else "   <-- check: a section looks too short"
            print(f"{t:5} 10-K filed {m['filed']}  {m['section_chars']}{flag}")
        except Exception as e:  # keep going; one odd filing shouldn't stop the batch
            print(f"{t:5} FAILED: {e}")
            if "SEC refused the request (403)" in str(e):
                # Blocked by the SEC: more requests only extend the block, so stop here.
                print("\nStopped: the SEC is blocking this network. Wait 10+ minutes "
                      "with no requests, then try again (turn off any VPN first).")
                return


if __name__ == "__main__":
    main(sys.argv[1:] or ALL_TICKERS)
