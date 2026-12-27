"""Week 3, step 2: check every cited claim in a memo against its sources.

    python -m evals.judge --latest v2                 # latest v2 memo for each company
    python -m evals.judge --latest v1                 # same for the v1 baseline
    python -m evals.judge traces/JPM-v2-....jsonl     # one memo
    python -m evals.judge --latest v2 --dry-run       # show claims + sources, no API calls
    python -m evals.judge --latest v2 --judge-prompt j2   # revised judge instructions (see JUDGE_PROMPTS)

How it works:
  1. Take the final memo from an agent trace.
  2. Split it into claims: each piece of text that ends with one or more [citations].
     Sentences with a number but no citation are counted as "uncited".
  3. Look up each cited source: 10-K passage text, the XBRL row for that fiscal year,
     or the 8-K record.
  4. A judge model sees ONLY the claim and its sources and answers
     supported / partially_supported / unsupported, with a short reason.

Verdicts are cached in evals/results/judge_cache.jsonl, so re-running is free.
Per-memo results go to evals/results/claims-<trace name>.jsonl.
"""
import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from config import EVALS, MODEL, TRACES

RESULTS = EVALS / "results"
CACHE = RESULTS / "judge_cache.jsonl"

JUDGE_PROMPT = """You check whether a claim from a company risk memo is supported by its cited sources.

Judge ONLY against the sources below, not your own knowledge.
- "supported": every factual detail in the claim (numbers, dates, names, events, direction of change) is stated in the sources or follows by simple arithmetic (difference, ratio, percent change). Rounding is fine (e.g. $57,048 million = $57.0 billion).
- "partially_supported": some factual details are supported, at least one is not in the sources.
- "unsupported": the main factual content is not in the sources, or the sources contradict it.
Opinions and framing ("this matters because", "a key risk") are not facts; judge only the factual content. Values in XBRL data are in US dollars.

Claim:
{claim}

Sources:
{sources}

Reply with JSON only: {{"verdict": "supported" | "partially_supported" | "unsupported", "reason": "<one sentence; name the unsupported detail if any>"}}"""

# j2 adds one rule after human grading showed j1 is too strict on scenario bullets
# ("What would change this view"): 10 of 10 disagreements there were j1 marking a hypothetical
# as an unsupported fact. Validated on a held-out sample (evals/human_grade.py --sheet holdout).
JUDGE_PROMPT_J2 = JUDGE_PROMPT.replace(
    'Opinions and framing ("this matters because", "a key risk") are not facts; judge only the factual content.',
    'Opinions and framing ("this matters because", "a key risk") are not facts; judge only the factual content.\n'
    '- Forward-looking or hypothetical statements are not facts: scenarios and conditions such as "if X falls", '
    '"further declines", "continued growth", "debt staying near $Y while Z falls", or what "would change this view". '
    'Do not mark a claim down because a future or hypothetical event is not in the sources. Check only the factual '
    'parts inside it (current values, past changes it states, statements it attributes to the company). If those are '
    'supported, the claim is supported. A scenario that misstates a current value, or says the filing states '
    'something it does not, is still a problem.')
assert JUDGE_PROMPT_J2 != JUDGE_PROMPT
JUDGE_PROMPTS = {"j1": JUDGE_PROMPT, "j2": JUDGE_PROMPT_J2}

# ---------- 1. claims ----------

_CITE_GROUP = re.compile(r"((?:\s*\[[^\[\]]{6,}\])+)")
_MD = re.compile(r"[*_`#>|]+")


def split_ids(group: str) -> list[str]:
    """'[A · #1; A · #2]', '[A · #187, #186]' and '[A][B]' -> separate ids."""
    ids = []
    for br in re.findall(r"\[([^\[\]]+)\]", group):
        for piece in (x.strip() for x in br.split(";") if x.strip()):
            m = re.match(r"^(.*· #)(\d+)((?:\s*,\s*#?\d+)+)$", piece)
            if m:                                   # 'A · Item 7 · #187, #186' shorthand
                ids += [m.group(1) + n for n in [m.group(2)] + re.findall(r"\d+", m.group(3))]
            elif re.match(r"^#\d+$", piece) and ids:  # '...; #25' -> same prefix as previous id
                ids.append(ids[-1].rsplit("#", 1)[0] + piece)
            else:
                ids.append(piece)
    return ids


