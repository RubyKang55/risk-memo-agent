"""Vega-Lite chart specs for app.py (plain dicts: no Altair needed, testable without Streamlit).

Design rules (from the team's data-viz guide): dark surface #191919; categorical slots in fixed
order (blue, orange, aqua: the 3 slots validated as a set for dark mode); status colors only for
good/bad meaning, always with an icon + label; thin bars (<=22px) with 4px rounded data ends;
hairline solid gridlines; selective labels; a hover tooltip on every mark; every chart also has
a table view in the app.
"""
FONT = 'system-ui, -apple-system, "Segoe UI", sans-serif'
SURFACE = "#191919"
INK, INK2 = "#efefef", "#9c9c9c"
GRID, AXIS = "#303030", "#474747"
SLOT = ["#338ced", "#e76624", "#00a888"]                 # categorical slots 1-3 (dark mode)
STATUS = {"good": "#0aac23", "warning": "#fbb315", "serious": "#f18a59", "critical": "#dc3c3d"}
NEUTRAL = "#6b6b6b"
SEQ = ["#0e3d7e", "#1b64be", "#338ced", "#84b9f3"]       # blue ramp, more = lighter on a dark surface
VERDICT_COLOR = {"supported": STATUS["good"], "partially supported": STATUS["warning"],
                 "unsupported": STATUS["critical"], "citation not found": STATUS["serious"]}
VERDICT_ORDER = ["supported", "partially supported", "unsupported", "citation not found"]

CONFIG = {
    "background": "transparent",
    "font": FONT,
    "view": {"stroke": None},
    "axis": {"gridColor": GRID, "gridWidth": 1, "domainColor": AXIS, "tickColor": AXIS,
             "labelColor": INK2, "titleColor": INK2, "labelFontSize": 12, "titleFontSize": 12,
             "titleFontWeight": "normal", "labelLimit": 260},
    "legend": {"labelColor": INK2, "titleColor": INK2, "orient": "top", "labelFontSize": 12,
               "titleFontSize": 12, "titleFontWeight": "normal", "symbolType": "square"},
    "text": {"color": INK, "fontSize": 12},
}


CHROME = 60   # Streamlit fits the whole chart (legend + axes) into `height`, so reserve room for them


def _spec(data, layers_or_mark, height, extra=None):
    s = {"$schema": "https://vega.github.io/schema/vega-lite/v5.json", "data": {"values": data},
         "height": height + CHROME, "config": CONFIG}
    if isinstance(layers_or_mark, list):
        s["layer"] = layers_or_mark
    else:
        s.update(layers_or_mark)
    s.update(extra or {})
    return s


def money_columns(rows, title):
    """3 fiscal years of one measure. rows: [{year, value_b}] (US$ billions). Label on the latest only."""
    latest = rows[-1]["year"] if rows else None
    enc_x = {"field": "year", "type": "ordinal", "title": None, "axis": {"labelAngle": 0}}
    return _spec(rows, [
        {"mark": {"type": "bar", "size": 22, "cornerRadiusEnd": 4, "color": SLOT[0]},
         "encoding": {"x": enc_x, "y": {"field": "value_b", "type": "quantitative", "title": f"{title} ($B)",
                                        "axis": {"tickCount": 4}},
                      "tooltip": [{"field": "year", "title": "Fiscal year"},
                                  {"field": "value_b", "title": f"{title} ($B)", "format": ",.1f"}]}},
        {"transform": [{"filter": {"field": "year", "equal": latest}}],
         "mark": {"type": "text", "dy": -8, "color": INK},
         "encoding": {"x": enc_x, "y": {"field": "value_b", "type": "quantitative"},
                      "text": {"field": "value_b", "format": "$,.1f"}}},
    ], 170, {"title": {"text": title, "color": INK, "anchor": "start", "fontWeight": "normal", "fontSize": 13}})


