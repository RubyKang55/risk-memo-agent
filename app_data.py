"""Data loading for app.py (no Streamlit here, so it can be tested on its own)."""
import difflib
import json
from pathlib import Path

from config import CACHE_READ_X, CACHE_WRITE_X, DISPLAY_NAMES, EVALS, TRACES

RESULTS = EVALS / "results"
VERSIONS = ["v3", "v2", "v1"]
VERSION_NOTES = {
    "v1": "Week 2 baseline prompt",
    "v2": "data fixes + search by section + revised prompt",
    "v3": "v2 + verifier that checks every claim and fixes flagged lines",
}


def latest_traces() -> dict:
    """{(ticker, version): Path} for the most recent finished memo of each."""
    out = {}
    for p in sorted(TRACES.glob("*.jsonl")):          # names sort by time within a ticker/version
        try:
            first = json.loads(p.open(encoding="utf-8").readline())
        except (json.JSONDecodeError, OSError):
            continue
        rows = load_rows(p)
        if any(r["kind"] == "final" for r in rows):
            out[(first.get("ticker", p.name.split("-")[0]).upper(), first.get("prompt", "v1"))] = p
    return out


def load_rows(path: Path) -> list[dict]:
    rows = []
    for line in path.open(encoding="utf-8"):
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return rows


def cost_units(u: dict) -> float:
    return (u.get("input_tokens", 0) + CACHE_WRITE_X * u.get("cache_write_tokens", 0)
            + CACHE_READ_X * u.get("cache_read_tokens", 0))


def memo_view(path: Path) -> dict:
    rows = load_rows(path)
    final = [r for r in rows if r["kind"] == "final"][-1]
    draft = next((r for r in rows if r["kind"] == "draft"), None)
    ver = next((r for r in rows if r["kind"] == "verify"), None)
    rev = next((r for r in rows if r["kind"] == "revise"), None)
    u = final["total_usage"]
    steps = []
    for r in rows:
        if r["kind"] == "tool_call":
            inp = r.get("input", {})
            detail = inp.get("query") or inp.get("ticker") or inp.get("company_name") or ""
            if inp.get("section"):
                detail += f"  (section: {inp['section']})"
            steps.append({"time (s)": r["t"], "step": f"tool: {r['name']}", "detail": detail})
        elif r["kind"] == "model":
            us = r.get("usage", {})
            steps.append({"time (s)": r["t"], "step": f"model call {r.get('step', '')}",
                          "detail": f"{us.get('in', 0) + us.get('cache_write', 0) + us.get('cache_read', 0):,} in "
                                    f"/ {us.get('out', 0):,} out tokens"
                                    + (f" ({us.get('cache_read', 0):,} read from cache)" if us.get("cache_read") else "")
                                    + f"  -> {r.get('stop_reason')}"})
        elif r["kind"] == "verify":
            steps.append({"time (s)": r["t"], "step": "verifier",
                          "detail": f"checked {r['claims']} claims, flagged {r['flagged']}"})
        elif r["kind"] == "revise":
            steps.append({"time (s)": r["t"], "step": "revision",
                          "detail": f"changed {r.get('lines_changed', '?')} line(s)"})
        elif r["kind"] in ("warning", "normalize_citations"):
            steps.append({"time (s)": r["t"], "step": r["kind"], "detail": str(r.get("message") or r.get("fixed"))})
    changes = []
    if draft and draft["memo"] != final["memo"]:
        changes = [l for l in difflib.unified_diff(draft["memo"].splitlines(), final["memo"].splitlines(), lineterm="", n=0)
                   if not l.startswith(("---", "+++", "@@"))]
    tool_results = [{"tool": r["name"], "result": r.get("full") or r.get("preview", "")}
                    for r in rows if r["kind"] == "tool_result"]
    return {
        "memo": final["memo"], "seconds": final["t"], "model": rows[0].get("model"),
        "prompt": rows[0].get("prompt", "v1"), "trace": path.name,
        "input_cost_units": cost_units(u), "output_tokens": u.get("output_tokens", 0),
        "cache_read": u.get("cache_read_tokens", 0), "tool_calls": sum(r["kind"] == "tool_call" for r in rows),
        "steps": steps, "tool_results": tool_results,
        "verifier": [x for x in (ver or {}).get("results", []) if x["verdict"] != "supported"] if ver else None,
        "changes": changes,
        "cut_off": any(r["kind"] == "warning" for r in rows)
                   or [r for r in rows if r["kind"] == "model"][-1].get("stop_reason") == "max_tokens",
    }