def extract_claims(memo: str) -> tuple[list[dict], list[str]]:
    """-> (claims [{text, cites}], uncited sentences that contain a number)."""
    claims, uncited = [], []
    section = "(top)"
    for line in memo.splitlines():
        raw = line.strip()
        if raw.startswith("#"):
            section = raw.strip("# ").strip()
            continue
        if not raw or set(raw) <= set("|-: "):
            continue
        parts = _CITE_GROUP.split(raw)
        # parts = [text, cites, text, cites, ..., trailing text]
        for i in range(0, len(parts) - 1, 2):
            text = _MD.sub(" ", parts[i]).strip(" -:;,.\t")
            text = re.sub(r"\s+", " ", text)
            ids = split_ids(parts[i + 1])
            if re.fullmatch(r"(?i)sources?( for all rows)?", text):
                continue                                # a label under a table, not a claim
            if re.search(r"(?i)not found in the filings", text) and len(text.split()) <= 16:
                continue                                # a table cell saying a value is missing, not a claim
            if len(text.split()) >= 3 and ids:
                claims.append({"text": text, "cites": ids, "section": section})
        tail = _MD.sub(" ", parts[-1]).strip()
        for sent in re.split(r"(?<=[.!?])\s+", tail):
            if re.search(r"\d", sent) and len(sent.split()) >= 4 and not raw.startswith("|"):
                uncited.append(re.sub(r"\s+", " ", sent))
    return claims, uncited


# ---------- 2. sources ----------

_chunks = None


def _chunk_text(cite: str):
    global _chunks
    if _chunks is None:
        from agent.index_filings import iter_chunks
        _chunks = {cid: text for cid, text, _ in iter_chunks()}
    return _chunks.get(cite)


_SEEN_FIN = {}      # ticker -> get_financials output the agent saw in this trace (if saved)


def resolve(cite: str) -> tuple[str, str | None]:
    """Citation id -> (kind, source text or None)."""
    if " 10-K " in cite and "· Item" in cite:
        return "10-K", _chunk_text(cite)
    m = re.match(r"(\S+) XBRL · FY ending (\d{4}-\d{2}-\d{2})", cite)
    if m:
        from agent.tools import get_financials
        fin = _SEEN_FIN.get(m.group(1).upper()) or get_financials(m.group(1))
        for row in fin.get("years", []):
            if row["period_end"] == m.group(2):
                keep = {k: v for k, v in row.items() if k not in ("source",)}
                return "XBRL", f"{fin['company']} XBRL data, fiscal year ending {m.group(2)}: " + json.dumps(keep)
        return "XBRL", None
    m = re.match(r"(\S+) (8-K(?:/A)?) (\d{4}-\d{2}-\d{2}) · accn (\S+)", cite)
    if m:
        import sec_client
        from agent.tools import events_from_submissions
        try:
            events = events_from_submissions(sec_client.submissions(m.group(1)), m.group(1), "2000-01-01")
        except Exception:
            return "8-K", None
        for e in events:
            if m.group(4) in e["source"]:
                return "8-K", json.dumps({k: e[k] for k in ("source", "date", "form", "items", "red_flag")})
        return "8-K", None
    return "other", None


# ---------- 3. judge ----------

def _load_cache() -> dict:
    out = {}
    if CACHE.exists():
        for line in CACHE.open(encoding="utf-8"):
            r = json.loads(line)
            out[r["key"]] = r
    return out


