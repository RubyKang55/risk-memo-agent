"""The agent loop, with every step logged.

    python -m agent.agent AAPL              # latest prompt (v2)
    python -m agent.agent AAPL --prompt v1  # baseline prompt, for comparison
    python -m agent.agent AAPL --prompt v3  # v2 + verifier pass (agent/verify.py)

Needs ANTHROPIC_API_KEY in .env. Each run writes traces/<ticker>-<time>.jsonl
(one line per step: model call, tool call, tool result, tokens, time) and
prints the memo. You'll improve the prompt and add a verifier in Weeks 2-4.
"""
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from agent.tools import TOOL_SPECS, TOOLS
from agent.verify import normalize_citations, revise, seen_sources, verify
from config import CACHE_READ_X, CACHE_WRITE_X, MODEL, TRACES, USE_CACHE


def add_usage(total: dict, u) -> dict:
    """Add one API response's token usage to `total`; return this response's numbers."""
    step = {"in": u.input_tokens, "out": u.output_tokens,
            "cache_write": getattr(u, "cache_creation_input_tokens", 0) or 0,
            "cache_read": getattr(u, "cache_read_input_tokens", 0) or 0}
    total["input_tokens"] += step["in"]
    total["output_tokens"] += step["out"]
    total["cache_write_tokens"] = total.get("cache_write_tokens", 0) + step["cache_write"]
    total["cache_read_tokens"] = total.get("cache_read_tokens", 0) + step["cache_read"]
    return step


def input_cost_units(u: dict) -> float:
    """Input cost in 'normal input token' units: cached reads are cheap, cache writes cost a bit more."""
    return (u.get("input_tokens", 0) + CACHE_WRITE_X * u.get("cache_write_tokens", 0)
            + CACHE_READ_X * u.get("cache_read_tokens", 0))

PROMPTS = {"v1": "memo_system.md",   # Week 2 baseline
           "v2": "memo_v2.md",       # after the Week 2 failure review
           "v3": "memo_v2.md"}       # same instructions as v2, plus the verifier pass
VERIFIED = {"v3"}
MAX_MEMO_TOKENS = 8000
DEFAULT_PROMPT = "v2"


def load_prompt(version: str) -> str:
    return (Path(__file__).parent / "prompts" / PROMPTS[version]).read_text(encoding="utf-8")


class Tracer:
    def __init__(self, ticker, prompt):
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.path = TRACES / f"{ticker}-{prompt}-{stamp}.jsonl"
        self.t0 = time.time()

    def log(self, kind, **data):
        row = {"t": round(time.time() - self.t0, 3), "kind": kind, **data}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, default=str) + "\n")


def verify_and_fix(client, memo: str, seen: dict, tr, usage: dict) -> str:
    """v3: check every claim in the draft; re-cite, rewrite or remove the flagged ones."""
    tr.log("draft", memo=memo)
    memo, n_fixed = normalize_citations(memo, seen)
    if n_fixed:
        tr.log("normalize_citations", fixed=n_fixed)
    results, u = verify(client, MODEL, memo, seen)
    usage["input_tokens"] += u["in"]
    usage["output_tokens"] += u["out"]
    flagged = [r for r in results if r["verdict"] in ("partially_supported", "unsupported")]
    tr.log("verify", claims=len(results), flagged=len(flagged), results=results,
           usage={"in": u["in"], "out": u["out"]})
    if not flagged:
        return memo
    fixed, u = revise(client, MODEL, memo, flagged, seen)
    usage["input_tokens"] += u["in"]
    usage["output_tokens"] += u["out"]
    tr.log("revise", flagged=len(flagged), lines_changed=u.get("lines_changed", 0),
           usage={"in": u["in"], "out": u["out"]})
    return fixed     # only the flagged lines are replaced; if the reply can't be parsed, nothing changes


def run(ticker: str, prompt: str = DEFAULT_PROMPT, max_steps: int = 15) -> str:
    import anthropic
    client = anthropic.Anthropic()
    system = load_prompt(prompt)
    tr = Tracer(ticker.upper(), prompt)
    messages = [{"role": "user", "content": f"Write the risk memo for {ticker.upper()}."}]
    tr.log("start", ticker=ticker, model=MODEL, prompt=prompt)
    usage = {"input_tokens": 0, "output_tokens": 0, "cache_write_tokens": 0, "cache_read_tokens": 0}
    seen = {}                      # citation id -> source text the agent retrieved (for the verifier)

    for step in range(max_steps):
        # 4,000 was too low: the v2 JPM memo was cut off mid-sentence (stop_reason "max_tokens").
        # Automatic prompt caching: each step caches the conversation so far, so the next step
        # re-reads the growing history at the cache-read price instead of full price.
        kw = {"extra_body": {"cache_control": {"type": "ephemeral"}}} if USE_CACHE else {}
        resp = client.messages.create(model=MODEL, max_tokens=MAX_MEMO_TOKENS, system=system,
                                      tools=TOOL_SPECS, messages=messages, **kw)
        tr.log("model", step=step, stop_reason=resp.stop_reason, usage=add_usage(usage, resp.usage))
        messages.append({"role": "assistant", "content": resp.content})

        if resp.stop_reason != "tool_use":
            memo = "".join(b.text for b in resp.content if b.type == "text")
            if resp.stop_reason == "max_tokens":
                tr.log("warning", message=f"memo cut off at the {MAX_MEMO_TOKENS}-token output limit")
                print(f"WARNING: the memo was cut off at {MAX_MEMO_TOKENS} output tokens.", file=sys.stderr)
            if prompt in VERIFIED:
                memo = verify_and_fix(client, memo, seen, tr, usage)
            usage["input_cost_units"] = round(input_cost_units(usage))
            tr.log("final", memo=memo, total_usage=usage, cache=USE_CACHE)
            return memo

        results = []
        for b in resp.content:
            if b.type != "tool_use":
                continue
            tr.log("tool_call", name=b.name, input=b.input)
            try:
                out = TOOLS[b.name](**b.input)
            except Exception as e:
                out = {"error": str(e)}
            seen.update(seen_sources(b.name, out))
            full = json.dumps(out, default=str)
            # 'full' lets evals/judge.py check claims against exactly what the agent saw
            tr.log("tool_result", name=b.name, preview=full[:500], full=full[:20000])
            results.append({"type": "tool_result", "tool_use_id": b.id,
                            "content": json.dumps(out, default=str)[:20000]})
        messages.append({"role": "user", "content": results})

    tr.log("stopped", reason="max_steps")
    return "Stopped: too many steps."


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Write a risk memo for one company.")
    ap.add_argument("ticker", nargs="?", default="AAPL")
    ap.add_argument("--prompt", choices=sorted(PROMPTS), default=DEFAULT_PROMPT)
    a = ap.parse_args()
    print(run(a.ticker, a.prompt))
