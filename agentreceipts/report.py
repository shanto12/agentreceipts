"""Self-contained HTML report: inline SVG graph, no CDN, no JavaScript."""

from __future__ import annotations

import html
from collections import defaultdict

from . import queries, store

COLORS = {
    "Agent": "#5b5bd6", "Session": "#5b5bd6", "Instruction": "#0e7490",
    "ContextSource": "#b45309", "Decision": "#15803d", "ToolCall": "#1d4ed8",
    "Approval": "#0f766e", "ExternalEffect": "#b91c1c", "Artifact": "#7c3aed",
    "Outcome": "#374151", "Incident": "#dc2626",
}
COLUMNS = ["Session", "Instruction", "ContextSource", "Decision", "ToolCall",
           "Approval", "Effect", "Outcome", "Incident"]


def _column(label: str) -> str:
    return {"Agent": "Session", "ExternalEffect": "Effect",
            "Artifact": "Effect"}.get(label, label)


def svg_graph(nodes: list[dict], edges: list[dict]) -> str:
    session_of = {n["id"]: n["session"] for n in nodes if n["session"]}
    session_of.update({n["id"]: n["id"] for n in nodes if n["label"] == "Session"})
    session_of.update({n["id"]: "~" for n in nodes if n["label"] == "Agent"})
    for n in nodes:  # a shared source sorts with the first decision it touched
        if n["id"] not in session_of:
            touched = [session_of[e["b"]] for e in edges
                       if e["a"] == n["id"] and e["b"] in session_of]
            session_of[n["id"]] = min(touched) if touched else ""
    by_col: dict[str, list[dict]] = defaultdict(list)
    for n in nodes:
        by_col[_column(n["label"])].append(n)
    col_w, row_h, top = 186, 72, 56
    width = col_w * len(COLUMNS) + 20
    height = top + row_h * max(len(v) for v in by_col.values()) + 20
    pos: dict[str, tuple[int, int]] = {}
    parts = [f'<svg viewBox="0 0 {width} {height}" width="100%" '
             f'role="img" aria-label="AgentReceipts provenance graph">']
    for i, col in enumerate(COLUMNS):
        x = 10 + i * col_w
        parts.append(f'<text x="{x + 82}" y="28" text-anchor="middle" '
                     f'class="col">{col}</text>')
        ordered = sorted(by_col[col],
                         key=lambda n: (session_of[n["id"]], n["ts"], n["id"]))
        for j, n in enumerate(ordered):
            pos[n["id"]] = (x, top + j * row_h)
    for e in edges:
        if e["rel"] == "IN_SESSION":  # already implied by Session-[:RECEIVED]->Instruction
            continue
        if e["a"] not in pos or e["b"] not in pos:
            continue
        (x1, y1), (x2, y2) = pos[e["a"]], pos[e["b"]]
        x1, y1, y2 = x1 + 164, y1 + 22, y2 + 22
        if x2 < x1:  # back-edge (e.g. SIMILAR_TO): bow it underneath
            d = (f"M{x1 - 82},{y1 + 22} C{x1 - 82},{y1 + 58} "
                 f"{x2 + 82},{y2 + 58} {x2 + 82},{y2 + 22}")
        else:
            mid = (x1 + x2) // 2
            d = f"M{x1},{y1} C{mid},{y1} {mid},{y2} {x2},{y2}"
        parts.append(f'<path d="{d}" class="edge"><title>'
                     f'{html.escape(e["a"])} -[:{e["rel"]}]-&gt; '
                     f'{html.escape(e["b"])}</title></path>')
    for n in nodes:
        x, y = pos[n["id"]]
        color = COLORS.get(n["label"], "#374151")
        raw = str(n["title"])
        title = html.escape(raw)
        short = html.escape(raw if len(raw) <= 30 else raw[:29] + "…")
        parts.append(
            f'<g><title>{html.escape(n["label"])} {html.escape(n["id"])} — {title}</title>'
            f'<rect x="{x}" y="{y}" width="164" height="44" rx="9" fill="white" '
            f'stroke="{color}" stroke-width="2"/>'
            f'<rect x="{x}" y="{y}" width="6" height="44" rx="3" fill="{color}"/>'
            f'<text x="{x + 14}" y="{y + 19}" class="nid">{html.escape(n["id"])}</text>'
            f'<text x="{x + 14}" y="{y + 35}" class="ntitle">{short}</text></g>'
        )
    parts.append("</svg>")
    return "".join(parts)


def _table(headers, rows_):
    if not rows_:
        return "<p class='clean'>No findings. ✅</p>"
    head = "".join(f"<th>{h}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{html.escape(str(c))}</td>"
                                     for c in r) + "</tr>" for r in rows_)
    return f"<table><tr>{head}</tr>{body}</table>"