def judge_claim(client, judge_model: str, claim: str, sources: str, prompt: str = "j1") -> dict:
    resp = client.messages.create(model=judge_model, max_tokens=1000,
                                  messages=[{"role": "user", "content": JUDGE_PROMPTS[prompt].format(claim=claim, sources=sources)}])
    text = "".join(b.text for b in resp.content if b.type == "text")
    m = re.search(r"\{.*\}", text, re.S)
    try:
        out = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        out = {}
    verdict = out.get("verdict")
    if verdict is None:                       # reply cut off mid-JSON: recover the verdict if it's there
        mv = re.search(r'"verdict"\s*:\s*"(supported|partially_supported|unsupported)"', text)
        mr = re.search(r'"reason"\s*:\s*"([^"]*)', text)
        if mv:
            verdict, out = mv.group(1), {"reason": (mr.group(1) if mr else "") + " (reply was cut off)"}
    if verdict not in ("supported", "partially_supported", "unsupported"):
        verdict, out["reason"] = "judge_error", f"could not parse: {text[:200]}"
    return {"verdict": verdict, "reason": out.get("reason", ""),
            "tokens_in": resp.usage.input_tokens, "tokens_out": resp.usage.output_tokens}


def is_forward_looking(section: str) -> bool:
    return section.lower().startswith("what would change")


def sources_for(cites: list[str]) -> tuple[str, list[str]]:
    srcs, missing = [], []
    for cid in cites:
        _, text = resolve(cid)
        if text:
            srcs.append(f"[{cid}]\n{text}")
        else:
            missing.append(cid)
    return "\n\n".join(srcs), missing


import threading
_CACHE_LOCK = threading.Lock()


def cached_verdict(client, judge_model, prompt, claim, sources, cache) -> dict:
    """Judge one claim, using/adding to the cache. j1 keys keep their original format. Thread-safe."""
    raw = f"{judge_model}\n{claim}\n{sources}"
    key = hashlib.sha1((raw if prompt == "j1" else f"{prompt}|{raw}").encode()).hexdigest()
    if key not in cache or cache[key].get("verdict") == "judge_error":     # retry earlier failures
        if client is None:
            import anthropic
            client = anthropic.Anthropic()
        res = judge_claim(client, judge_model, claim, sources, prompt)
        with _CACHE_LOCK:
            cache[key] = {"key": key, "prompt": prompt, **res}
            if res["verdict"] != "judge_error":                      # don't save failures
                with CACHE.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(cache[key]) + "\n")
    return cache[key]


# ---------- 4. run ----------

def memo_from_trace(path: Path) -> tuple[str, dict]:
    rows = [json.loads(l) for l in path.open(encoding="utf-8")]
    start = rows[0]
    finals = [r for r in rows if r["kind"] == "final"]
    return (finals[-1]["memo"] if finals else ""), {"ticker": start.get("ticker", "").upper(),
                                                    "prompt": start.get("prompt", "v1"), "trace": path.name}


def latest_traces(version: str) -> list[Path]:
    best = {}
    for p in sorted(TRACES.glob("*.jsonl")):
        memo, info = memo_from_trace(p)
        if memo and info["prompt"] == version:
            best[info["ticker"]] = p          # sorted by name = by time, so the last one wins
    return [best[t] for t in sorted(best)]


