"""Week 3, step 3: grade claims by hand and measure how often the judge agrees with you.

Dev sheet (the first 50; used to find the judge's weak spot):
    python -m evals.human_grade --make 50
    python -m evals.human_grade --grade
    python -m evals.human_grade --score                     # vs judge instructions j1
    python -m evals.human_grade --score --judge-prompt j2   # vs the revised judge (tuned on this sheet!)

Held-out sheet (20 NEW claims, never used to change the judge = the honest test):
    python -m evals.human_grade --sheet holdout --make 20
    python -m evals.human_grade --sheet holdout --grade
    python -m evals.human_grade --sheet holdout --compare   # j1 vs j2 against your grades

    --grade --redo 39 41   clears and regrades specific rows (old grades are logged)

Dev sampling: every claim the judge (j1) did NOT mark "supported", plus random "supported" ones.
Held-out sampling: 10 random scenario bullets ("What would change this view") + 10 random
factual claims from memos NOT used for the dev sheet (new companies), chosen WITHOUT looking at
judge verdicts. (Drawing from the dev memos doesn't work: the dev sheet already took every claim
the judge flagged there, so only "supported" claims would be left.)

Grades: S = supported, P = partially supported, U = unsupported. Judge only against the sources
shown; opinions, framing and hypothetical scenarios are not facts.
"""
import argparse
import csv
import json
import random
import re
from collections import Counter

from config import EVALS, MODEL
from evals.judge import (JUDGE_PROMPTS, _load_cache, cached_verdict, is_forward_looking, resolve,
                         sources_for)

RESULTS = EVALS / "results"
SHEETS = {"dev": (EVALS / "human_grades.csv", RESULTS / "human_grades_key.json"),
          "holdout": (EVALS / "human_grades_holdout.csv", RESULTS / "human_grades_holdout_key.json")}
SHEET, KEY = SHEETS["dev"]                       # set by main()
CODE = {"supported": "S", "partially_supported": "P", "unsupported": "U"}


def load_claims():
    """All claims judged with j1 (claims-<trace>.jsonl, not the .j2 copies)."""
    rows = []
    for p in sorted(RESULTS.glob("claims-*.jsonl")):
        if re.search(r"\.j\d+\.jsonl$", p.name):
            continue
        for line in p.open(encoding="utf-8"):
            r = json.loads(line)
            if r.get("verdict") in CODE:
                rows.append(r)
    if rows and any("section" not in r for r in rows):
        raise SystemExit("Claim files are from before sections were added. Re-run (free, cached):\n"
                         "  python -m evals.judge --latest v1\n  python -m evals.judge --latest v2")
    return rows


def _write_new_sheet(pick, note):
    key = {}
    with SHEET.open("w", encoding="utf-8-sig", newline="") as f:      # utf-8-sig: Excel reads it correctly
        w = csv.writer(f)
        w.writerow(["id", "memo", "claim", "sources", "your_grade (S/P/U)", "your_note"])
        for i, r in enumerate(pick, 1):
            srcs = []
            for cid in r["cites"]:
                _, text = resolve(cid)
                srcs.append(f"[{cid}]\n{(text or '(not found)')[:2500]}")
            w.writerow([i, f"{r['ticker']} {r['prompt']}", r["claim"], "\n\n".join(srcs), "", ""])
            key[str(i)] = {"judge": r["verdict"], "reason": r["reason"], "memo": f"{r['ticker']} {r['prompt']}",
                           "claim": r["claim"], "cites": r["cites"], "section": r["section"]}
    KEY.write_text(json.dumps(key, indent=1), encoding="utf-8")
    print(f"Wrote {len(pick)} claims to {SHEET}\n  ({note}; judge verdicts hidden)")
    print("Grade them with: python -m evals.human_grade" + (" --sheet holdout" if SHEET != SHEETS["dev"][0] else "")
          + " --grade")


def make(n: int, seed: int = 11):
    rows = load_claims()
    flagged = [r for r in rows if r["verdict"] != "supported"]
    ok = [r for r in rows if r["verdict"] == "supported"]
    rng = random.Random(seed)
    pick = flagged[:n] + rng.sample(ok, max(0, min(len(ok), n - len(flagged))))
    rng.shuffle(pick)
    _write_new_sheet(pick, f"{min(len(flagged), n)} the judge flagged + {len(pick) - min(len(flagged), n)} it marked supported")