def claim_checks(path: Path, judge: str = "j2") -> list[dict] | None:
    f = RESULTS / f"claims-{path.stem}{'' if judge == 'j1' else '.' + judge}.jsonl"
    if not f.exists():
        return None
    return [json.loads(l) for l in f.open(encoding="utf-8")]


def _json(name):
    f = RESULTS / name
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def dashboard() -> dict:
    return {
        "qa_tools": _json("tools-n100-seed1.summary.json"),
        "qa_closed": _json("closed-n100-seed1.summary.json"),
        "traps_tools": _json("traps-tools.summary.json"),
        "traps_closed": _json("traps-closed.summary.json"),
        "agree_dev": _json("human_agreement_dev_j1.json"),
        "agree_holdout_j1": _json("human_agreement_holdout_j1.json"),
        "agree_holdout_j2": _json("human_agreement_holdout_j2.json"),
        "by_section": _json("human_agreement_by_section.json"),
        "versions_md": (RESULTS / "version_comparison.md").read_text(encoding="utf-8")
        if (RESULTS / "version_comparison.md").exists() else None,
    }


def company_label(t: str) -> str:
    return f"{DISPLAY_NAMES.get(t, t)} ({t})"


# ======================= visual layer (Tier 1 + 2) =======================
import csv
import html
import re

from charts import STATUS, VERDICT_COLOR

VERDICT_LABEL = {"supported": "supported", "partially_supported": "partially supported",
                 "unsupported": "unsupported", "unresolved": "citation not found", "judge_error": "judge error"}
VERDICT_ICON = {"supported": "✅", "partially supported": "🟡", "unsupported": "❌",
                "citation not found": "⚠️", "judge error": "⚠️"}


def risk_rating(memo: str) -> str | None:
    m = re.search(r"rating (?:it )?\**(Low|Medium|High)\b", memo) or re.search(r"Overall risk:?\**:?\s*\**\s*(Low|Medium|High)", memo)
    return m.group(1) if m else None


def trace_sources(path: Path) -> dict:
    """Citation id -> text the agent retrieved in this run (only traces that saved full tool output)."""
    from agent.verify import seen_sources
    seen = {}
    for r in load_rows(path):
        if r["kind"] == "tool_result" and r.get("full"):
            try:
                seen.update(seen_sources(r["name"], json.loads(r["full"])))
            except json.JSONDecodeError:
                pass
    return seen


