"""v3: check a draft memo's claims against the sources the agent retrieved, then fix them.

Used by agent/agent.py when run with --prompt v3:
  1. draft   - the agent writes the memo (same instructions as v2)
  2. verify  - every cited claim is checked against its cited sources, in batches
               (same rules as the j2 judge: scenarios are not facts; check current values)
  3. revise  - flagged claims are re-cited to a retrieved passage that supports them,
               rewritten to what the sources say, or removed. Nothing else changes.

Note: the verifier is part of the agent. Evaluation still uses the separate judge
(evals/judge.py, one call per claim) and human grading, so v3 is not graded by its own check.
"""
import json
import re

from evals.judge import extract_claims, resolve

VERIFY_PROMPT = """You check claims from a draft company risk memo against the sources the writer retrieved.

Rules (judge ONLY against the sources, not your own knowledge):
- "supported": every factual detail in the claim (numbers, dates, names, events, direction of change) is in its cited sources or follows by simple arithmetic. Rounding is fine ($57,048 million = $57.0 billion). XBRL values are in US dollars.
- "partially_supported": some factual details are supported, at least one is not in the cited sources.
- "unsupported": the main factual content is not in the cited sources, or they contradict it.
- Opinions and framing ("this matters because", "a key risk") are not facts.
- Forward-looking or hypothetical statements are not facts ("if X falls", "continued growth", "debt staying near $Y while Z falls"). Check only the current values and stated facts inside them.
- A claim citing a source id marked (NOT RETRIEVED) is unsupported unless its other sources cover it.

SOURCES
{sources}

CLAIMS
{claims}

Reply with JSON only: a list with one object per claim, in order:
[{{"id": 1, "verdict": "supported" | "partially_supported" | "unsupported", "reason": "<one sentence; name the unsupported detail>"}}, ...]"""

REVISE_PROMPT = """A fact-checker flagged some lines in your company risk memo. Fix ONLY those lines.

For each flagged line, in this order of preference:
1. If a candidate source below states the flagged detail, keep the wording and add or change the citation to that source id. Prefer this over deleting a correct number.
2. Otherwise, rewrite the claim to say only what its sources support (keep a citation).
3. If nothing supports it, remove the unsupported part; if nothing is left, return an empty new line.
Scenario lines (marked SCENARIO: things that would change the view, "if", "continued", "returning toward") are allowed to describe things that have not happened. Never delete a scenario for that reason: only correct its current facts and citations.
Do not add new facts. Keep Markdown formatting (bullets, bold) the same.

FLAGGED LINES
{flagged}

CANDIDATE SOURCES
{sources}

Reply with JSON only: [{{"line": <line number>, "new": "<the full corrected line>"}}, ...]"""


def seen_sources(tool_name: str, out) -> dict:
    """Citation id -> source text, from one tool result (exactly what the agent saw)."""
    seen = {}
    if tool_name == "search_filing" and isinstance(out, list):
        for h in out:
            if isinstance(h, dict) and h.get("source") and h.get("text"):
                seen[h["source"]] = h["text"]
    elif tool_name == "get_financials" and isinstance(out, dict):
        for row in out.get("years", []):
            if row.get("source"):
                data = {k: v for k, v in row.items() if k != "source"}
                seen[row["source"]] = f"{out.get('company')} XBRL data, fiscal year ending {row['period_end']}: {json.dumps(data)}"
    elif tool_name == "get_recent_events" and isinstance(out, list):
        for e in out:
            if isinstance(e, dict) and e.get("source"):
                seen[e["source"]] = json.dumps({k: e.get(k) for k in ("source", "date", "form", "items", "red_flag")})
    return seen


_SHORT_XBRL = re.compile(r"\b([A-Z]{1,5}) XBRL(?: data)?[ ·,]*(?:FY ?(?:ending )?)?(\d{4})(?:-\d{2}-\d{2})?\b")


def normalize_citations(memo: str, seen: dict) -> tuple[str, int]:
    """Replace short, made-up XBRL citations ('PFE XBRL FY2025') with the exact id the agent retrieved
    ('PFE XBRL · FY ending 2025-12-31 · accn ...'). Deterministic: a fixed-format problem is fixed in code,
    not by asking the model (v3 run 1: the model's revision kept the bad ids)."""
    full = {}
    for cid in seen:
        m = re.match(r"(\S+) XBRL · FY ending (\d{4})-\d{2}-\d{2}", cid)
        if m:
            full[(m.group(1), m.group(2))] = cid
    n = 0

    def fix_bracket(b):
        nonlocal n
        parts = []
        for piece in b.group(1).split(";"):
            p = piece.strip()
            m = _SHORT_XBRL.fullmatch(p)
            if m and p not in seen and (m.group(1), m.group(2)) in full:
                parts.append(full[(m.group(1), m.group(2))])
                n += 1
            else:
                parts.append(p)
        return "[" + "; ".join(parts) + "]"

    return re.sub(r"\[([^\[\]]+)\]", fix_bracket, memo), n


