"""Compare agent versions on the same companies: claim accuracy (judge) + cost + speed.

    python -m evals.compare_versions                  # uses judge j2 results
    python -m evals.compare_versions --judge j1

Needs the per-claim results first, e.g.:
    python -m evals.judge --latest v1      (j2 is the default judge)
    python -m evals.judge --latest v2
    python -m evals.judge --latest v3

Writes evals/results/version_comparison.md
"""
import argparse
import json
from collections import Counter

from config import CACHE_READ_X, CACHE_WRITE_X, EVALS
from evals.judge import extract_claims, latest_traces, memo_from_trace

RESULTS = EVALS / "results"
VERSIONS = ["v1", "v2", "v3"]


def memo_stats(path):
    rows = [json.loads(l) for l in path.open(encoding="utf-8")]
    final = [r for r in rows if r["kind"] == "final"][-1]
    u = final["total_usage"]
    cost = (u.get("input_tokens", 0) + CACHE_WRITE_X * u.get("cache_write_tokens", 0)
            + CACHE_READ_X * u.get("cache_read_tokens", 0))
    ver = next((r for r in rows if r["kind"] == "verify"), None)
    rev = next((r for r in rows if r["kind"] == "revise"), None)
    _, uncited = extract_claims(final["memo"])
    return {"cost_units": cost, "out": u.get("output_tokens", 0), "seconds": final["t"],
            "tool_calls": sum(r["kind"] == "tool_call" for r in rows), "uncited": len(uncited),
            "cut_off": any(r["kind"] == "warning" for r in rows)
                       or [r for r in rows if r["kind"] == "model"][-1].get("stop_reason") == "max_tokens",
            "verifier_flagged": ver["flagged"] if ver else None,
            "lines_changed": rev.get("lines_changed") if rev else (0 if ver else None)}


def claim_stats(path, judge):
    suffix = "" if judge == "j1" else f".{judge}"
    f = RESULTS / f"claims-{path.stem}{suffix}.jsonl"
    if not f.exists():
        return None
    return Counter(json.loads(l)["verdict"] for l in f.open(encoding="utf-8"))


def table(tickers, versions, traces, judge):
    lines = [f"| Measure | " + " | ".join(versions) + " |", "|---" * (len(versions) + 1) + "|"]
    agg = {}
    for v in versions:
        c, m, missing = Counter(), [], []
        for t in tickers:
            p = traces[v][t]
            cs = claim_stats(p, judge)
            if cs is None:
                missing.append(t)
            else:
                c.update(cs)
            m.append(memo_stats(p))
        judged = sum(c[k] for k in ("supported", "partially_supported", "unsupported"))
        pct = lambda k: f"{100 * c[k] / judged:.1f}%" if judged else "n/a"
        avg = lambda k: sum(x[k] for x in m) / len(m)
        agg[v] = {"claims": str(judged), "supported": pct("supported"), "partially": pct("partially_supported"),
                  "unsupported": f"{pct('unsupported')} ({c['unsupported']})",
                  "uncited": str(sum(x["uncited"] for x in m)),
                  "bad_ids": str(c["unresolved"]),
                  "cost": f"{avg('cost_units') / 1000:.1f}K", "out": f"{avg('out') / 1000:.1f}K",
                  "sec": f"{avg('seconds'):.0f} s", "calls": f"{avg('tool_calls'):.1f}",
                  "cut": str(sum(x["cut_off"] for x in m)),
                  "missing": ", ".join(missing)}
    rows = [("Claims judged", "claims"), ("Supported", "supported"), ("Partially supported", "partially"),
            ("Unsupported", "unsupported"), ("Numbers without a citation", "uncited"),
            ("Claims citing an id that doesn't exist (e.g. \"[same source]\")", "bad_ids"),
            ("Avg input cost per memo (normal-token equivalents)", "cost"), ("Avg output tokens per memo", "out"),
            ("Avg time per memo", "sec"), ("Avg tool calls per memo", "calls"), ("Memos cut off (output limit)", "cut")]
    for label, k in rows:
        lines.append(f"| {label} | " + " | ".join(agg[v][k] for v in versions) + " |")
    notes = [f"{v}: no {judge} judge results for {agg[v]['missing']}" for v in versions if agg[v]["missing"]]
    return "\n".join(lines), notes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--judge", default="j2")
    a = ap.parse_args()
    traces = {v: {} for v in VERSIONS}
    for v in VERSIONS:
        for p in latest_traces(v):
            traces[v][memo_from_trace(p)[1]["ticker"]] = p
    out = [f"# Agent versions compared (judge {a.judge})\n",
           "Latest memo per company and version. Cost counts cached input at its discounted rate "
           f"(cache write {CACHE_WRITE_X}x, cache read {CACHE_READ_X}x of normal input). "
           "v1 and v2 runs had no caching; v3 uses prompt caching.\n"]
    for versions in (VERSIONS, ["v2", "v3"]):
        common = sorted(set.intersection(*(set(traces[v]) for v in versions)))
        if not common:
            continue
        t, notes = table(common, versions, traces, a.judge)
        out += [f"## {' vs '.join(versions)} on {len(common)} companies ({', '.join(common)})\n", t, ""]
        out += [f"- Note: {n}" for n in notes] + [""]
    text = "\n".join(out)
    (RESULTS / "version_comparison.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
