"""The questions AgentReceipts exists to answer, each as real Cypher.

Every finding below is produced by a traversal over the Relate graph, not by
scanning logs in Python. The Cypher is kept in named constants so the README,
the HTML report, and the tests all show/run exactly the same queries.
"""

from __future__ import annotations

from datetime import datetime

from .store import rows

# --- Audit queries -----------------------------------------------------------

MISSING_APPROVAL = """
MATCH (d:Decision)-[:CALLED]->(t:ToolCall)
WHERE t.requires_approval = true
  AND NOT EXISTS { (t)-[:APPROVED_BY]->(:Approval) }
OPTIONAL MATCH (t)-[:PRODUCED]->(e)
RETURN t.id AS tool_call, t.tool AS tool, t.session_id AS session,
       d.id AS decision, d.summary AS summary, d.risk AS risk,
       e.id AS effect, e.title AS effect_title, labels(e)[0] AS effect_kind
ORDER BY t.id
"""

RISKY_CONTEXT = """
MATCH (c:ContextSource)-[:INFLUENCED]->(d:Decision)
WHERE c.freshness = 'stale' OR c.trust = 'untrusted'
RETURN c.id AS source, c.title AS source_title, c.source_type AS source_type,
       c.trust AS trust, c.freshness AS freshness, c.captured_at AS captured_at,
       d.id AS decision, d.summary AS summary, d.session_id AS session,
       d.ts AS decision_ts, d.risk AS risk
ORDER BY d.ts
"""

IGNORED_ERRORS = """
MATCH (d:Decision)-[:CALLED]->(bad:ToolCall),
      (d)-[:CALLED]->(later:ToolCall)-[:PRODUCED]->(e:ExternalEffect)
WHERE bad.status = 'error'
  AND coalesce(bad.error_acknowledged, false) = false
  AND bad.ts < later.ts
RETURN bad.id AS failed_call, bad.tool AS failed_tool, bad.error AS error,
       d.id AS decision, d.session_id AS session,
       later.id AS later_call, later.tool AS later_tool,
       e.id AS effect, e.title AS effect_title
ORDER BY bad.id
"""

RECURRING_PATTERNS = """
MATCH (i:Incident)
WITH i.pattern_key AS pattern, collect(i) AS incidents
WHERE size(incidents) > 1
RETURN pattern,
       [x IN incidents | x.id] AS incident_ids,
       [x IN incidents | x.session_id] AS sessions,
       [x IN incidents | x.title] AS titles,
       reduce(total = 0, x IN incidents | total + coalesce(x.estimated_loss_usd, 0))
           AS estimated_loss_usd
ORDER BY pattern
"""

SHARED_BAD_SOURCES = """
MATCH (c:ContextSource)-[:INFLUENCED]->(d:Decision)
      -[:CALLED]->(:ToolCall)-[:PRODUCED]->()
      -[:RESULTED_IN]->(:Outcome)-[:CAUSED]->(i:Incident)
WITH c, collect(DISTINCT d.session_id) AS sessions,
     collect(DISTINCT i.id) AS incidents
WHERE size(sessions) > 1
RETURN c.id AS source, c.title AS source_title, c.freshness AS freshness,
       c.trust AS trust, sessions, incidents
ORDER BY c.id
"""

AUDIT_QUERIES = {
    "missing_approval": MISSING_APPROVAL,
    "risky_context": RISKY_CONTEXT,
    "ignored_errors": IGNORED_ERRORS,
    "recurring_patterns": RECURRING_PATTERNS,
    "shared_bad_sources": SHARED_BAD_SOURCES,
}


def audit(db) -> dict[str, list[dict]]:
    return {name: rows(db, cypher) for name, cypher in AUDIT_QUERIES.items()}


# --- Trace: one receipt, end to end ------------------------------------------

def find_decision(db, any_id: str) -> str | None:
    """Accept a decision, tool call, effect, outcome, or incident id."""
    found = rows(db, """
        MATCH (d:Decision)
        WHERE d.id = $id
           OR EXISTS { (d)-[:CALLED]->(:ToolCall {id: $id}) }
           OR EXISTS { (d)-[:CALLED]->(:ToolCall)-[:PRODUCED]->({id: $id}) }
           OR EXISTS { (d)-[:CALLED]->(:ToolCall)-[:PRODUCED]->()
                       -[:RESULTED_IN]->(:Outcome {id: $id}) }
           OR EXISTS { (d)-[:CALLED]->(:ToolCall)-[:PRODUCED]->()
                       -[:RESULTED_IN]->(:Outcome)-[:CAUSED]->(:Incident {id: $id}) }
        RETURN d.id AS id
    """, id=any_id)
    return found[0]["id"] if found else None