def memo_html(memo: str, checks: list[dict] | None, sources: dict) -> tuple[str, list[dict]]:
    """Markdown+HTML for the memo: citations become numbered chips (hover shows the source id),
    claims are underlined in their judge verdict's color (hover shows the verdict and reason).
    Returns (markdown, footnotes [{n, id, text}])."""
    from evals.judge import _CITE_GROUP, _MD, split_ids
    verdicts = {}
    for c in checks or []:
        verdicts[c["claim"]] = (VERDICT_LABEL.get(c["verdict"], c["verdict"]), c.get("reason", ""))
    numbers, notes = {}, []

    def chip(group: str) -> str:
        ns = []
        for cid in split_ids(group):
            if cid not in numbers:
                numbers[cid] = len(numbers) + 1
                notes.append({"n": numbers[cid], "id": cid, "text": sources.get(cid)})
            ns.append(numbers[cid])
        tip = html.escape("; ".join(f"[{n}] {notes[n - 1]['id']}" for n in ns), quote=True)
        return (f'<sup title="{tip}" style="color:#9c9c9c;font-size:0.72em;cursor:help;white-space:nowrap">'
                f'[{",".join(map(str, ns))}]</sup>')

    out = []
    lines = memo.splitlines()
    if lines and lines[0].startswith("# "):            # the page already shows the company name
        lines = lines[1:]
    for line in lines:
        indent = line[:len(line) - len(line.lstrip())]
        raw = line.strip()
        if raw.startswith("#"):
            out.append(indent + "#### " + raw.lstrip("#").strip())   # smaller memo headings
            continue
        if not raw:
            out.append("")
            continue
        parts = _CITE_GROUP.split(raw)
        if raw.startswith("|"):                       # tables: chips only
            out.append(indent + "".join(chip(p) if i % 2 else p.replace("$", r"\$") for i, p in enumerate(parts)))
            continue
        pieces = []
        for i in range(0, len(parts) - 1, 2):
            seg, group = parts[i], parts[i + 1]
            lead = ""
            if i == 0:
                m = re.match(r"^((?:[-*+]|\d+\.)\s+)", seg)
                if m:
                    lead, seg = m.group(1), seg[m.end():]
            key = re.sub(r"\s+", " ", _MD.sub(" ", parts[i]).strip(" -:;,.\t"))
            v = verdicts.get(key)
            body = seg.replace("$", r"\$")
            if v:
                color = VERDICT_COLOR.get(v[0], STATUS["serious"])
                tip = html.escape(f"{VERDICT_ICON.get(v[0], '')} {v[0]}" + (f": {v[1]}" if v[1] and v[0] != "supported" else ""), quote=True)
                if v[0] == "supported":     # quiet: faint dotted line, the reason is on hover
                    style = (f"text-decoration:underline dotted;text-decoration-color:{color}80;"
                             "text-decoration-thickness:1px;text-underline-offset:5px")
                else:                         # problems stand out: tinted background + solid line
                    style = (f"background:{color}26;border-radius:3px;padding:0 2px;text-decoration:underline;"
                             f"text-decoration-color:{color};text-decoration-thickness:2px;text-underline-offset:4px")
                body = f'<span title="{tip}" style="{style}">{body}</span>'
            pieces.append(lead + body + chip(group))
        pieces.append(parts[-1].replace("$", r"\$"))
        out.append(indent + "".join(pieces))
    return "\n".join(out), notes


def financials(ticker: str, path: Path) -> dict | None:
    """get_financials output as the agent saw it (from a trace), else from local data."""
    for p in [path] + sorted(TRACES.glob(f"{ticker}-*.jsonl"), reverse=True):
        for r in load_rows(p):
            if r["kind"] == "tool_result" and r.get("name") == "get_financials" and r.get("full"):
                try:
                    return json.loads(r["full"])
                except json.JSONDecodeError:
                    pass
    try:
        from agent.tools import get_financials
        fin = get_financials(ticker)
        return None if "error" in fin else fin
    except Exception:
        return None


def money_rows(fin: dict, field: str) -> list[dict]:
    rows = [{"year": f"FY{y['period_end'][:4]}", "value_b": round(y[field] / 1e9, 2)}
            for y in reversed(fin.get("years", [])) if y.get(field) is not None]
    return rows


RATIO_TILES = [  # field, label, format, higher_is_better
    ("current_ratio", "Current ratio", "{:.2f}", True),
    ("debt_to_equity", "Debt to equity", "{:.2f}", False),
    ("interest_coverage", "Interest coverage", "{:.1f}x", True),
    ("net_margin", "Net margin", "pct", True),
    ("free_cash_flow", "Free cash flow", "money", True),
    ("revenue_growth", "Revenue growth", "pct", True),
]