def meter(name, value, limit, limit_label):
    """One ratio against a regulatory minimum: bar + dashed reference line with its name and number."""
    top = max(value, limit) * 1.25
    data = [{"name": name, "value": value, "limit": limit}]
    return _spec(data, [
        {"mark": {"type": "bar", "size": 18, "cornerRadiusEnd": 4, "color": SLOT[0]},
         "encoding": {"y": {"field": "name", "type": "nominal", "title": None, "axis": {"minExtent": 150}},
                      "x": {"field": "value", "type": "quantitative", "title": None,
                            "scale": {"domain": [0, top]}, "axis": {"format": ".0f", "labelExpr": "datum.label + '%'"}},
                      "tooltip": [{"field": "name"}, {"field": "value", "title": "value (%)"},
                                  {"field": "limit", "title": f"{limit_label} (%)"}]}},
        {"mark": {"type": "text", "align": "left", "dx": 6, "color": INK},
         "encoding": {"y": {"field": "name", "type": "nominal"}, "x": {"field": "value", "type": "quantitative"},
                      "text": {"field": "value", "format": ".1f"}}},
        {"mark": {"type": "rule", "strokeDash": [6, 4], "strokeWidth": 1.5, "color": INK2},
         "encoding": {"x": {"field": "limit", "type": "quantitative"}}},
        {"mark": {"type": "text", "align": "left", "dx": 4, "dy": -18, "color": INK2},
         "encoding": {"x": {"field": "limit", "type": "quantitative"},
                      "text": {"value": f"{limit_label} {limit:g}%"}}},
    ], 40)


def share_bars(rows, parts, colors, label_min=12):
    """100% stacked horizontal bars. rows: [{row, part, pct, n}]. Labels inside only where they fit."""
    order = {p: i for i, p in enumerate(parts)}
    rows = sorted(rows, key=lambda r: order[r["part"]])
    ends = {}
    for r in rows:
        r["order"] = order[r["part"]]
        r["ink"] = "#0b0b0b" if colors[r["part"]] == STATUS["warning"] else "#ffffff"
        r["x0"] = ends.get(r["row"], 0)
        r["x1"] = r["x0"] + r["pct"]
        r["mid"] = (r["x0"] + r["x1"]) / 2
        ends[r["row"]] = r["x1"]
    row_order = list(dict.fromkeys(r["row"] for r in rows))
    enc_y = {"field": "row", "type": "nominal", "title": None, "sort": row_order}
    return _spec(rows, [
        {"mark": {"type": "bar", "size": 22, "cornerRadius": 4, "stroke": SURFACE, "strokeWidth": 2},
         "encoding": {"y": enc_y,
                      "x": {"field": "x0", "type": "quantitative", "title": "% of questions",
                            "scale": {"domain": [0, 100]}},
                      "x2": {"field": "x1"},
                      "color": {"field": "part", "type": "nominal", "title": None,
                                "scale": {"domain": parts, "range": [colors[p] for p in parts]}},
                      "order": {"field": "order"},
                      "tooltip": [{"field": "row", "title": "Mode"}, {"field": "part", "title": "Outcome"},
                                  {"field": "pct", "title": "%", "format": ".1f"}, {"field": "n", "title": "Questions"}]}},
        {"transform": [{"filter": f"datum.pct >= {label_min}"}],
         "mark": {"type": "text", "dx": 0, "align": "center"},
         "encoding": {"y": enc_y, "x": {"field": "mid", "type": "quantitative"},
                      "text": {"field": "pct", "format": ".0f"},
                      "color": {"field": "ink", "type": "nominal", "scale": None}}},
    ], 44 * len(row_order))


def ranked_bars(rows, value_title, domain=(0, 100), fmt=".0f", suffix="%"):
    """Horizontal bars largest first, one hue, value at the bar tip. rows: [{label, value, n}]"""
    enc_y = {"field": "label", "type": "nominal", "title": None, "sort": "-x"}
    return _spec(rows, [
        {"mark": {"type": "bar", "size": 16, "cornerRadiusEnd": 4, "color": SLOT[0]},
         "encoding": {"y": enc_y, "x": {"field": "value", "type": "quantitative", "title": value_title,
                                        "scale": {"domain": list(domain)}},
                      "tooltip": [{"field": "label", "title": "Measure"}, {"field": "value", "title": value_title, "format": fmt},
                                  {"field": "n", "title": "Questions"}]}},
        {"mark": {"type": "text", "align": "left", "dx": 4, "color": INK},
         "encoding": {"y": enc_y, "x": {"field": "value", "type": "quantitative"},
                      "text": {"field": "value", "format": fmt}}},
    ], 24 * len(rows) + 20)