def _parse_list(text: str) -> list:
    m = re.search(r"\[.*\]", text, re.S)
    try:
        return json.loads(m.group(0)) if m else []
    except json.JSONDecodeError:
        return []


def verify(client, model: str, memo: str, seen: dict, batch: int = 12) -> tuple[list[dict], dict]:
    """-> (one result per claim, token usage)."""
    claims, _ = extract_claims(memo)
    usage = {"in": 0, "out": 0}
    results = []
    for start in range(0, len(claims), batch):
        part = claims[start:start + batch]
        labels, src_lines, claim_lines = {}, [], []
        for n, c in enumerate(part, 1):
            tags = []
            for cid in c["cites"]:
                if cid not in labels:
                    labels[cid] = f"S{len(labels) + 1}"
                    text = seen.get(cid) or resolve(cid)[1]
                    src_lines.append(f"[{labels[cid]}] {cid}\n{(text or '(NOT RETRIEVED)')[:2500]}")
                tags.append(labels[cid])
            claim_lines.append(f"{n}. {c['text']}  (cites: {', '.join(tags)})")
        resp = client.messages.create(model=model, max_tokens=3000, messages=[{"role": "user", "content":
            VERIFY_PROMPT.format(sources="\n\n".join(src_lines), claims="\n".join(claim_lines))}])
        usage["in"] += resp.usage.input_tokens
        usage["out"] += resp.usage.output_tokens
        verdicts = {int(v.get("id", 0)): v for v in _parse_list("".join(b.text for b in resp.content if b.type == "text"))
                    if isinstance(v, dict)}
        for n, c in enumerate(part, 1):
            v = verdicts.get(n, {})
            verdict = v.get("verdict") if v.get("verdict") in ("supported", "partially_supported", "unsupported") else "unchecked"
            results.append({"claim": c["text"], "cites": c["cites"], "section": c["section"],
                            "verdict": verdict, "reason": v.get("reason", "")})
    return results, usage


_WORDS = re.compile(r"[a-z0-9.%$]+")


def _candidates(claim: str, cites: list[str], seen: dict, k: int = 4) -> list[str]:
    """The claim's own sources plus the k retrieved sources that share the most words with it."""
    words = set(_WORDS.findall(claim.lower()))
    scored = sorted(((len(words & set(_WORDS.findall(t.lower()))), cid) for cid, t in seen.items() if cid not in cites),
                    reverse=True)
    return list(dict.fromkeys([c for c in cites if c in seen] + [cid for _, cid in scored[:k]]))


def revise(client, model: str, memo: str, flagged: list[dict], seen: dict) -> tuple[str, dict]:
    """Fix only the flagged lines: send those lines + a few candidate sources, get back corrected lines.
    (The first version re-sent the whole memo and every source: ~29K input tokens to fix one citation.)"""
    lines = memo.splitlines()
    targets, src_ids = {}, []
    for f in flagged:
        for n, line in enumerate(lines):
            if f["claim"][:40] in re.sub(r"\s+", " ", re.sub(r"[*_`#>|]+", " ", line)):
                targets.setdefault(n, []).append(f)
                src_ids += _candidates(f["claim"], f["cites"], seen)
                break
    if not targets:
        return memo, {"in": 0, "out": 0}
    from evals.judge import is_forward_looking
    flagged_txt = "\n\n".join(
        f"line {n}{' (SCENARIO)' if any(is_forward_looking(f.get('section', '')) for f in fs) else ''}: {lines[n]}\n"
        f"  problem(s): " + " | ".join(f"{f['verdict']}: {f['reason']}" for f in fs)
        for n, fs in sorted(targets.items()))
    sources_txt = "\n\n".join(f"[{cid}]\n{seen[cid][:2000]}" for cid in dict.fromkeys(src_ids) if cid in seen)
    resp = client.messages.create(model=model, max_tokens=3000, messages=[{"role": "user", "content":
        REVISE_PROMPT.format(flagged=flagged_txt, sources=sources_txt)}])
    usage = {"in": resp.usage.input_tokens, "out": resp.usage.output_tokens}
    fixes = _parse_list("".join(b.text for b in resp.content if b.type == "text"))
    changed = 0
    for fx in fixes:
        if isinstance(fx, dict) and isinstance(fx.get("line"), int) and fx["line"] in targets and isinstance(fx.get("new"), str):
            lines[fx["line"]] = fx["new"]
            changed += 1
    usage["lines_changed"] = changed
    return "\n".join(l for l in lines if l is not None), usage