def check_memo(path: Path, client, judge_model: str, cache: dict, dry_run: bool, prompt: str = "j1") -> dict:
    memo, info = memo_from_trace(path)
    # Use the financial data exactly as the agent saw it, if the trace saved it (traces from
    # Dec 15, 2026 evening on); older traces fall back to today's data.
    _SEEN_FIN.clear()
    for r in map(json.loads, path.open(encoding="utf-8")):
        if r.get("kind") == "tool_result" and r.get("name") == "get_financials" and r.get("full"):
            try:
                fin = json.loads(r["full"])
                _SEEN_FIN[info["ticker"]] = fin
            except json.JSONDecodeError:
                pass
    info["xbrl_source"] = "as seen in trace" if _SEEN_FIN else "current data"
    claims, uncited = extract_claims(memo)
    out_rows = []
    todo = []
    for c in claims:
        sources, missing = sources_for(c["cites"])
        row = {**info, "claim": c["text"], "cites": c["cites"], "section": c["section"],
               "unresolved_cites": missing}
        if not sources:
            row.update(verdict="unresolved", reason="none of the cited ids could be found")
        elif dry_run:
            row.update(verdict="(dry run)", reason="")
        else:
            todo.append((row, c["text"], sources))
        out_rows.append(row)
    # judge up to 4 claims at a time (the cache makes repeats free)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=4) as ex:
        verdicts = list(ex.map(lambda t: cached_verdict(client, judge_model, prompt, t[1], t[2], cache), todo))
    for (row, _, _), v in zip(todo, verdicts):
        row.update(verdict=v["verdict"], reason=v["reason"], judge_model=judge_model, judge_prompt=prompt)
    if not dry_run:
        suffix = "" if prompt == "j1" else f".{prompt}"
        with (RESULTS / f"claims-{path.stem}{suffix}.jsonl").open("w", encoding="utf-8") as f:
            for r in out_rows:
                f.write(json.dumps(r) + "\n")
    v = Counter(r["verdict"] for r in out_rows)
    return {**info, "claims": len(out_rows), "uncited": len(uncited), "verdicts": dict(v),
            "rows": out_rows, "uncited_sentences": uncited}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("traces", nargs="*")
    ap.add_argument("--latest", choices=["v1", "v2", "v3"])
    ap.add_argument("--judge-model", default=MODEL)
    # j2 is the default since the held-out check (evals/week3_results.md): never worse than j1,
    # less strict on scenario bullets, no extra leniency. j1 stays available for comparisons.
    ap.add_argument("--judge-prompt", choices=sorted(JUDGE_PROMPTS), default="j2")
    ap.add_argument("--dry-run", action="store_true", help="show claims and sources, no API calls")
    a = ap.parse_args()
    paths = [Path(p) for p in a.traces] + (latest_traces(a.latest) if a.latest else [])
    if not paths:
        ap.error("give trace files or --latest v1/v2")

    client = None
    if not a.dry_run:
        import anthropic
        client = anthropic.Anthropic()
    cache = _load_cache()
    total = Counter()
    n_claims = n_uncited = 0
    print(f"Judge: {a.judge_model}, instructions {a.judge_prompt}\n")
    for p in paths:
        r = check_memo(p, client, a.judge_model, cache, a.dry_run, a.judge_prompt)
        n_claims += r["claims"]
        n_uncited += r["uncited"]
        total.update(r["verdicts"])
        print(f"{r['ticker']:5} {r['prompt']}  {r['claims']:3} claims  {r['uncited']:2} uncited  {r['verdicts']}   ({r['trace']})")
        for row in r["rows"]:
            if a.dry_run or row["verdict"] not in ("supported",):
                print(f"   {row['verdict']:<20} {row['claim'][:110]}")
                if row["reason"]:
                    print(f"   {'':<20} -> {row['reason'][:160]}")
                if a.dry_run:
                    print(f"   {'':<20} cites: {row['cites']}  unresolved: {row['unresolved_cites']}")
    judged = sum(total[k] for k in ("supported", "partially_supported", "unsupported"))
    pct = lambda k: round(100 * total[k] / judged, 1) if judged else None
    summary = {"memos": len(paths), "claims": n_claims, "judged": judged,
               "supported_%": pct("supported"), "partially_supported_%": pct("partially_supported"),
               "unsupported_%": pct("unsupported"), "unresolved": total["unresolved"],
               "judge_errors": total["judge_error"], "uncited_sentences_with_numbers": n_uncited,
               "judge_model": a.judge_model, "judge_prompt": a.judge_prompt}
    print("\n" + json.dumps(summary, indent=2))
    if not a.dry_run and a.latest:
        suffix = "" if a.judge_prompt == "j1" else f"-{a.judge_prompt}"
        (RESULTS / f"claims-summary-{a.latest}{suffix}.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
