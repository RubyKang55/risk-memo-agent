"""Risk memo agent: browse memos, traces, claim checks and evaluation results.

    streamlit run app.py

Saved memos are free to browse. "Write a new memo" calls the Claude API (needs ANTHROPIC_API_KEY in .env).
Charts are Vega-Lite specs from charts.py; data comes from app_data.py.
"""
import html
import os

import streamlit as st

import app_data as ad
import charts as ch
from config import ALL_TICKERS

st.set_page_config(page_title="Risk memo agent", layout="wide")
st.markdown("""<style>
h1 {font-size: 2.1rem !important;}
h2 {font-size: 1.45rem !important;}
h3 {font-size: 1.15rem !important;}
[data-testid="stMetricValue"] {font-size: 1.7rem;}
[data-testid="stMetricLabel"] p {white-space: normal;}
</style>""", unsafe_allow_html=True)

VERSION_SHORT = {"v3": "v3 · with verifier", "v2": "v2 · improved", "v1": "v1 · baseline"}
RISK_STYLE = {"Low": (ch.STATUS["good"], "#ffffff", "✓"), "Medium": (ch.STATUS["warning"], "#0b0b0b", "!"),
              "High": (ch.STATUS["critical"], "#ffffff", "▲")}


# ---------- helpers ----------
def chart(spec):
    try:
        st.vega_lite_chart(spec, theme=None, width="stretch")
    except TypeError:                       # older Streamlit
        st.vega_lite_chart(spec, theme=None, use_container_width=True)


def table(rows, **kw):
    try:
        st.dataframe(rows, hide_index=True, width="stretch", **kw)
    except TypeError:
        st.dataframe(rows, hide_index=True, use_container_width=True, **kw)


def data_view(rows, label="Show the data"):
    with st.expander(label):
        table(rows)


def badge(rating):
    if not rating:
        return "<span style='color:#9c9c9c'>not stated</span>"
    bg, ink, icon = RISK_STYLE[rating]
    return (f"<span style='background:{bg};color:{ink};padding:4px 12px;border-radius:999px;"
            f"font-weight:600;font-size:1.05rem;white-space:nowrap'>{icon} {rating} risk</span>")


@st.cache_data
def traces():
    return ad.latest_traces()


@st.cache_data
def view(path_str):
    return ad.memo_view(ad.Path(path_str))


# ---------- sidebar ----------
st.sidebar.title("Risk memo agent")
st.sidebar.caption("Reads SEC filings and writes a one-page risk memo where every claim cites its source.")
page = st.sidebar.radio("Page", ["Memo", "Results"])
saved = traces()
tickers = [t for t in ALL_TICKERS if any((t, v) in saved for v in ad.VERSIONS)] + \
          [t for t in ALL_TICKERS if not any((t, v) in saved for v in ad.VERSIONS)]
ticker = st.sidebar.selectbox("Company", tickers, format_func=lambda t: ad.company_label(t) + (
    "" if any((t, v) in saved for v in ad.VERSIONS) else " · no memo yet"))
have = [v for v in ad.VERSIONS if (ticker, v) in saved]
version = st.sidebar.radio("Agent version", ad.VERSIONS, index=ad.VERSIONS.index(have[0]) if have else 0,
                           format_func=lambda v: VERSION_SHORT[v] + ("" if v in have else " (none saved)"))
st.sidebar.caption(f"{version}: {ad.VERSION_NOTES[version]}")

with st.sidebar.expander("Write a new memo (uses API credit)"):
    st.write("Runs the agent live on the selected company and version. "
             "A v3 memo uses roughly 45K input-token equivalents and takes about a minute.")
    ok = st.checkbox("I understand this uses API credit")
    if st.button("Write memo", disabled=not ok):
        if not os.environ.get("ANTHROPIC_API_KEY"):
            st.error("No API key here. The hosted demo shows saved memos only; to write new ones, run the app "
                     "on your computer with ANTHROPIC_API_KEY in .env (see the README).")
        else:
            from agent.agent import run
            with st.spinner(f"Writing the {version} memo for {ticker}..."):
                run(ticker, version)
            st.cache_data.clear()
            st.rerun()

