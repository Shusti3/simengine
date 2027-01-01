"""Build the HTML report from the results of a run."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, is_dataclass
from html import escape

from .charts import chart_svg

LABEL_TEXT = {"exists_today": "exists today", "protocol_draft": "protocol draft",
              "does_not_exist": "does not exist yet"}

CSS = """
:root{color-scheme:light;--surface:#ffffff;--surface-2:#f6f6f4;--text-1:#191919;--text-2:#666666;--rule:#e4e4e1;
--series-1:#257de0;--series-2:#f47230;--series-3:#00b894;--good:#1a7f37;--bad:#c62828;--warn:#9a6700;}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--surface:#191919;--surface-2:#232323;--text-1:#efefef;
--text-2:#9c9c9c;--rule:#343434;--series-1:#338ced;--series-2:#e76624;--series-3:#00a888;--good:#3fb950;--bad:#ff6b6b;--warn:#d29922;}}
*{box-sizing:border-box}
body{margin:0;background:var(--surface);color:var(--text-1);font:15px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:1060px;margin:0 auto;padding:32px 24px 80px}
h1{font-size:28px;margin:0 0 6px;text-wrap:balance}
h2{font-size:21px;margin:0 0 6px;text-wrap:balance}
h3{font-size:15px;margin:22px 0 6px}
p{margin:6px 0 12px;max-width:78ch}
.sub{color:var(--text-2)}
.box{background:var(--surface-2);border:1px solid var(--rule);border-radius:8px;padding:14px 18px;margin:16px 0}
.box.alert{border-left:4px solid var(--warn)}
section{border-top:1px solid var(--rule);padding:30px 0 6px;margin-top:26px}
.group{font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:var(--text-2);margin:0 0 4px}
.tag{display:inline-block;font-size:12px;border:1px solid var(--rule);border-radius:999px;padding:1px 9px;margin-right:6px;color:var(--text-2)}
.tag.exists_today{border-color:var(--good);color:var(--good)}
.tag.protocol_draft{border-color:var(--warn);color:var(--warn)}
.tag.does_not_exist{border-color:var(--bad);color:var(--bad)}
.wrap{overflow-x:auto;margin:6px 0 4px}
table{border-collapse:collapse;font-size:13.5px;min-width:60%}
th,td{padding:5px 12px 5px 0;text-align:left;vertical-align:top;border-bottom:1px solid var(--rule)}
th{font-weight:600;color:var(--text-2);font-size:12.5px}
td.n{font-variant-numeric:tabular-nums;white-space:nowrap}
.note{color:var(--text-2);font-size:13px;margin:4px 0 14px;max-width:86ch}
.ok{color:var(--good);font-weight:600}.fail{color:var(--bad);font-weight:600}
nav ul{columns:2;padding-left:18px;margin:6px 0}
nav a{color:inherit}
figure{margin:12px 0 4px}
figcaption{font-size:13px;color:var(--text-2);margin-bottom:2px}
svg{width:100%;height:auto;max-width:780px;display:block}
svg .t1{fill:var(--text-1);font-size:12px}svg .t2{fill:var(--text-2);font-size:11.5px}
svg .num{font-variant-numeric:tabular-nums}
svg .grid{stroke:var(--rule);stroke-width:1}svg .axis{stroke:var(--text-2);stroke-width:1}
svg .whisker{stroke:var(--text-1);stroke-width:1.5;opacity:.75}
svg .s1{fill:var(--series-1)}svg .s2{fill:var(--series-2)}svg .s3{fill:var(--series-3)}
svg .band{opacity:.12}
svg .line{fill:none;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
svg .l1{stroke:var(--series-1)}svg .l2{stroke:var(--series-2)}svg .l3{stroke:var(--series-3)}
svg .dot{stroke:var(--surface);stroke-width:2}
pre{background:var(--surface-2);border:1px solid var(--rule);border-radius:8px;padding:12px 14px;overflow-x:auto;
font:12.5px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace;white-space:pre-wrap;word-break:break-word}
details{margin:8px 0}summary{cursor:pointer}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:18px}
@media (max-width:760px){.cols{grid-template-columns:1fr}nav ul{columns:1}}
"""


def outcome_to_dict(entry: dict, outcome, seconds: float = 0.0) -> dict:
    d = asdict(outcome) if is_dataclass(outcome) else dict(outcome)
    d.update(key=entry["key"], title=entry["title"], question=entry["question"], group=entry["group"],
             seconds=round(seconds, 1))
    return d


def _numeric(cell) -> bool:
    s = str(cell).strip()
    return bool(s) and (s[0].isdigit() or s[0] in "+-") and not any(c.isalpha() for c in s.split(" ")[0])


def _table(t: dict) -> str:
    head = "".join(f"<th>{escape(str(c))}</th>" for c in t["columns"])
    rows = []
    for r in t["rows"]:
        tds = []
        for c in r:
            s = str(c)
            cls = ' class="n"' if _numeric(c) else ""
            if s in ("found", "pass", "yes"):
                s = f'<span class="ok">{s}</span>'
            elif s in ("MISSED", "FAIL"):
                s = f'<span class="fail">{s}</span>'
            else:
                s = escape(s)
            tds.append(f"<td{cls}>{s}</td>")
        rows.append("<tr>" + "".join(tds) + "</tr>")
    note = f'<p class="note">{escape(t["note"])}</p>' if t.get("note") else ""
    return (f'<h3>{escape(t["title"])}</h3><div class="wrap"><table><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>{note}')


def _chart(c: dict) -> str:
    svg = chart_svg(c)
    if not svg:
        return ""
    unit = f" ({escape(c['unit'])})" if c.get("unit") else ""
    many = c.get("kind") == "lines" and len(c["series"]) > 1
    tail = "The intervals are in the table below." if many else "Thin lines and bands are 95% intervals."
    return f'<figure><figcaption>{escape(c["title"])}{unit}. {tail}</figcaption>{svg}</figure>'


def _section(e: dict) -> str:
    label = e.get("label", "exists_today")
    checks = e.get("checks") or []
    passed = sum(1 for c in checks if c["ok"])
    parts = [f'<section id="{escape(e["key"])}"><p class="group">{escape(e["group"])} · {escape(e["key"])}</p>',
             f'<h2>{escape(e["title"])}</h2><p>{escape(e["question"])}</p>',
             f'<p><span class="tag {label}">uses what {LABEL_TEXT.get(label, label)}</span>'
             f'<span class="tag">{e.get("decisions", 0):,} agent decisions</span>']
    if checks:
        cls = "ok" if passed == len(checks) else "fail"
        parts.append(f'<span class="tag"><span class="{cls}">{passed} of {len(checks)} checks pass</span></span>')
    parts.append("</p>")
    if e.get("how"):
        parts.append(f'<p class="sub">{escape(e["how"])}</p>')
    for c in e.get("charts") or []:
        parts.append(_chart(c))
    for t in e.get("tables") or []:
        parts.append(_table(t))
    failed = [c for c in checks if not c["ok"]]
    if failed:
        items = "".join(f"<li>{escape(c['name'])}: {escape(c['detail'])}</li>" for c in failed)
        parts.append(f'<div class="box alert"><strong>Checks that did not pass</strong><ul>{items}</ul></div>')
    for n in e.get("notes") or []:
        parts.append(f'<p class="note">{escape(n)}</p>')
    parts.append("</section>")
    return "".join(parts)


def results_hash(experiments: list) -> str:
    """A hash of every table in the run: two runs with the same hash found the same numbers."""
    h = hashlib.sha256()
    for e in experiments:
        h.update(json.dumps([e["key"], e.get("tables")], sort_keys=True, default=str).encode())
    return h.hexdigest()[:16]


def build_report(run: dict) -> str:
    meta, exps = run["meta"], run["experiments"]
    scripted = meta.get("planted", True)
    all_checks = [c for e in exps for c in (e.get("checks") or [])]
    ok = sum(1 for c in all_checks if c["ok"])
    decisions = sum(e.get("decisions", 0) for e in exps)
    toc, last = [], None
    for e in exps:
        if e["group"] != last:
            if last is not None:
                toc.append("</ul>")
            toc.append(f'<p class="group">{escape(e["group"])}</p><ul>')
            last = e["group"]
        toc.append(f'<li><a href="#{escape(e["key"])}">{escape(e["title"])}</a></li>')
    toc.append("</ul>")
    if scripted:
        warn = ("<strong>Read this first.</strong> The buyer agents in this run are scripted personas whose "
                "preferences were planted by hand. Every number below describes those invented personas in an "
                "invented market. It shows that the engine works and what each experiment will report; it is "
                "<strong>not a finding about real shopping agents</strong> and no number here may enter the "
                "product or a pitch. \"Recovered\" means the engine read back the value that was planted.")
    else:
        warn = ("<strong>Read this first.</strong> The buyer agents in this run are language models answering "
                "invented situations through an API. That is a lab result about those models on these prompts: "
                "not a live shopping product, not a general fact about agents. Rows marked \"does not exist "
                "yet\" are if-then statements about a world with different rules, not forecasts.")
    facts = [("agents", meta.get("agent", "")), ("evidence level", meta.get("evidence", "")),
             ("households per arm", meta.get("n")), ("days simulated", meta.get("horizon")),
             ("product", meta.get("category")), ("seed", meta.get("seed")),
             ("agent decisions", f"{decisions:,}"), ("checks passed", f"{ok} of {len(all_checks)}"),
             ("run time", f"{meta.get('seconds', 0)} s"), ("engine version", meta.get("version")),
             ("prompt version", meta.get("prompt_version")), ("results hash", results_hash(exps))]
    if meta.get("cost"):
        facts.append(("model spend", meta["cost"]))
    if meta.get("stopped"):
        facts.append(("stopped early", meta["stopped"]))
    fact_rows = "".join(f"<tr><th>{escape(str(k))}</th><td>{escape(str(v))}</td></tr>" for k, v in facts)
    examples = ""
    if run.get("examples"):
        blocks = []
        for ex in run["examples"]:
            blocks.append(f'<details><summary>{escape(ex["title"])}</summary><pre>{escape(ex["text"])}</pre></details>')
        examples = ('<section id="examples"><p class="group">examples</p><h2>What a decision and a life look like'
                    '</h2><p class="sub">The exact text an agent receives and what it answered, then one member\'s '
                    'life next to its twin.</p>' + "".join(blocks) + "</section>")
    body = "".join(_section(e) for e in exps)
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(meta.get("title", "simengine report"))}</title><style>{CSS}</style></head><body><main>
<h1>{escape(meta.get("title", "simengine report"))}</h1>
<p class="sub">A simulation of proactive commerce and proactive marketing: brands that start the conversation
with a buyer's agent, measured against a twin that lives the same life without it.</p>
<div class="box alert">{warn}</div>
<div class="cols"><div><h3>This run</h3><div class="wrap"><table><tbody>{fact_rows}</tbody></table></div></div>
<div><h3>How to read the labels</h3>
<p><span class="tag exists_today">exists today</span> every rule the result used runs on a platform today.</p>
<p><span class="tag protocol_draft">protocol draft</span> it used a rule that exists on paper only.</p>
<p><span class="tag does_not_exist">does not exist yet</span> it used a rule nobody has built. The result is "if, then".</p>
<p class="note">"Added profit" is always the member's profit minus its twin's profit. Amounts are in currency
units (dollars and cents of an invented market).</p></div></div>
<nav class="box"><strong>Contents</strong>{"".join(toc)}</nav>
{body}{examples}
</main></body></html>"""
