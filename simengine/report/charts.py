"""Charts as inline SVG, with no library.

Two forms only. Horizontal bars compare named things (labels here are long, so
they sit on the left). Lines show a value along an ordered axis (days, bids).
Colours come from CSS variables set in the page, so light and dark mode swap in
one place. Intervals are drawn as a thin whisker on bars and a light band on
lines. Every mark has a native tooltip, and every chart has its table next to
it in the report.
"""

from __future__ import annotations

import math
from html import escape

W = 780


def _ticks(lo: float, hi: float, n: int = 5):
    if hi <= lo:
        hi = lo + 1.0
    raw = (hi - lo) / n
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    start = math.floor(lo / step) * step
    out, v = [], start
    while v <= hi + step * 0.5:
        out.append(round(v, 10))
        v += step
    return out


def _fmt(v: float) -> str:
    if abs(v) >= 100:
        return f"{v:.0f}"
    if abs(v) >= 10:
        return f"{v:.1f}"
    return f"{v:.2f}"


def _span(series):
    vals = [0.0]
    for s in series:
        for _, v, lo, hi in s["points"]:
            vals += [v, lo if lo is not None else v, hi if hi is not None else v]
    return min(vals), max(vals)


def _legend(series, y: int) -> str:
    out, x = [], 0
    for i, s in enumerate(series):
        name = escape(str(s["name"]))
        out.append(f'<rect x="{x}" y="{y - 9}" width="10" height="10" rx="2" class="s{i + 1}"/>'
                   f'<text x="{x + 15}" y="{y}" class="t2">{name}</text>')
        x += 15 + 7 * len(str(s["name"])) + 18
    return "".join(out)


def _bar(x0: float, x1: float, y: float, h: float, cls: str, tip: str) -> str:
    """A bar that is square at the baseline and rounded at the data end."""
    w = abs(x1 - x0)
    r = min(4.0, w, h / 2)
    if w < 0.5:
        return f'<rect x="{x0 - 0.5:.1f}" y="{y:.1f}" width="1" height="{h:.1f}" class="{cls}"><title>{tip}</title></rect>'
    if x1 >= x0:
        d = (f"M{x0:.1f},{y:.1f} H{x1 - r:.1f} Q{x1:.1f},{y:.1f} {x1:.1f},{y + r:.1f} V{y + h - r:.1f} "
             f"Q{x1:.1f},{y + h:.1f} {x1 - r:.1f},{y + h:.1f} H{x0:.1f} Z")
    else:
        d = (f"M{x0:.1f},{y:.1f} H{x1 + r:.1f} Q{x1:.1f},{y:.1f} {x1:.1f},{y + r:.1f} V{y + h - r:.1f} "
             f"Q{x1:.1f},{y + h:.1f} {x1 + r:.1f},{y + h:.1f} H{x0:.1f} Z")
    return f'<path d="{d}" class="{cls}"><title>{tip}</title></path>'


def _bars(chart: dict) -> str:
    series = chart["series"]
    labels = [p[0] for p in series[0]["points"]]
    n_s = len(series)
    left = min(300, 16 + int(6.6 * max(len(str(x)) for x in labels)))
    right, top = 64, (34 if n_s > 1 else 12)
    bar_h, gap, pad = (16 if n_s == 1 else 12), 2, 9
    band = n_s * bar_h + (n_s - 1) * gap + 2 * pad
    height = top + band * len(labels) + 30
    lo, hi = _span(series)
    ticks = _ticks(lo, hi, 7)
    lo, hi = min(lo, ticks[0]), max(hi, ticks[-1])
    plot = W - left - right

    def sx(v):
        return left + (v - lo) / (hi - lo) * plot

    out = [f'<svg viewBox="0 0 {W} {height}" role="img" aria-label="{escape(chart["title"])}">']
    if n_s > 1:
        out.append(f'<g transform="translate({left},0)">{_legend(series, 16)}</g>')
    for t in ticks:
        out.append(f'<line x1="{sx(t):.1f}" x2="{sx(t):.1f}" y1="{top}" y2="{height - 26}" class="grid"/>'
                   f'<text x="{sx(t):.1f}" y="{height - 10}" text-anchor="middle" class="t2">{_fmt(t)}</text>')
    out.append(f'<line x1="{sx(0):.1f}" x2="{sx(0):.1f}" y1="{top}" y2="{height - 26}" class="axis"/>')
    label_values = n_s * len(labels) <= 14
    for i, label in enumerate(labels):
        y0 = top + i * band + pad
        out.append(f'<text x="{left - 10}" y="{y0 + (band - 2 * pad) / 2 + 4:.1f}" text-anchor="end" '
                   f'class="t1">{escape(str(label))}</text>')
        for j, s in enumerate(series):
            _, v, a, b = s["points"][i]
            y = y0 + j * (bar_h + gap)
            tip = escape(f"{s['name']}, {label}: {_fmt(v)}" + (f" ({_fmt(a)} to {_fmt(b)})" if a is not None else ""))
            out.append(_bar(sx(0), sx(v), y, bar_h, f"s{j + 1}", tip))
            end = sx(v)
            if a is not None and b is not None and b > a:
                out.append(f'<line x1="{sx(a):.1f}" x2="{sx(b):.1f}" y1="{y + bar_h / 2:.1f}" '
                           f'y2="{y + bar_h / 2:.1f}" class="whisker"/>')
                end = sx(b) if v >= 0 else sx(a)
            if label_values:
                anchor, dx = ("start", 6) if v >= 0 else ("end", -6)
                out.append(f'<text x="{end + dx:.1f}" y="{y + bar_h / 2 + 4:.1f}" text-anchor="{anchor}" '
                           f'class="t1 num">{_fmt(v)}</text>')
    out.append("</svg>")
    return "".join(out)