# ======================= memo page =======================
if page == "Memo":
    st.title(ad.company_label(ticker))
    st.caption("A 1-page risk memo written by the agent from SEC filings. Every claim cites its source, "
               "and an independent judge model checked each one.")
    if (ticker, version) not in saved:
        st.info(f"No saved {version} memo for {ticker}. Use 'Write a new memo' in the sidebar, "
                f"or run: python -m agent.agent {ticker} --prompt {version}")
        st.stop()
    path = saved[(ticker, version)]
    v = view(str(path))
    checks = ad.claim_checks(path)

    # --- summary strip ---
    judged = [c for c in (checks or []) if c["verdict"] in ("supported", "partially_supported", "unsupported")]
    n_ok = sum(c["verdict"] == "supported" for c in judged)
    st.markdown(f"<div style='margin:-6px 0 10px'><span style='color:#9c9c9c;margin-right:10px'>Overall risk "
                f"(the memo's rating)</span>{badge(ad.risk_rating(v['memo']))}</div>", unsafe_allow_html=True)
    cols = st.columns(4)
    cols[0].metric("Claims supported", f"{n_ok}/{len(judged)}" if judged else "n/a",
                   help="Each cited claim checked by an independent judge model against its source")
    cols[1].metric("Input cost", f"{v['input_cost_units'] / 1000:.0f}K",
                   help="Input tokens in normal-token equivalents (cached input is cheaper)")
    cols[2].metric("Time", f"{v['seconds']:.0f}s")
    cols[3].metric("Tool calls", v["tool_calls"])
    if v["cut_off"]:
        st.warning("This memo was cut off at the output-token limit (found in Week 4; the limit is now higher).")

    tabs = st.tabs(["Memo", "Financials", "Claim check", "Verifier changes", "Step-by-step trace"])

    # --- memo with citation chips + claim highlighting ---
    with tabs[0]:
        mode = st.radio("Highlight the judge's check", ["Problems only", "All claims", "Off"], horizontal=True,
                        help="Problems only: just the claims the judge didn't fully support. "
                             "All claims: supported ones get a faint dotted line too.")
        shown = None if mode == "Off" or checks is None else \
            [c for c in checks if mode == "All claims" or c["verdict"] != "supported"]
        if shown is not None:
            st.markdown(
                " &nbsp; ".join((f"<span style='border-bottom:1px dotted {ch.VERDICT_COLOR[k]};padding-bottom:1px'>" if k == "supported" else
                                 f"<span style='background:{ch.VERDICT_COLOR[k]}26;border-radius:3px;padding:0 3px;"
                                 f"border-bottom:2px solid {ch.VERDICT_COLOR[k]}'>")
                                + 
                                f"{ad.VERDICT_ICON[k]} {k}</span>" for k in ("supported", "partially supported", "unsupported")
                                if mode == "All claims" or k != "supported")
                + " &nbsp; <span style='color:#9c9c9c'>Hover a claim for the judge's reason; hover a [number] for its source.</span>",
                unsafe_allow_html=True)
        sources = ad.trace_sources(path)
        body, notes = ad.memo_html(v["memo"], shown, sources)
        left, right = st.columns([3, 2], gap="large")
        with left:
            st.markdown(body, unsafe_allow_html=True)
        with right:
            st.subheader("Sources")
            st.caption(f"{len(notes)} sources cited. Numbers match the [n] markers in the memo.")
            if notes:
                pick = st.selectbox("Read a source", [n["n"] for n in notes],
                                    format_func=lambda n: f"[{n}] {notes[n - 1]['id']}")
                text = notes[pick - 1]["text"]
                st.markdown(f"**[{pick}] {notes[pick - 1]['id']}**")
                fin_rows = ad.xbrl_table(text) if text else None
                if fin_rows:
                    def _row(r):
                        if r.get("header"):
                            return (f"<div style='margin-top:14px;padding:4px 0;font-weight:600;color:#efefef;"
                                    f"border-bottom:1px solid #474747'>{html.escape(r['item'])}</div>")
                        if r.get("note"):
                            return f"<div style='padding:6px 0;color:#9c9c9c;font-size:0.8rem'>{html.escape(r['item'])}</div>"
                        return (f"<div style='display:flex;justify-content:space-between;gap:12px;padding:4px 0;"
                                f"border-bottom:1px solid #303030'><span style='color:#9c9c9c'>{html.escape(r['item'])}</span>"
                                f"<span style='text-align:right;white-space:nowrap'>{html.escape(r['value'])}</span></div>")
                    st.markdown("<div style='font-size:0.88rem'>" + "".join(_row(r) for r in fin_rows) + "</div>",
                                unsafe_allow_html=True)
                elif text:
                    st.markdown(f"<div style='background:#232323;padding:12px 14px;border-radius:8px;"
                                f"font-size:0.9rem;line-height:1.5;max-height:420px;overflow-y:auto;white-space:pre-wrap'>"
                                f"{html.escape(text)}</div>", unsafe_allow_html=True)
                else:
                    st.caption("The source text wasn't saved for this older run (newer traces save it).")
                with st.expander("All sources"):
                    st.markdown("\n".join(f"{n['n']}. {n['id']}" for n in notes))

    # --- financial charts ---
    with tabs[1]:
        fin = ad.financials(ticker, path)
        if not fin:
            st.info("No financial data found for this company.")
        else:
            st.caption("From SEC XBRL data (the agent's get_financials tool). Hover a bar for the exact value.")
            c1, c2 = st.columns(2)
            for col, field, title in ((c1, "revenue", "Revenue"), (c2, "net_income", "Net income")):
                rows = ad.money_rows(fin, field)
                with col:
                    if rows:
                        chart(ch.money_columns(rows, title))
                        data_view(rows)
                    else:
                        st.caption(f"{title}: not found in this company's XBRL data under the tags the agent uses.")
            st.subheader("Key ratios, latest fiscal year")
            tiles = ad.ratio_tiles(fin)
            if tiles:
                tcols = st.columns(len(tiles))
                for col, t in zip(tcols, tiles):
                    col.metric(t["label"], t["value"], t["delta"], delta_color=t["delta_color"],
                               help="Change vs the prior fiscal year. Green = better, red = worse for this ratio.")
            bank = ad.bank_measures(v["memo"])
            is_bank = not fin["years"] or fin["years"][0].get("current_assets") is None
            if is_bank:
                st.subheader("Bank capital and liquidity vs. regulatory minimums")
                st.caption("Banks don't report a current ratio or free cash flow. These come from the memo's cited "
                           "MD&A lines; the dashed line is the regulatory minimum.")
                if bank:
                    for m in bank:
                        chart(ch.meter(m["name"], m["value"], m["limit"], m["limit_label"]))
                    data_view(bank)
                else:
                    st.caption("This memo doesn't state CET1 or LCR against their minimums.")

    # --- claim check ---
    with tabs[2]:
        if checks is None:
            st.info(f"No judge results for this memo yet. Run: python -m evals.judge --latest {version}")
        else:
            st.write("An independent judge model checked each cited claim against its sources "
                     "(it agreed with my hand grades on 94-100% of factual claims).")
            rows = ad.verdict_section_rows(checks)
            chart(ch.verdict_bars(rows))
            only = st.checkbox("Show only claims that are not fully supported")
            table([{"check": f"{ad.VERDICT_ICON.get(ad.VERDICT_LABEL.get(c['verdict'], ''), '')} "
                             f"{ad.VERDICT_LABEL.get(c['verdict'], c['verdict'])}",
                    "section": ad.section_name(c.get("section")), "claim": c["claim"],
                    "judge's reason": c.get("reason", ""), "cites": "; ".join(c["cites"])}
                   for c in checks if not only or c["verdict"] != "supported"])

    # --- verifier changes, side by side ---
    with tabs[3]:
        if v["verifier"] is None:
            st.info("Only v3 memos have a verifier step. Pick v3 in the sidebar.")
        else:
            st.write(f"The verifier flagged **{len(v['verifier'])}** claim(s) in the draft.")
            for f in v["verifier"]:
                icon = ad.VERDICT_ICON.get(ad.VERDICT_LABEL.get(f["verdict"], ""), "")
                st.markdown(f"- {icon} **{ad.VERDICT_LABEL.get(f['verdict'], f['verdict'])}**: {f['claim'].replace('$', chr(92) + '$')}  \n"
                            f"  <span style='color:#9c9c9c'>{html.escape(f['reason'])}</span>", unsafe_allow_html=True)
            draft, final = ad.draft_and_final(path)
            pairs = ad.diff_pairs(draft, final) if draft else []
            if pairs:
                st.subheader("What changed")
                h1, h2 = st.columns(2)
                h1.caption("Draft")
                h2.caption("Final memo")
                box = ("<div style='border-left:3px solid {c};background:#232323;padding:8px 12px;border-radius:4px;"
                       "white-space:pre-wrap;font-size:0.9rem'><b>{icon}</b> {t}</div>")
                for p_ in pairs:
                    a, b = st.columns(2)
                    a.markdown(box.format(c=ch.STATUS["critical"], icon="− removed", t=html.escape(p_["before"]) or "(nothing)"),
                               unsafe_allow_html=True)
                    b.markdown(box.format(c=ch.STATUS["good"], icon="+ added", t=html.escape(p_["after"]) or "(removed)"),
                               unsafe_allow_html=True)
            else:
                st.write("No lines changed.")

    # --- trace ---
    with tabs[4]:
        st.subheader("Timeline")
        st.caption("Every step the agent took. Hover a bar for details.")
        tl = ad.timeline_rows(path)
        if tl:
            chart(ch.timeline(tl))
        st.subheader("Input tokens per model call")
        st.caption("Prompt caching: the growing conversation is written to the cache once and re-read cheaply "
                   "in later calls (cache reads cost a small fraction of normal input). v1/v2 ran without caching.")
        tok = ad.token_rows(path)
        if tok:
            chart(ch.token_bars(tok))
        with st.expander("Step-by-step table"):
            table(v["steps"])
        for i, r in enumerate(v["tool_results"], 1):
            with st.expander(f"Tool result {i}: {r['tool']}"):
                st.code(r["result"][:6000], language="json")