def ratio_tiles(fin: dict) -> list[dict]:
    ys = fin.get("years", [])
    if not ys:
        return []
    cur, prev = ys[0]["ratios"], (ys[1]["ratios"] if len(ys) > 1 else {})
    out = []
    for field, label, fmt, up_good in RATIO_TILES:
        v, p = cur.get(field), prev.get(field)
        if v is None:
            continue
        show = (lambda x: f"{100 * x:.1f}%") if fmt == "pct" else (lambda x: f"${x / 1e9:,.1f}B") if fmt == "money" else fmt.format
        delta = None
        if p is not None:
            d = v - p
            delta = (f"{100 * d:+.1f} pts" if fmt == "pct" else f"{d / 1e9:+,.1f}B" if fmt == "money"
                     else ("{:+.2f}" if "2f" in fmt else "{:+.1f}x").format(d))
        out.append({"label": label, "value": show(v), "delta": delta,
                    "delta_color": "normal" if up_good else "inverse"})
    return out


def bank_measures(memo: str) -> list[dict]:
    """CET1 and LCR vs their minimums, read from the memo's own (cited) lines.
    Numbers are read only AFTER the measure's name: an earlier draft of this function took the
    first % in the line and showed JPM's net margin (31.3%) as its CET1 ratio."""
    out = []
    pct = r"(\d+(?:\.\d+)?)%"
    for line in memo.splitlines():
        low = line.lower()
        i = low.find("cet1")
        if i >= 0 and not any(o["name"].startswith("CET1") for o in out):
            seg = line[i:]
            # "14.6% (Standardized)" or "Standardized CET1 ratio was 14.6%" or "Standardized 14.6%"; else first % after CET1
            v = (re.search(pct + r"\s*\(standardized", seg, re.I)
                 or re.search(r"standardized(?:\s+cet1)?(?:\s+ratio)?(?:\s+(?:was|of|is))?:?\s*" + pct, seg, re.I)
                 or re.search(pct, seg))
            req = re.search(pct + r"\s*requirement|requirement (?:is|of)\s*" + pct, seg)
            if v and req:
                out.append({"name": "CET1 ratio (Standardized)", "value": float(v.group(1)),
                            "limit": float(req.group(1) or req.group(2)), "limit_label": "requirement"})
        m = re.search(r"\blcr\b", low)
        if m and not any(o["name"].startswith("LCR") for o in out):
            seg = line[m.start():]
            vals = [float(x) for x in re.findall(pct, seg) if float(x) != 100]
            if vals and "100%" in seg:
                out.append({"name": "LCR (average)", "value": vals[0], "limit": 100.0, "limit_label": "minimum"})
    return out


def section_name(s: str) -> str:
    return "Overall rating" if not s or s == "(top)" or s.lower().endswith("risk memo") else s


def verdict_section_rows(checks: list[dict]) -> list[dict]:
    from collections import Counter
    c = Counter((section_name(x.get("section")), VERDICT_LABEL.get(x["verdict"], x["verdict"])) for x in checks)
    sections = list(dict.fromkeys(section_name(x.get("section")) for x in checks))
    return [{"section": s, "verdict": v, "count": n} for s in sections for (s2, v), n in c.items() if s2 == s
            and v in ("supported", "partially supported", "unsupported", "citation not found")]


def timeline_rows(path: Path) -> list[dict]:
    rows, out, prev, i = load_rows(path), [], 0.0, 0
    pending = {}
    for r in rows:
        t = r.get("t", prev)
        if r["kind"] == "model":
            i += 1
            out.append({"i": i, "label": f"{i:02d} model call", "kind": "model call", "start": prev, "end": max(t, prev + 0.3),
                        "detail": f"{r.get('stop_reason')}"})
        elif r["kind"] == "tool_call":
            pending = {"start": t, "name": r["name"], "detail": json.dumps(r.get("input", {}))[:120]}
        elif r["kind"] == "tool_result" and pending:
            i += 1
            out.append({"i": i, "label": f"{i:02d} {pending['name']}", "kind": "tool", "start": pending["start"],
                        "end": max(t, pending["start"] + 0.3), "detail": pending["detail"]})
            pending = {}
        elif r["kind"] in ("verify", "revise"):
            i += 1
            out.append({"i": i, "label": f"{i:02d} {'verifier check' if r['kind'] == 'verify' else 'revision'}",
                        "kind": "verifier", "start": prev, "end": max(t, prev + 0.3),
                        "detail": (f"checked {r['claims']}, flagged {r['flagged']}" if r["kind"] == "verify"
                                   else f"changed {r.get('lines_changed', '?')} line(s)")})
        prev = t
    return out