def trace(db, any_id: str) -> dict | None:
    decision_id = find_decision(db, any_id)
    if decision_id is None:
        return None
    head = rows(db, """
        MATCH (d:Decision {id: $id})-[:IN_SESSION]->(s:Session)
        OPTIONAL MATCH (a:Agent)-[:RAN]->(s)
        OPTIONAL MATCH (i:Instruction)-[:INSTRUCTED]->(d)
        RETURN properties(d) AS decision, properties(s) AS session,
               properties(a) AS agent, properties(i) AS instruction
    """, id=decision_id)[0]
    context = rows(db, """
        MATCH (c:ContextSource)-[:INFLUENCED]->(:Decision {id: $id})
        RETURN properties(c) AS c ORDER BY c.id
    """, id=decision_id)
    calls = rows(db, """
        MATCH (:Decision {id: $id})-[:CALLED]->(t:ToolCall)
        OPTIONAL MATCH (t)-[:APPROVED_BY]->(ap:Approval)
        OPTIONAL MATCH (t)-[:PRODUCED]->(e)
        OPTIONAL MATCH (e)-[:RESULTED_IN]->(o:Outcome)
        OPTIONAL MATCH (o)-[:CAUSED]->(inc:Incident)
        RETURN properties(t) AS tool_call, properties(ap) AS approval,
               properties(e) AS effect, labels(e)[0] AS effect_kind,
               properties(o) AS outcome, properties(inc) AS incident
        ORDER BY t.ts
    """, id=decision_id)
    return {**head, "context": [r["c"] for r in context], "calls": calls}


# --- Impact: blast radius of one context source ------------------------------

IMPACT = """
MATCH (c:ContextSource {id: $id})-[:INFLUENCED]->(d:Decision)
OPTIONAL MATCH (d)-[:CALLED]->(t:ToolCall)-[:PRODUCED]->(e)
OPTIONAL MATCH (e)-[:RESULTED_IN]->(o:Outcome)
OPTIONAL MATCH (o)-[:CAUSED]->(i:Incident)
RETURN d.id AS decision, d.summary AS summary, d.session_id AS session,
       d.ts AS decision_ts, t.id AS tool_call, t.tool AS tool,
       e.id AS effect, e.title AS effect_title, labels(e)[0] AS effect_kind,
       o.title AS outcome, i.id AS incident, i.title AS incident_title,
       i.severity AS severity, i.estimated_loss_usd AS estimated_loss_usd
ORDER BY d.ts
"""

REACHABLE = """
MATCH (c:ContextSource {id: $id})
      -[:INFLUENCED|CALLED|PRODUCED|RESULTED_IN|CAUSED|APPROVED_BY*1..6]->(n)
RETURN DISTINCT labels(n)[0] AS label, n.id AS id
ORDER BY label, id
"""


def impact(db, source_id: str) -> dict | None:
    src = rows(db, "MATCH (c:ContextSource {id: $id}) RETURN properties(c) AS c",
               id=source_id)
    if not src:
        return None
    downstream = rows(db, IMPACT, id=source_id)
    reachable = rows(db, REACHABLE, id=source_id)
    incidents = {r["incident"]: r for r in downstream if r["incident"]}
    return {
        "source": src[0]["c"],
        "rows": downstream,
        "reachable": reachable,
        "sessions": sorted({r["session"] for r in downstream}),
        "decisions": sorted({r["decision"] for r in downstream}),
        "incidents": sorted(incidents),
        "estimated_loss_usd": sum(r["estimated_loss_usd"] or 0
                                  for r in incidents.values()),
    }


def context_sources(db) -> list[dict]:
    return rows(db, """
        MATCH (c:ContextSource)
        OPTIONAL MATCH (c)-[:INFLUENCED]->(d:Decision)
        RETURN c.id AS id, c.title AS title, c.trust AS trust,
               c.freshness AS freshness, c.captured_at AS captured_at,
               count(DISTINCT d) AS decisions
        ORDER BY c.id
    """)


def incidents(db) -> list[dict]:
    return rows(db, """
        MATCH (i:Incident) RETURN properties(i) AS i ORDER BY i.ts
    """)


def graph(db) -> tuple[list[dict], list[dict]]:
    nodes = rows(db, """
        MATCH (n) RETURN labels(n)[0] AS label, n.id AS id,
               coalesce(n.title, n.summary, n.tool, n.approver, n.name, n.text, n.id) AS title,
               coalesce(n.session_id, '') AS session, coalesce(n.ts, '') AS ts
        ORDER BY ts, id
    """)
    edges = rows(db, """
        MATCH (a)-[r]->(b)
        RETURN a.id AS a, type(r) AS rel, b.id AS b ORDER BY a, rel, b
    """)
    return nodes, edges


def age_days(captured_at: str | None, at: str | None) -> int | None:
    if not captured_at or not at:
        return None
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    try:
        delta = datetime.strptime(at, fmt) - datetime.strptime(captured_at, fmt)
    except ValueError:
        return None
    return max(delta.days, 0)
