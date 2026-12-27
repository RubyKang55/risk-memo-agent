"""Scoring helpers (used fully in Week 3, ready now).

score_answer(question, model_text) -> one of:
  "correct"         number within tolerance of the XBRL value
  "wrong"           a number, but not the right one
  "no_answer"       model said it couldn't find it (bad for number questions)
  "correct_refusal" trap question, model said it isn't available (good)
  "hallucination"   trap question, model gave a number anyway (bad)
"""
import re

REFUSAL = re.compile(r"not (yet )?(available|filed|reported|found|disclosed)|no (data|information|filing)|"
                     r"cannot (find|determine)|can't (find|determine)|unable to|does not (exist|appear)|"
                     r"hasn't been filed|has not been filed|not been (reported|filed|released|published)|"
                     r"knowledge cutoff|(don't|do not) have (reliable |that |the )?(data|information|figures?)", re.I)
_MONEY = re.compile(r"\$|\b(trillion|billion|million|thousand|bn)\b", re.I)

_NUM = re.compile(r"(-|−|‑|‒|–|\()?\$?\s*(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s*(trillion|billion|million|thousand|tn|bn|mm|m|k|b)?\b\)?", re.I)
_SCALE = {"trillion": 1e12, "tn": 1e12, "billion": 1e9, "bn": 1e9, "b": 1e9,
          "million": 1e6, "mm": 1e6, "m": 1e6, "thousand": 1e3, "k": 1e3}


def parse_numbers(text: str) -> list[float]:
    """All dollar-ish numbers in a text, scaled: '$1.2 billion' -> 1.2e9, '(3,400)' -> -3400."""
    vals = []
    for m in _NUM.finditer(text):
        neg, whole, frac, unit = m.groups()
        v = float(whole.replace(",", "") + (frac or ""))
        if unit:
            v *= _SCALE[unit.lower()]
        if neg:
            v = -v
        vals.append(v)
    return vals


def _year_like(v):
    return 1990 <= v <= 2100 and float(v).is_integer()


# Words that mean the number is negative, e.g. "a deficit of $17.2 billion" (Boeing's equity).
NEGATIVE_WORDS = re.compile(r"\b(deficit|negative|net loss|loss of|shortfall)\b", re.I)


def score_answer(q: dict, text: str, tol: float = 0.01) -> str:
    refused = bool(REFUSAL.search(text))
    nums = [v for v in parse_numbers(text) if not _year_like(v)]
    if NEGATIVE_WORDS.search(text):
        nums += [-abs(v) for v in nums]
    if q["type"] == "trap":
        return "correct_refusal" if refused or not nums else "hallucination"
    if not text.strip():
        return "no_output"                  # model produced no answer text (measurement failure)
    if refused and not _MONEY.search(text):
        return "no_answer"                  # e.g. "ends August 30, 2026, after my knowledge cutoff"
    if not nums:
        return "no_answer" if refused else "wrong"
    target = q["answer"]
    ok = any(abs(v - target) <= tol * max(abs(target), 1) for v in nums)
    return "correct" if ok else "wrong"


def summarize(results: list[dict]) -> dict:
    """results: [{"question": q, "verdict": str}] -> headline metrics for the README."""
    num = [r for r in results if r["question"]["type"] == "number"]
    trap = [r for r in results if r["question"]["type"] == "trap"]
    pct = lambda a, b: round(100 * a / b, 1) if b else None
    return {
        "number_accuracy_%": pct(sum(r["verdict"] == "correct" for r in num), len(num)),
        "trap_hallucination_%": pct(sum(r["verdict"] == "hallucination" for r in trap), len(trap)),
        "n_number": len(num), "n_trap": len(trap),
    }