def token_rows(path: Path) -> list[dict]:
    out, n = [], 0
    for r in load_rows(path):
        if r["kind"] in ("model", "verify", "revise"):
            u = r.get("usage", {})
            if r["kind"] == "model":
                n += 1
                name = f"model call {n}"
            else:
                name = "verifier" if r["kind"] == "verify" else "revision"
            out += [{"call": name, "type": "uncached", "tokens": u.get("in", 0)},
                    {"call": name, "type": "cache write", "tokens": u.get("cache_write", 0)},
                    {"call": name, "type": "cache read", "tokens": u.get("cache_read", 0)}]
    return out


def diff_pairs(draft: str, final: str) -> list[dict]:
    a, b = draft.splitlines(), final.splitlines()
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op != "equal":
            out.append({"before": "\n".join(a[i1:i2]), "after": "\n".join(b[j1:j2])})
    return out


def draft_and_final(path: Path):
    rows = load_rows(path)
    d = next((r["memo"] for r in rows if r["kind"] == "draft"), None)
    f = [r for r in rows if r["kind"] == "final"][-1]["memo"]
    return d, f


# ---------- results page data ----------

def version_points(versions=("v1", "v2", "v3")) -> tuple[list[dict], list[str]]:
    from evals.compare_versions import claim_stats, memo_stats
    tr = latest_traces()
    common = sorted(set.intersection(*({t for (t, v) in tr if v == ver} for ver in versions)))
    out = []
    for ver in versions:
        sup = judged = 0
        costs = []
        for t in common:
            p = tr[(t, ver)]
            c = claim_stats(p, "j2")
            if c:
                sup += c["supported"]
                judged += sum(c[k] for k in ("supported", "partially_supported", "unsupported"))
            costs.append(memo_stats(p)["cost_units"])
        if judged:
            out.append({"version": ver, "label": ver, "note": VERSION_NOTES[ver], "supported": round(100 * sup / judged, 1),
                        "cost_k": round(sum(costs) / len(costs) / 1000, 1), "claims": judged})
    return out, common


def qa_share_rows(d: dict) -> list[dict]:
    rows = []
    for row, s in (("With tools", d.get("qa_tools")), ("Memory only", d.get("qa_closed"))):
        if not s:
            continue
        n = s["n_number"]
        for part, key in (("correct", "number_accuracy_%"), ("wrong number", "number_wrong_%"), ("said it didn't know", "number_no_answer_%")):
            rows.append({"row": row, "part": part, "pct": s[key] or 0, "n": round((s[key] or 0) * n / 100)})
    return rows


def memory_metric_rows(d: dict) -> list[dict]:
    s = d.get("qa_closed") or {}
    nice = {"cash": "Cash", "current_assets": "Current assets", "current_liabilities": "Current liabilities",
            "equity": "Equity", "interest_expense": "Interest expense", "long_term_debt": "Long-term debt",
            "net_income": "Net income", "operating_cash_flow": "Operating cash flow",
            "operating_income": "Operating income", "revenue": "Revenue", "total_assets": "Total assets",
            "total_liabilities": "Total liabilities"}
    out = []
    for k, v in (s.get("accuracy_by_metric_%") or {}).items():
        m = re.match(r"([\d.]+) \(n=(\d+)\)", v)
        if m:
            out.append({"label": nice.get(k, k), "value": float(m.group(1)), "n": int(m.group(2))})
    return out


