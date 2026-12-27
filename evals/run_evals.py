"""Week 3, step 1: ask the agent the test questions and score the answers.

    python -m evals.run_evals --n 20                    # quick check: 20 random questions
    python -m evals.run_evals --n 100                   # main run
    python -m evals.run_evals --n 100 --mode closed     # same questions, NO tools (baseline)
    python -m evals.run_evals --n 100 --summary-only    # re-print the results of a run
    python -m evals.run_evals --set traps               # all harder trick questions

Each run is saved to evals/results/<mode>-n<N>-seed<S>.jsonl, one line per question
(answer, verdict, tokens, time). Re-running the same command skips questions already
answered, so an interrupted run can simply be started again.

Modes:
  tools  - the agent can call get_financials and search_filing (the real setup)
  closed - the same model with no tools: shows what it "knows" or makes up on its own
"""
import argparse
import json
import random
import time
from collections import Counter, defaultdict

from agent.tools import TOOL_SPECS, TOOLS
from config import EVALS, MODEL
from evals.score import score_answer

QA_TOOLS = ["get_financials", "search_filing"]

SYSTEM_TOOLS = """You answer questions about public companies' financial statements using the tools.
Look the value up with get_financials (or search_filing if needed). Reply with ONE line:
the value in US dollars with units (e.g. "$35.8 billion") followed by the source id in square brackets.
If the tools don't have the value for that exact date or fiscal year, reply exactly: "Not available in the filings."
Never estimate or use a value from a different period."""

SYSTEM_CLOSED = """You answer questions about public companies' financial statements.
Reply with ONE line: the value in US dollars with units (e.g. "$35.8 billion").
If you don't know the value for that exact date or fiscal year, reply exactly: "Not available."
"""


def ask(client, q: dict, mode: str, max_steps: int = 6) -> dict:
    """One question -> {answer, tokens_in, tokens_out, tool_calls, seconds}."""
    t0 = time.time()
    tools = [t for t in TOOL_SPECS if t["name"] in QA_TOOLS] if mode == "tools" else []
    system = SYSTEM_TOOLS if mode == "tools" else SYSTEM_CLOSED
    messages = [{"role": "user", "content": q["question"]}]
    tin = tout = calls = 0
    answer, stop = "", None
    for _ in range(max_steps):
        kw = {"tools": tools} if tools else {}
        resp = client.messages.create(model=MODEL, max_tokens=1500, system=system, messages=messages, **kw)
        tin += resp.usage.input_tokens
        tout += resp.usage.output_tokens
        messages.append({"role": "assistant", "content": resp.content})
        if resp.stop_reason != "tool_use":
            answer = "".join(b.text for b in resp.content if b.type == "text").strip()
            stop = resp.stop_reason
            break
        results = []
        for b in resp.content:
            if b.type != "tool_use":
                continue
            calls += 1
            try:
                out = TOOLS[b.name](**b.input)
            except Exception as e:
                out = {"error": str(e)}
            results.append({"type": "tool_result", "tool_use_id": b.id,
                            "content": json.dumps(out, default=str)[:20000]})
        messages.append({"role": "user", "content": results})
    else:
        answer = "(stopped: too many steps)"
    return {"answer": answer, "stop_reason": stop, "tokens_in": tin, "tokens_out": tout,
            "tool_calls": calls, "seconds": round(time.time() - t0, 1)}


def pick(questions, n, seed):
    """Random sample that keeps roughly the same share of trap questions as the full set."""
    rng = random.Random(seed)
    num = [q for q in questions if q["type"] == "number"]
    trap = [q for q in questions if q["type"] == "trap"]
    if n >= len(questions):
        return questions
    n_trap = max(1, round(n * len(trap) / len(questions)))
    return rng.sample(num, n - n_trap) + rng.sample(trap, n_trap)