def version_scatter(rows):
    """Accuracy vs cost, one point per agent version, labeled directly. rows: [{version, cost_k, supported, note}]"""
    return _spec(rows, [
        {"mark": {"type": "line", "strokeWidth": 2, "color": GRID},
         "encoding": {"x": {"field": "cost_k", "type": "quantitative"}, "y": {"field": "supported", "type": "quantitative"},
                      "order": {"field": "version"}}},
        {"mark": {"type": "point", "filled": True, "size": 160, "color": SLOT[0], "stroke": SURFACE, "strokeWidth": 2},
         "encoding": {"x": {"field": "cost_k", "type": "quantitative",
                            "title": "Input cost per memo (thousand normal-token equivalents)", "scale": {"zero": True}},
                      "y": {"field": "supported", "type": "quantitative", "title": "Claims supported (%)",
                            "scale": {"domain": [70, 100]}},
                      "tooltip": [{"field": "version", "title": "Version"}, {"field": "note", "title": "What changed"},
                                  {"field": "supported", "title": "Claims supported (%)", "format": ".1f"},
                                  {"field": "cost_k", "title": "Input cost (K)", "format": ".1f"}]}},
        {"mark": {"type": "text", "align": "left", "dx": 10, "dy": -10, "color": INK, "fontSize": 13},
         "encoding": {"x": {"field": "cost_k", "type": "quantitative"}, "y": {"field": "supported", "type": "quantitative"},
                      "text": {"field": "label"}}},
    ], 300)


def verdict_bars(rows):
    """Claim verdicts per memo section, stacked counts. rows: [{section, verdict, count}]"""
    present = [v for v in VERDICT_ORDER if any(r["verdict"] == v for r in rows)]
    for r in rows:
        r["order"] = VERDICT_ORDER.index(r["verdict"])
    return _spec(rows, {
        "mark": {"type": "bar", "size": 18, "cornerRadius": 3, "stroke": SURFACE, "strokeWidth": 2},
        "encoding": {"y": {"field": "section", "type": "nominal", "title": None, "sort": None},
                     "x": {"field": "count", "type": "quantitative", "stack": "zero", "title": "Claims",
                           "axis": {"tickMinStep": 1}},
                     "color": {"field": "verdict", "type": "nominal", "title": None,
                               "scale": {"domain": present, "range": [VERDICT_COLOR[v] for v in present]}},
                     "order": {"field": "order"},
                     "tooltip": [{"field": "section"}, {"field": "verdict"}, {"field": "count", "title": "Claims"}]},
    }, 26 * len({r["section"] for r in rows}) + 30)


def timeline(rows):
    """Agent steps over time. rows: [{i, label, kind, start, end, detail}]"""
    kinds = [k for k in ("model call", "tool", "verifier") if any(r["kind"] == k for r in rows)]
    colors = {"model call": SLOT[0], "tool": SLOT[1], "verifier": SLOT[2]}
    return _spec(rows, {
        "mark": {"type": "bar", "size": 14, "cornerRadius": 3, "minBandwidth": 3},
        "encoding": {"y": {"field": "label", "type": "nominal", "title": None, "sort": {"field": "i"}},
                     "x": {"field": "start", "type": "quantitative", "title": "Seconds since start"},
                     "x2": {"field": "end"},
                     "color": {"field": "kind", "type": "nominal", "title": None,
                               "scale": {"domain": kinds, "range": [colors[k] for k in kinds]}},
                     "tooltip": [{"field": "label", "title": "Step"}, {"field": "detail"},
                                 {"field": "start", "title": "start (s)", "format": ".1f"},
                                 {"field": "end", "title": "end (s)", "format": ".1f"}]},
    }, 20 * len(rows) + 30)