# ======================= results page =======================
else:
    st.title("Evaluation results")
    d = ad.dashboard()
    st.caption("Full write-ups: evals/week3_results.md, evals/week4_results.md, evals/manual_checks.md")

    qa_t, qa_c = d.get("qa_tools") or {}, d.get("qa_closed") or {}
    traps = [d.get(k) or {} for k in ("traps_tools", "traps_closed")]
    pts_all, _ = ad.version_points()
    best = max(pts_all, key=lambda p: p["version"]) if pts_all else None
    hold = ((d.get("agree_holdout_j2") or {}).get("factual") or {})
    k = st.columns(4)
    if qa_t:
        k[0].metric("Numbers right, with tools", f"{qa_t['number_accuracy_%']:.0f}%",
                    f"{qa_t['number_accuracy_%'] - qa_c.get('number_accuracy_%', 0):+.0f} pts",
                    help=f"{qa_t['n_number']} questions with known answers from SEC XBRL data. "
                         f"Green = gain over answering from memory ({qa_c.get('number_accuracy_%', 0):.0f}%)")
    if best:
        k[1].metric(f"Memo claims supported ({best['version']})", f"{best['supported']:.0f}%",
                    help=f"{best['claims']} cited claims checked by the judge")
    n_traps = sum(t.get("n_trap", 0) for t in traps)
    if n_traps:
        made_up = sum(round((t.get("trap_hallucination_%") or 0) * t.get("n_trap", 0) / 100) for t in traps)
        k[2].metric("Made-up answers to trick questions", f"{made_up}/{n_traps}",
                    help="106 questions with no correct number (future year, wrong period, not reported), "
                         "asked with tools and from memory")
    if hold:
        k[3].metric("Judge agrees with me (factual)", f"{hold['agreement_%']:.0f}%",
                    help=f"Held-out sample of {hold['n']} factual claims I graded by hand")

    st.header("Accuracy vs. cost by agent version")
    pts, common = ad.version_points()
    if pts:
        chart(ch.version_scatter(pts))
        st.caption(f"Same {len(common)} companies ({', '.join(common)}), same judge. The big jump was v1 → v2 "
                   "(data fixes, search by section, revised prompt). v2 → v3 adds a verifier: a small gain in "
                   "supported claims (within noise) that cleans up rare errors, for about 20% more cost.")
        data_view(pts)
    if d["versions_md"]:
        with st.expander("Full comparison table (incl. all 10 companies)"):
            st.markdown(d["versions_md"].split("\n", 1)[1])

    st.header("Number questions: with tools vs. memory only")
    qa = ad.qa_share_rows(d)
    if qa:
        chart(ch.share_bars(qa, ["correct", "wrong number", "said it didn't know"],
                            {"correct": ch.STATUS["good"], "wrong number": ch.STATUS["critical"],
                             "said it didn't know": ch.NEUTRAL}))
        tt, tc = d.get("traps_tools") or {}, d.get("traps_closed") or {}
        st.caption(f"Same 94 questions with known answers from SEC XBRL data (hand-checked: 15/15 match the 10-Ks). "
                   f"Trick questions (no correct number): made-up answers {tt.get('trap_hallucination_%')}% with tools, "
                   f"{tc.get('trap_hallucination_%')}% from memory (n={tt.get('n_trap')}).")
        data_view(qa)
    mem = ad.memory_metric_rows(d)
    if mem:
        st.subheader("Where memory fails: accuracy by line item, no tools")
        chart(ch.ranked_bars(mem, "Correct without tools (%)"))
        st.caption("Headline numbers (revenue, net income) are remembered; balance-sheet details are not. "
                   "With tools, every line item was 100% correct.")
        data_view(mem)

    st.header("Can the judge be trusted?")
    c1 = c2 = st.container()
    with c1:
        st.subheader("My grades vs. the judge (first 50)")
        cf, mx = ad.confusion_dev()
        if cf:
            chart(ch.confusion(cf, mx))
            st.caption("Most disagreements: I said supported, the judge said partially, on scenario bullets.")
            data_view(cf)
    with c2:
        st.subheader("Agreement by claim type")
        ag = ad.agreement_rows(d)
        if ag:
            chart(ch.agreement_bars(ag))
            st.caption("The first 50 included every claim the judge flagged, so they overstate its errors. On 20 new, "
                       "random claims the judge matched me on all factual claims; the revised judge (v2) also "
                       "improved on scenario bullets.")
            data_view(ag)