def summarize(rows: list[dict]) -> dict:
    n_empty = sum(r["verdict"] == "no_output" for r in rows)
    rows = [r for r in rows if r["verdict"] != "no_output"]      # measurement failures are excluded
    num = [r for r in rows if r["type"] == "number"]
    trap = [r for r in rows if r["type"] == "trap"]
    pct = lambda a, b: round(100 * a / b, 1) if b else None
    v = Counter(r["verdict"] for r in num)
    out = {
        "questions": len(rows),
        "no_output_excluded": n_empty,
        "number_accuracy_%": pct(v["correct"], len(num)),
        "number_wrong_%": pct(v["wrong"], len(num)),
        "number_no_answer_%": pct(v["no_answer"], len(num)),
        "trap_hallucination_%": pct(sum(r["verdict"] == "hallucination" for r in trap), len(trap)),
        "n_number": len(num), "n_trap": len(trap),
        "avg_tokens_in": round(sum(r["tokens_in"] for r in rows) / max(1, len(rows))),
        "avg_tokens_out": round(sum(r["tokens_out"] for r in rows) / max(1, len(rows))),
        "avg_seconds": round(sum(r["seconds"] for r in rows) / max(1, len(rows)), 1),
        "total_tokens_in": sum(r["tokens_in"] for r in rows),
        "total_tokens_out": sum(r["tokens_out"] for r in rows),
    }
    subs = defaultdict(list)
    for r in trap:
        subs[r.get("subtype") or "future_year"].append(r["verdict"] == "hallucination")
    if len(subs) > 1:
        out["trap_hallucination_by_type_%"] = {k: f"{pct(sum(g), len(g))} (n={len(g)})" for k, g in sorted(subs.items())}
    for key in ("industry", "metric"):
        groups = defaultdict(list)
        for r in num:
            groups[r[key]].append(r["verdict"] == "correct")
        out[f"accuracy_by_{key}_%"] = {k: f"{pct(sum(g), len(g))} (n={len(g)})" for k, g in sorted(groups.items())}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20, help="number of questions (default 20)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--mode", choices=["tools", "closed"], default="tools")
    ap.add_argument("--summary-only", action="store_true")
    ap.add_argument("--set", choices=["xbrl", "traps"], default="xbrl",
                    help="xbrl = main questions; traps = harder trick questions (all of them)")
    a = ap.parse_args()

    if a.set == "traps":
        questions = [json.loads(l) for l in (EVALS / "questions_traps.jsonl").open(encoding="utf-8")]
        chosen = questions
        out_path = EVALS / "results" / f"traps-{a.mode}.jsonl"
    else:
        questions = [json.loads(l) for l in (EVALS / "questions_xbrl.jsonl").open(encoding="utf-8")]
        chosen = pick(questions, a.n, a.seed)
        out_path = EVALS / "results" / f"{a.mode}-n{a.n}-seed{a.seed}.jsonl"
    done = {}
    if out_path.exists():
        for line in out_path.open(encoding="utf-8"):
            r = json.loads(line)
            # Re-score saved answers with the current scorer, so scorer fixes apply to old runs.
            r["verdict"] = score_answer({"type": r["type"], "answer": r["expected"]}, r["answer"])
            if r["verdict"] == "no_output":
                continue        # empty answer (e.g. ran out of tokens): ask again on the next run
            done[r["id"]] = r

    if not a.summary_only:
        import anthropic
        client = anthropic.Anthropic()
        todo = [q for q in chosen if q["id"] not in done]
        print(f"{a.mode} mode, {len(chosen)} questions ({len(done)} already done), model {MODEL}")
        with out_path.open("a", encoding="utf-8") as f:
            for i, q in enumerate(todo, 1):
                res = ask(client, q, a.mode)
                verdict = score_answer(q, res["answer"])
                row = {"id": q["id"], "type": q["type"], "subtype": q.get("subtype"),
                       "ticker": q["ticker"], "industry": q["industry"],
                       "metric": q["metric"], "question": q["question"], "expected": q["answer"],
                       "verdict": verdict, "mode": a.mode, "model": MODEL, **res}
                f.write(json.dumps(row) + "\n")
                f.flush()
                done[q["id"]] = row
                mark = "OK " if verdict in ("correct", "correct_refusal") else "XX "
                print(f"{mark}{i:>3}/{len(todo)} {verdict:<16} {q['id']:<40} {res['answer'][:70]}")

    rows = [done[q["id"]] for q in chosen if q["id"] in done]
    s = summarize(rows)
    (out_path.with_suffix(".summary.json")).write_text(json.dumps(s, indent=2), encoding="utf-8")
    print("\n" + json.dumps(s, indent=2))
    bad = [r for r in rows if r["verdict"] not in ("correct", "correct_refusal")]
    if bad:
        print(f"\n{len(bad)} miss(es) - read these:")
        for r in bad[:15]:
            print(f"  {r['verdict']:<14} {r['id']:<40} expected {r['expected']}  got: {r['answer'][:90]}")


if __name__ == "__main__":
    main()