def confusion_dev() -> tuple[list[dict], int]:
    sheet, key_f = EVALS / "human_grades.csv", RESULTS / "human_grades_key.json"
    if not (sheet.exists() and key_f.exists()):
        return [], 0
    key = json.loads(key_f.read_text(encoding="utf-8"))
    name = {"S": "supported", "P": "partially", "U": "unsupported"}
    code = {"supported": "S", "partially_supported": "P", "unsupported": "U"}
    from collections import Counter
    c = Counter()
    with sheet.open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            g = (r.get("your_grade (S/P/U)") or "").strip().upper()[:1]
            if g in name and r["id"] in key:
                c[(name[g], name[code[key[r["id"]]["judge"]]])] += 1
    rows = [{"you": y, "judge": j, "count": c[(y, j)]} for y in name.values() for j in name.values()]
    return rows, max([r["count"] for r in rows] or [1])


def agreement_rows(d: dict) -> list[dict]:
    rows = []
    sec = d.get("by_section")
    if sec:
        rows += [{"claims": "Factual claims", "sample": "first 50 (judge v1)", "pct": sec["factual"]["agreement_%"], "n": sec["factual"]["n"]},
                 {"claims": "Scenario bullets", "sample": "first 50 (judge v1)", "pct": sec["forward_looking"]["agreement_%"], "n": sec["forward_looking"]["n"]}]
    for key, label in (("agree_holdout_j1", "held-out 20 (judge v1)"), ("agree_holdout_j2", "held-out 20 (judge v2)")):
        h = d.get(key)
        if h:
            rows += [{"claims": "Factual claims", "sample": label, "pct": h["factual"]["agreement_%"], "n": h["factual"]["n"]},
                     {"claims": "Scenario bullets", "sample": label, "pct": h["scenario"]["agreement_%"], "n": h["scenario"]["n"]}]
    return rows


RATIO_FORMAT = {"current_ratio": ("Current ratio", "{:.2f}"), "debt_to_equity": ("Debt to equity", "{:.2f}"),
                "liabilities_to_assets": ("Liabilities / assets", "pct"), "interest_coverage": ("Interest coverage", "{:.1f}x"),
                "net_margin": ("Net margin", "pct"), "free_cash_flow": ("Free cash flow", "money"),
                "revenue_growth": ("Revenue growth", "pct")}


def _money(val):
    return f"${val / 1e9:,.2f}B" if abs(val) >= 1e6 else f"{val:,}"


def xbrl_table(text: str):
    """An XBRL source passage ('... fiscal year ending ...: {json}') as readable rows, else None.
    Rows: {item, value, header?}. Ratios become their own short section; bookkeeping fields are dropped."""
    i = text.find("{")
    if i < 0 or "XBRL" not in text[:i]:
        return None
    try:
        data = json.loads(text[i:])
    except ValueError:
        return None
    rows, notes = [], []
    for k, val in data.items():
        if k in ("ratios", "source_accession", "accession"):
            continue
        if k == "derived":
            if val:
                notes.append("computed: " + ", ".join(str(x).replace("_", " ") for x in val))
            continue
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            shown = _money(val)
        elif val is None:
            shown = "not reported"
        else:
            shown = str(val)
        rows.append({"item": k.replace("_", " ").capitalize(), "value": shown})
    ratios = data.get("ratios") or {}
    if isinstance(ratios, dict) and ratios:
        rows.append({"item": "Ratios", "value": "", "header": True})
        for k, (label, fmt) in RATIO_FORMAT.items():
            if k not in ratios:
                continue
            val = ratios[k]
            if val is None:
                shown = "n/a"
            elif fmt == "pct":
                shown = f"{val * 100:.1f}%"
            elif fmt == "money":
                shown = _money(val)
            else:
                shown = fmt.format(val)
            if k == "interest_coverage" and ratios.get("interest_coverage_basis") and val is not None \
                    and "pre-tax" in str(ratios["interest_coverage_basis"]):
                shown += "*"
                notes.append("*coverage = (pre-tax income + interest) / interest")
            rows.append({"item": label, "value": shown})
    for n in notes:
        rows.append({"item": n, "value": "", "note": True})
    return rows or None