def token_bars(rows):
    """Input tokens per model call, split uncached / cache write / cache read. rows: [{call, type, tokens}]"""
    types = [t for t in ("uncached", "cache write", "cache read") if any(r["type"] == t and r["tokens"] for r in rows)]
    colors = {"uncached": SLOT[0], "cache write": SLOT[1], "cache read": SLOT[2]}
    order = {t: i for i, t in enumerate(("uncached", "cache write", "cache read"))}
    for r in rows:
        r["order"] = order[r["type"]]
    return _spec([r for r in rows if r["type"] in types], {
        "mark": {"type": "bar", "size": 18, "cornerRadius": 3, "stroke": SURFACE, "strokeWidth": 2},
        "encoding": {"y": {"field": "call", "type": "nominal", "title": None, "sort": None},
                     "x": {"field": "tokens", "type": "quantitative", "stack": "zero", "title": "Input tokens",
                           "axis": {"format": "~s"}},
                     "color": {"field": "type", "type": "nominal", "title": None,
                               "scale": {"domain": types, "range": [colors[t] for t in types]}},
                     "order": {"field": "order"},
                     "tooltip": [{"field": "call"}, {"field": "type"}, {"field": "tokens", "format": ","}]},
    }, 26 * len({r["call"] for r in rows}) + 30)


def confusion(rows, max_count):
    """3x3 grid: your grade vs the judge's. rows: [{you, judge, count}]"""
    for r in rows:
        r["ink"] = "#0b0b0b" if r["count"] >= 0.6 * max_count else "#ffffff"
    order = ["supported", "partially", "unsupported"]
    enc = {"x": {"field": "judge", "type": "ordinal", "title": "Judge said", "sort": order, "axis": {"labelAngle": 0, "orient": "top"}},
           "y": {"field": "you", "type": "ordinal", "title": "You graded", "sort": order}}
    return _spec(rows, [
        {"mark": {"type": "rect", "cornerRadius": 4, "stroke": SURFACE, "strokeWidth": 2},
         "encoding": {**enc, "color": {"field": "count", "type": "quantitative", "title": "Claims",
                                       "scale": {"domain": [0, max_count], "range": [SURFACE, *SEQ]}, "legend": None},
                      "tooltip": [{"field": "you", "title": "You graded"}, {"field": "judge", "title": "Judge said"},
                                  {"field": "count", "title": "Claims"}]}},
        {"mark": {"type": "text", "fontSize": 14},
         "encoding": {**enc, "text": {"field": "count"}, "color": {"field": "ink", "type": "nominal", "scale": None}}},
    ], 200, {"width": 320})


def agreement_bars(rows):
    """Judge vs human agreement by claim type and sample. rows: [{claims, sample, pct, n}]"""
    samples = list(dict.fromkeys(r["sample"] for r in rows))
    return _spec(rows, [
        {"mark": {"type": "bar", "size": 12, "cornerRadiusEnd": 4},
         "encoding": {"y": {"field": "claims", "type": "nominal", "title": None},
                      "yOffset": {"field": "sample", "sort": samples},
                      "x": {"field": "pct", "type": "quantitative", "title": "Agreement with my grades (%)",
                            "scale": {"domain": [0, 100]}},
                      "color": {"field": "sample", "type": "nominal", "title": None, "sort": samples, "legend": {"columns": 2},
                                "scale": {"domain": samples, "range": SLOT[:len(samples)]}},
                      "tooltip": [{"field": "claims"}, {"field": "sample"}, {"field": "pct", "title": "agreement %", "format": ".1f"},
                                  {"field": "n", "title": "claims graded"}]}},
        {"mark": {"type": "text", "align": "left", "dx": 4, "color": INK},
         "encoding": {"y": {"field": "claims", "type": "nominal"}, "yOffset": {"field": "sample", "sort": samples},
                      "x": {"field": "pct", "type": "quantitative"}, "text": {"field": "pct", "format": ".0f"}}},
    ], 190)