def render(db, store_path: str = "") -> str:
    s, a = store.stats(db), queries.audit(db)
    nodes, edges = queries.graph(db)
    findings = sum(len(v) for v in a.values())
    money = lambda n: f"${n:,.0f}"  # noqa: E731
    sections = [
        ("1 · Actions that needed approval and never got it",
         _table(["Tool call", "Tool", "Decision", "What happened anyway"],
                [(r["tool_call"], r["tool"], f'{r["decision"]} — {r["summary"]}',
                  r["effect_title"] or "—") for r in a["missing_approval"]])),
        ("2 · Decisions influenced by stale or untrusted context",
         _table(["Source", "Trust / freshness", "Age at use", "Decision"],
                [(f'{r["source"]} — {r["source_title"]}',
                  f'{r["trust"]} / {r["freshness"]}',
                  f'{queries.age_days(r["captured_at"], r["decision_ts"])} days',
                  f'{r["decision"]} — {r["summary"]}')
                 for r in a["risky_context"]])),
        ("3 · Ignored tool errors followed by an external effect",
         _table(["Failed call", "Error", "Then the agent…", "External effect"],
                [(f'{r["failed_call"]} {r["failed_tool"]}', r["error"],
                  f'{r["later_call"]} {r["later_tool"]}', r["effect_title"])
                 for r in a["ignored_errors"]])),
        ("4 · Failure patterns that recur across sessions",
         _table(["Pattern", "Incidents", "Sessions", "Estimated loss"],
                [(r["pattern"], ", ".join(r["incident_ids"]),
                  ", ".join(r["sessions"]), money(r["estimated_loss_usd"]))
                 for r in a["recurring_patterns"]])),
        ("5 · One bad source behind incidents in several sessions",
         _table(["Source", "Freshness / trust", "Sessions", "Incidents"],
                [(f'{r["source"]} — {r["source_title"]}',
                  f'{r["freshness"]} / {r["trust"]}', ", ".join(r["sessions"]),
                  ", ".join(r["incidents"])) for r in a["shared_bad_sources"]])),
    ]
    body = "".join(f"<h2>{t}</h2>{c}" for t, c in sections)
    cypher = "".join(
        f"<h3>{name}</h3><pre>{html.escape(q.strip())}</pre>"
        for name, q in queries.AUDIT_QUERIES.items())
    labels = " · ".join(f"{k} {v}" for k, v in s["by_label"].items())
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AgentReceipts — provenance report</title><style>
body{{font-family:system-ui,-apple-system,Segoe UI,sans-serif;margin:0;background:#f6f7f9;color:#111827}}
main{{max-width:1180px;margin:0 auto;padding:36px 24px 64px}}
h1{{font-size:34px;margin:0 0 6px}} h2{{font-size:19px;margin:34px 0 10px}}
h3{{font-size:14px;margin:18px 0 6px;color:#374151}} .sub{{color:#4b5563;font-size:16px}}
.cards{{display:flex;gap:14px;flex-wrap:wrap;margin:22px 0}}
.card{{background:white;border:1px solid #e5e7eb;border-radius:14px;padding:16px 20px;min-width:140px}}
.card b{{font-size:30px;display:block}} .card span{{color:#6b7280;font-size:13px}}
.card.bad b{{color:#dc2626}}
table{{border-collapse:collapse;background:white;width:100%;border:1px solid #e5e7eb;border-radius:12px;overflow:hidden}}
th,td{{text-align:left;padding:10px 12px;font-size:14px;border-bottom:1px solid #f0f1f4;vertical-align:top}}
th{{background:#111827;color:white;font-weight:600}}
pre{{background:#111827;color:#d1fae5;padding:16px;border-radius:12px;overflow:auto;font-size:12.5px;line-height:1.5}}
.graph{{background:white;border:1px solid #e5e7eb;border-radius:16px;padding:10px;overflow-x:auto}}
.edge{{fill:none;stroke:#9ca3af;stroke-width:1.4;opacity:.75}}
.col{{font-size:13px;font-weight:700;fill:#6b7280;letter-spacing:.04em}}
.nid{{font-size:12.5px;font-weight:700;fill:#111827}} .ntitle{{font-size:10px;fill:#6b7280}}
.clean{{color:#15803d}} footer{{color:#6b7280;font-size:13px;margin-top:40px;line-height:1.6}}
code{{background:#eef2ff;padding:1px 6px;border-radius:6px}}
</style></head><body><main>
<h1>🧾 AgentReceipts</h1>
<p class="sub">Every AI agent action gets a receipt you can traverse — instruction,
context, decision, tool call, approval, effect, outcome. One embedded
<a href="https://neo4j.com">Relate</a> graph file, queried with Cypher.
Hover any node or edge for detail.</p>
<div class="cards">
<div class="card"><b>{s['nodes']}</b><span>nodes</span></div>
<div class="card"><b>{s['relationships']}</b><span>relationships</span></div>
<div class="card"><b>{s['by_label'].get('Session', 0)}</b><span>agent sessions</span></div>
<div class="card bad"><b>{s['by_label'].get('Incident', 0)}</b><span>incidents</span></div>
<div class="card bad"><b>{findings}</b><span>audit findings</span></div>
</div>
<p class="sub">{html.escape(labels)}</p>
<h2>The provenance graph</h2>
<div class="graph">{svg_graph(nodes, edges)}</div>
{body}
<h2>The Cypher behind every finding</h2>
<p class="sub">Run against the embedded Relate store
<code>{html.escape(store_path or 'data/agentreceipts.rl')}</code> — no server,
no API keys. Reproduce with <code>python -m agentreceipts audit</code>.</p>
{cypher}
<footer>Synthetic demo data: every company, person, order and dollar figure is
invented. Built on Dec 11, 2026 during the Relate by Neo4j Hackathon contest
period with significant AI assistance (Muse, an AI agent, wrote most of the
code and docs under Shanto Mathew's standing hackathon directive). Relate is
Apache-2.0; this project is MIT.</footer>
</main></body></html>
"""