def _lines(chart: dict) -> str:
    series = chart["series"]
    labels = [p[0] for p in series[0]["points"]]
    n_s = len(series)
    longest = max(len(str(s["name"])) for s in series)
    left, top, bottom = 56, (34 if n_s > 1 else 14), 34
    name_ends = n_s > 1 and longest <= 24          # a long name stays in the legend only
    right = 62 + int(6.4 * longest) if name_ends else 56
    height = 300
    lo, hi = _span(series)
    ticks = _ticks(lo, hi)
    lo, hi = min(lo, ticks[0]), max(hi, ticks[-1])
    pw, ph = W - left - right, height - top - bottom

    def sx(i):
        return left + (pw * i / (len(labels) - 1) if len(labels) > 1 else pw / 2)

    def sy(v):
        return top + ph - (v - lo) / (hi - lo) * ph

    out = [f'<svg viewBox="0 0 {W} {height}" role="img" aria-label="{escape(chart["title"])}">']
    if n_s > 1:
        out.append(f'<g transform="translate({left},0)">{_legend(series, 16)}</g>')
    for t in ticks:
        out.append(f'<line x1="{left}" x2="{left + pw}" y1="{sy(t):.1f}" y2="{sy(t):.1f}" class="grid"/>'
                   f'<text x="{left - 8}" y="{sy(t) + 4:.1f}" text-anchor="end" class="t2">{_fmt(t)}</text>')
    if lo < 0 < hi:
        out.append(f'<line x1="{left}" x2="{left + pw}" y1="{sy(0):.1f}" y2="{sy(0):.1f}" class="axis"/>')
    every = max(1, math.ceil(len(labels) / 10))
    for i, label in enumerate(labels):
        if i % every == 0 or i == len(labels) - 1:
            out.append(f'<text x="{sx(i):.1f}" y="{height - 12}" text-anchor="middle" class="t2">'
                       f'{escape(str(label))}</text>')
    ends = []
    for j, s in enumerate(series):
        pts = s["points"]
        if n_s == 1 and all(p[2] is not None and p[3] is not None for p in pts) and len(pts) > 1:
            up = " ".join(f"{sx(i):.1f},{sy(p[3]):.1f}" for i, p in enumerate(pts))
            down = " ".join(f"{sx(i):.1f},{sy(p[2]):.1f}" for i, p in reversed(list(enumerate(pts))))
            out.append(f'<polygon points="{up} {down}" class="band s{j + 1}"/>')
    for j, s in enumerate(series):
        pts = s["points"]
        path = " ".join(("M" if i == 0 else "L") + f"{sx(i):.1f},{sy(p[1]):.1f}" for i, p in enumerate(pts))
        out.append(f'<path d="{path}" class="line l{j + 1}"/>')
        for i, p in enumerate(pts):
            tip = escape(f"{s['name']}, {p[0]}: {_fmt(p[1])}" + (f" ({_fmt(p[2])} to {_fmt(p[3])})" if p[2] is not None else ""))
            out.append(f'<circle cx="{sx(i):.1f}" cy="{sy(p[1]):.1f}" r="4" class="dot s{j + 1}"><title>{tip}</title></circle>')
        ends.append([sy(pts[-1][1]), j, s["name"], pts[-1][1]])
    ends.sort()
    for k in range(1, len(ends)):                     # keep end labels from sitting on each other
        if ends[k][0] - ends[k - 1][0] < 14:
            ends[k][0] = ends[k - 1][0] + 14
    for y, j, name, v in ends:
        text = f"{name}  {_fmt(v)}" if name_ends else _fmt(v)
        out.append(f'<text x="{left + pw + 10}" y="{y + 4:.1f}" class="t1 num">{escape(text)}</text>')
    out.append("</svg>")
    return "".join(out)


def chart_svg(chart: dict) -> str:
    if not chart.get("series") or not chart["series"][0]["points"]:
        return ""
    if len(chart["series"]) > 3:
        raise ValueError("a chart takes at most three series; turn the rest into categories or a table")
    return _lines(chart) if chart.get("kind") == "lines" else _bars(chart)
