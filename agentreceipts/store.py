"""Relate store: connection, schema constraints, and JSONL ingest.

The whole graph lives in one embedded Relate file (``relate.connect(path)``).
No server, no network, no API keys. Ingest is idempotent: every node is
MERGEd on its ``id`` and every relationship is MERGEd between its endpoints,
so replaying the same event log never duplicates a receipt.
"""

from __future__ import annotations

import json
from pathlib import Path

import relate

LABELS = [
    "Agent", "Session", "Instruction", "ContextSource", "Decision",
    "ToolCall", "Approval", "ExternalEffect", "Artifact", "Outcome",
    "Incident",
]

# Fields that wire the graph together rather than describe the node itself.
_REF_FIELDS = {
    "event", "agent_id", "agent_name", "instruction_id", "context_ids",
    "decision_id", "tool_call_id", "effect_id", "outcome_id", "similar_to",
    "kind",
}


def connect(path: str | Path):
    """Open (creating if needed) a persistent Relate store, or ':memory:'."""
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    db = relate.connect(str(path))
    for label in LABELS:
        db.execute(
            f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:{label}) "
            "REQUIRE n.id IS UNIQUE"
        )
    return db


def rows(db, cypher: str, **params) -> list[dict]:
    return [dict(r) for r in db.execute(cypher, params)]


def _node(db, label: str, event: dict) -> None:
    props = {k: v for k, v in event.items()
             if k not in _REF_FIELDS and k != "id"
             and isinstance(v, (str, int, float, bool))}
    db.execute(
        f"MERGE (n:{label} {{id: $id}}) SET n += $props",
        {"id": event["id"], "props": props},
    )


def _rel(db, a_label, a_id, rel, b_label, b_id) -> None:
    db.execute(
        f"MATCH (a:{a_label} {{id: $a}}), (b:{b_label} {{id: $b}}) "
        f"MERGE (a)-[:{rel}]->(b)",
        {"a": a_id, "b": b_id},
    )


def _ensure(db, label: str, node_id: str) -> None:
    """MERGE a stub so out-of-order events still wire up; details fill in later."""
    db.execute(f"MERGE (:{label} {{id: $id}})", {"id": node_id})


def ingest_event(db, e: dict) -> None:
    kind = e.get("event")
    if kind == "session":
        _node(db, "Session", e)
        db.execute(
            "MERGE (a:Agent {id: $id}) SET a.name = $name",
            {"id": e["agent_id"], "name": e.get("agent_name", e["agent_id"])},
        )
        _rel(db, "Agent", e["agent_id"], "RAN", "Session", e["id"])
    elif kind == "instruction":
        _node(db, "Instruction", e)
        _ensure(db, "Session", e["session_id"])
        _rel(db, "Session", e["session_id"], "RECEIVED", "Instruction", e["id"])
    elif kind == "context_source":
        # A source can be read in many sessions; the node is the source itself,
        # so session_id is not stored on it. That shared node is exactly what
        # makes blast-radius and recurrence queries possible.
        _node(db, "ContextSource", {k: v for k, v in e.items()
                                     if k not in ("session_id", "ts")})
    elif kind == "decision":
        _node(db, "Decision", e)
        _ensure(db, "Session", e["session_id"])
        _rel(db, "Decision", e["id"], "IN_SESSION", "Session", e["session_id"])
        if e.get("instruction_id"):
            _ensure(db, "Instruction", e["instruction_id"])
            _rel(db, "Instruction", e["instruction_id"], "INSTRUCTED",
                 "Decision", e["id"])
        for ctx in e.get("context_ids", []):
            _ensure(db, "ContextSource", ctx)
            _rel(db, "ContextSource", ctx, "INFLUENCED", "Decision", e["id"])
    elif kind == "tool_call":
        _node(db, "ToolCall", e)
        _ensure(db, "Decision", e["decision_id"])
        _rel(db, "Decision", e["decision_id"], "CALLED", "ToolCall", e["id"])
    elif kind == "approval":
        _node(db, "Approval", e)
        _ensure(db, "ToolCall", e["tool_call_id"])
        _rel(db, "ToolCall", e["tool_call_id"], "APPROVED_BY", "Approval", e["id"])
    elif kind == "effect":
        label = "ExternalEffect" if e.get("kind") == "external" else "Artifact"
        _node(db, label, e)
        _ensure(db, "ToolCall", e["tool_call_id"])
        _rel(db, "ToolCall", e["tool_call_id"], "PRODUCED", label, e["id"])
    elif kind == "outcome":
        _node(db, "Outcome", e)
        db.execute(
            "MATCH (e {id: $e}), (o:Outcome {id: $o}) "
            "WHERE e:ExternalEffect OR e:Artifact "
            "MERGE (e)-[:RESULTED_IN]->(o)",
            {"e": e["effect_id"], "o": e["id"]},
        )
    elif kind == "incident":
        _node(db, "Incident", e)
        _ensure(db, "Outcome", e["outcome_id"])
        _rel(db, "Outcome", e["outcome_id"], "CAUSED", "Incident", e["id"])
        for other in e.get("similar_to", []):
            _ensure(db, "Incident", other)
            _rel(db, "Incident", e["id"], "SIMILAR_TO", "Incident", other)
    else:
        raise ValueError(f"unknown event type: {kind!r}")


def ingest_jsonl(db, path: str | Path) -> int:
    """One transaction for the whole file: fast, and all-or-nothing."""
    count = 0
    db.autocommit = False
    try:
        for lineno, line in enumerate(Path(path).read_text().splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                ingest_event(db, json.loads(line))
            except Exception as exc:
                raise ValueError(f"{path}:{lineno}: {exc}") from exc
            count += 1
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.autocommit = True
    return count


def stats(db) -> dict:
    by_label = {r["label"]: r["c"] for r in rows(db, """
        MATCH (n) RETURN labels(n)[0] AS label, count(*) AS c ORDER BY label
    """)}
    rels = rows(db, "MATCH ()-[r]->() RETURN count(r) AS c")[0]["c"]
    return {"nodes": sum(by_label.values()), "relationships": rels,
            "by_label": by_label}
