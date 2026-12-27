"""Project settings. Edit COMPANIES freely; keep secrets in a .env file, never in code."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
RAW = DATA / "raw"            # cached HTTP responses (so we never download twice)
FACTS = DATA / "facts"        # XBRL companyfacts JSON, one file per ticker
FILINGS = DATA / "filings"    # 10-K text sections, one folder per ticker
CHROMA = DATA / "chroma"      # vector index of filing chunks
TRACES = ROOT / "traces"      # one .jsonl log per agent run
EVALS = ROOT / "evals"

for p in (RAW, FACTS, FILINGS, CHROMA, TRACES, EVALS / "results"):
    p.mkdir(parents=True, exist_ok=True)


def _load_dotenv():
    """Tiny .env reader so you don't need an extra package."""
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()

# The SEC asks every script to identify itself: "Your Name your.email@school.edu".
# Put it in .env as SEC_USER_AGENT=... (see .env.example).
SEC_USER_AGENT = os.environ.get("SEC_USER_AGENT", "")
SEC_APP_NAME = os.environ.get("SEC_APP_NAME", "RiskAgentResearch")  # sent before your name; SEC rejects bare "Name email"
SEC_MAX_RPS = 8  # SEC fair-access limit is 10 requests/second; stay under it

MODEL = os.environ.get("RISK_AGENT_MODEL", "claude-sonnet-5-5")

# Prompt caching (agent loop). Turn off with RISK_AGENT_CACHE=0 to compare costs.
# Cost multipliers vs. normal input tokens, from the API docs (prompt caching, Sonnet 5.5):
# 5-minute cache write 1.25x, cache read 0.05x. Check the docs if you change the model.
USE_CACHE = os.environ.get("RISK_AGENT_CACHE", "1") != "0"
CACHE_WRITE_X, CACHE_READ_X = 1.25, 0.05

# 25 companies across industries (supports the "any industry" story). Edit as you like.
COMPANIES = {
    "Finance":    ["JPM", "GS", "AXP", "V"],
    "Retail":     ["WMT", "TGT", "COST", "NKE"],
    "Healthcare": ["JNJ", "PFE", "UNH", "MDT"],
    "Tech":       ["AAPL", "MSFT", "NVDA", "CRM"],
    "Industrial": ["CAT", "BA", "GE", "XOM"],
    "Consumer":   ["KO", "DIS", "NFLX", "T", "F"],
}
# Tickers whose SEC registration (CIK) changed. The ticker list maps XOM to a new
# 2026 registration that has no 10-K yet; Exxon's 10-Ks are under the original one.
CIK_OVERRIDES = {"XOM": "0000034088"}

# Plain company names for questions and memos (SEC names look like "WALT DISNEY CO/").
DISPLAY_NAMES = {
    "JPM": "JPMorgan Chase", "GS": "Goldman Sachs", "AXP": "American Express", "V": "Visa",
    "WMT": "Walmart", "TGT": "Target", "COST": "Costco", "NKE": "Nike",
    "JNJ": "Johnson & Johnson", "PFE": "Pfizer", "UNH": "UnitedHealth Group", "MDT": "Medtronic",
    "AAPL": "Apple", "MSFT": "Microsoft", "NVDA": "Nvidia", "CRM": "Salesforce",
    "CAT": "Caterpillar", "BA": "Boeing", "GE": "GE Aerospace", "XOM": "Exxon Mobil",
    "KO": "Coca-Cola", "DIS": "Disney", "NFLX": "Netflix", "T": "AT&T", "F": "Ford",
}

ALL_TICKERS = [t for group in COMPANIES.values() for t in group]
INDUSTRY_OF = {t: ind for ind, group in COMPANIES.items() for t in group}