def make_holdout(n: int, seed: int = 23):
    if SHEET.exists() and any((r.get("your_grade (S/P/U)") or "").strip()
                              for r in csv.DictReader(SHEET.open(encoding="utf-8-sig"))):
        raise SystemExit(f"{SHEET.name} already has grades; delete it first if you really want a new sample.")
    dev_key = json.loads(SHEETS["dev"][1].read_text(encoding="utf-8"))
    dev_memos = {k["memo"] for k in dev_key.values()}
    pool = [r for r in load_claims() if f"{r['ticker']} {r['prompt']}" not in dev_memos]
    if len(pool) < n:
        raise SystemExit(f"Only {len(pool)} claims from new memos. Write memos for new companies first, e.g.\n"
                         "  python -m agent.agent MSFT   (also KO, NVDA, CAT, DIS)\n"
                         "then judge them:  python -m evals.judge --latest v2")
    fwd = [r for r in pool if is_forward_looking(r["section"])]
    fac = [r for r in pool if not is_forward_looking(r["section"])]
    rng = random.Random(seed)
    half = n // 2
    pick = rng.sample(fwd, min(half, len(fwd))) + rng.sample(fac, min(n - min(half, len(fwd)), len(fac)))
    rng.shuffle(pick)
    _write_new_sheet(pick, f"{sum(is_forward_looking(r['section']) for r in pick)} scenario bullets + "
                           f"{sum(not is_forward_looking(r['section']) for r in pick)} factual claims, "
                           f"random, not in the dev sheet")


GRADE_COL = "your_grade (S/P/U)"
NOTE_COL = "your_note"


def _read_sheet():
    with SHEET.open(encoding="utf-8-sig", newline="") as f:
        r = csv.DictReader(f)
        return r.fieldnames, list(r)


def _write_sheet(fields, rows):
    tmp = SHEET.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    tmp.replace(SHEET)


def grade(redo=()):
    """Grade in the terminal: one claim at a time, saved after every answer. Resume any time."""
    import textwrap
    fields, rows = _read_sheet()
    if redo:
        redo = {str(x) for x in redo}
        log = RESULTS / "human_grades_changes.jsonl"     # keep a record of every regrade
        with log.open("a", encoding="utf-8") as f:
            for r in rows:
                if r["id"] in redo:
                    f.write(json.dumps({"id": r["id"], "old_grade": r.get(GRADE_COL), "old_note": r.get(NOTE_COL)}) + "\n")
                    r[GRADE_COL], r[NOTE_COL] = "", ""
        _write_sheet(fields, rows)
        print(f"Cleared row(s) {sorted(redo, key=int)} for regrading (old grades saved in {log.name}).")
    todo = [r for r in rows if (r.get(GRADE_COL) or "").strip().upper()[:1] not in ("S", "P", "U")]
    print(f"{len(rows) - len(todo)} of {len(rows)} already graded. Keys: S = supported, P = partially, "
          f"U = unsupported, B = back (redo previous), Q = save and quit.\n"
          "Judge only against the sources shown. Opinions/framing are not facts.\n")
    i = 0
    while i < len(todo):
        r = todo[i]
        done = len(rows) - len(todo) + i
        print("=" * 100)
        print(f"[{done + 1}/{len(rows)}]  #{r['id']}  ({r['memo']})\n")
        print("CLAIM:\n" + textwrap.fill(r["claim"], 100, initial_indent="  ", subsequent_indent="  ") + "\n")
        print("SOURCES:")
        for para in r["sources"].split("\n"):
            print(textwrap.fill(para, 100, initial_indent="  ", subsequent_indent="  ") if para.strip() else "")
        while True:
            a = input("\nYour grade [S/P/U, B=back, Q=quit]: ").strip().upper()
            if a in ("S", "P", "U", "B", "Q"):
                break
            print("  Please type S, P, U, B or Q.")
        if a == "Q":
            break
        if a == "B":
            if i > 0:
                i -= 1
                todo[i][GRADE_COL] = ""
                _write_sheet(fields, rows)
            continue
        r[GRADE_COL] = a
        if a != "S":
            r[NOTE_COL] = input("Optional note (what's missing?) - Enter to skip: ").strip()
        _write_sheet(fields, rows)
        i += 1
    left = sum((r.get(GRADE_COL) or "").strip().upper()[:1] not in ("S", "P", "U") for r in rows)
    print(f"\nSaved. {len(rows) - left} of {len(rows)} graded." +
          (" Run: python -m evals.human_grade --score" if not left else " Run --grade again to continue."))


def kappa(pairs):
    """Cohen's kappa for two raters over the same items."""
    n = len(pairs)
    if not n:
        return None
    po = sum(a == b for a, b in pairs) / n
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return round((po - pe) / (1 - pe), 3) if pe < 1 else 1.0


def _judge_verdicts(prompt: str, key: dict) -> dict:
    """id -> judge verdict code (S/P/U) for these claims under judge instructions `prompt`."""
    if prompt == "j1":
        return {i: CODE[k["judge"]] for i, k in key.items()}
    lookup = {(f"{r['ticker']} {r['prompt']}", r["claim"]): r for r in load_claims()}
    cache, out = _load_cache(), {}
    for i, k in key.items():
        cites = k.get("cites") or lookup[(k["memo"], k["claim"])]["cites"]
        sources, _ = sources_for(cites)
        v = cached_verdict(None, MODEL, prompt, k["claim"], sources, cache)
        out[i] = CODE.get(v["verdict"], "?")
    return out


