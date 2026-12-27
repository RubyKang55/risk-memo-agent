"""Show what the v3 verifier flagged and changed in a memo.

    python -m agent.show_changes JPM          # latest v3 trace for JPM
    python -m agent.show_changes traces/JPM-v3-....jsonl
"""
import difflib
import json
import sys
from pathlib import Path

from config import TRACES


def main(arg: str):
    path = Path(arg) if arg.endswith(".jsonl") else sorted(TRACES.glob(f"{arg.upper()}-v3-*.jsonl"))[-1]
    rows = [json.loads(l) for l in path.open(encoding="utf-8")]
    get = lambda kind: next((r for r in reversed(rows) if r["kind"] == kind), None)
    draft, ver, rev, final = get("draft"), get("verify"), get("revise"), get("final")
    print(f"{path.name}\n")
    if not ver:
        print("No verifier step in this trace (not a v3 run?).")
        return
    print(f"Verifier checked {ver['claims']} claims, flagged {ver['flagged']}.")
    for r in ver["results"]:
        if r["verdict"] != "supported":
            print(f"  [{r['verdict']}] {r['claim'][:100]}\n      cited {r['cites']}\n      -> {r['reason'][:160]}")
    if not rev:
        print("\nNo revision needed.")
        print_cost(final["total_usage"], ver, None)
        return
    print("\nChanges from draft to final memo (- removed, + added):")
    for line in difflib.unified_diff(draft["memo"].splitlines(), final["memo"].splitlines(), lineterm="", n=0):
        if line.startswith(("---", "+++", "@@")):
            continue
        print("  " + line[:220])
    print_cost(final["total_usage"], ver, rev)


def print_cost(u, ver, rev):
    total_in = u["input_tokens"] + u.get("cache_write_tokens", 0) + u.get("cache_read_tokens", 0)
    print(f"\nTokens for the whole run: {total_in / 1000:.1f}K in "
          f"(uncached {u['input_tokens'] / 1000:.1f}K, cache write {u.get('cache_write_tokens', 0) / 1000:.1f}K, "
          f"cache read {u.get('cache_read_tokens', 0) / 1000:.1f}K), {u['output_tokens'] / 1000:.1f}K out")
    if "input_cost_units" in u:
        print(f"Input cost = {u['input_cost_units'] / 1000:.1f}K normal-token equivalents "
              f"(cache reads are billed at a small fraction of normal input)")
    print(f"Verifier {ver['usage']['in'] / 1000:.1f}K in" + (f", revision {rev['usage']['in'] / 1000:.1f}K in" if rev else ""))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "JPM")