def _section(i, k, lookup):
    sec = k.get("section") or lookup.get((k["memo"], k["claim"]), {}).get("section", "")
    return "scenario" if is_forward_looking(sec) else "factual"


def score(prompt: str = "j1", quiet: bool = False) -> dict:
    key = json.loads(KEY.read_text(encoding="utf-8"))
    lookup = {(f"{r['ticker']} {r['prompt']}", r["claim"]): r for r in load_claims()}
    human = {}
    with SHEET.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            g = (row.get(GRADE_COL) or "").strip().upper()[:1]
            if g in ("S", "P", "U"):
                human[row["id"]] = g
    missing = len(key) - len(human)
    judge = _judge_verdicts(prompt, {i: key[i] for i in human})
    pairs = [(human[i], judge[i], i, _section(i, key[i], lookup)) for i in human]

    def block(ps):
        n = len(ps)
        if not n:
            return {"n": 0}
        two = [(a, b) for a, b, *_ in ps]
        return {"n": n, "agreement_%": round(100 * sum(a == b for a, b in two) / n, 1),
                "kappa_3_class": kappa(two), "kappa_supported_vs_problem": kappa([(a == "S", b == "S") for a, b in two]),
                "judge_stricter": sum(a == "S" and b != "S" for a, b in two),
                "judge_more_lenient": sum(a != "S" and b == "S" for a, b in two)}

    out = {"sheet": SHEET.name, "judge_prompt": prompt, "graded": len(pairs), "ungraded": missing,
           "all": block(pairs), "factual": block([p for p in pairs if p[3] == "factual"]),
           "scenario": block([p for p in pairs if p[3] == "scenario"])}
    (RESULTS / f"human_agreement_{'dev' if SHEET == SHEETS['dev'][0] else 'holdout'}_{prompt}.json").write_text(
        json.dumps(out, indent=2), encoding="utf-8")
    if quiet:
        return out
    if missing:
        print(f"Note: {missing} row(s) without a valid grade were skipped.")
    print(json.dumps(out, indent=2))
    print("\nConfusion table (rows = you, columns = judge):")
    print("      S    P    U")
    for a in "SPU":
        print(f"  {a} " + "".join(f"{sum(1 for x, y, *_ in pairs if x == a and y == b):5}" for b in "SPU"))
    dis = [p for p in pairs if p[0] != p[1]]
    if dis:
        print(f"\n{len(dis)} disagreement(s):")
        for g, j, i, sec in sorted(dis, key=lambda p: int(p[2])):
            print(f"  #{i} [{sec}] you={g} judge={j}  {key[i]['memo']}: {key[i]['claim'][:90]}")
    return out


def compare():
    rows = []
    for p in sorted(JUDGE_PROMPTS):
        o = score(p, quiet=True)
        for part in ("factual", "scenario", "all"):
            b = o[part]
            rows.append((p, part, b.get("n", 0), b.get("agreement_%"), b.get("kappa_3_class"),
                         b.get("judge_stricter"), b.get("judge_more_lenient")))
    print(f"{SHEET.name}: your grades vs each judge version\n")
    print(f"{'judge':6} {'claims':9} {'n':>3} {'agree %':>8} {'kappa':>7} {'stricter':>9} {'lenient':>8}")
    for r in rows:
        print(f"{r[0]:6} {r[1]:9} {r[2]:>3} {str(r[3]):>8} {str(r[4]):>7} {str(r[5]):>9} {str(r[6]):>8}")
    print("\n'stricter' = judge flagged a claim you graded S; 'lenient' = judge said S where you didn't.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--sheet", choices=sorted(SHEETS), default="dev")
    ap.add_argument("--make", type=int, metavar="N")
    ap.add_argument("--grade", action="store_true")
    ap.add_argument("--redo", nargs="+", default=(), metavar="ID")
    ap.add_argument("--score", action="store_true")
    ap.add_argument("--judge-prompt", choices=sorted(JUDGE_PROMPTS), default="j1")
    ap.add_argument("--compare", action="store_true", help="score every judge version side by side")
    a = ap.parse_args()
    SHEET, KEY = SHEETS[a.sheet]
    if a.grade:
        grade(a.redo)
    elif a.make:
        make_holdout(a.make) if a.sheet == "holdout" else make(a.make)
    elif a.compare:
        compare()
    elif a.score:
        score(a.judge_prompt)
    else:
        ap.error("use --make N, --grade, --score or --compare")
