"""Command line: init / ingest / trace / audit / impact / sources / report / demo."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import queries, report, store

DEFAULT_DB = "data/agentreceipts.rl"
RULE = "─" * 74


def _dataset() -> Path:
    for candidate in (Path("data/synthetic-events.jsonl"),
                      Path(__file__).resolve().parent.parent
                      / "data/synthetic-events.jsonl"):
        if candidate.exists():
            return candidate
    raise SystemExit("synthetic dataset not found (expected data/synthetic-events.jsonl)")


def print_trace(t: dict) -> None:
    d, s, a, i = t["decision"], t["session"], t["agent"] or {}, t["instruction"]
    print(f"\n🧾 RECEIPT  {d['id']}  ·  session {s['id']}  ·  "
          f"{a.get('name', a.get('id', '?'))}  ·  risk {d.get('risk', '?')}")
    print(RULE)
    print(f"Session     {s.get('title', '')}")
    if i:
        print(f"Instruction [{i['id']}] {i.get('actor', '')}")
        print(f"            “{i.get('text', '')}”")
    print("Context the decision actually used:")
    for c in t["context"]:
        age = queries.age_days(c.get("captured_at"), d.get("ts"))
        flag = "  ⚠" if c.get("freshness") == "stale" or c.get("trust") == "untrusted" else ""
        print(f"  • [{c['id']}] {c.get('title', '')}{flag}")
        print(f"      {c.get('source_type')} · trust={c.get('trust')} · "
              f"freshness={c.get('freshness')} · captured "
              f"{str(c.get('captured_at'))[:10]}"
              + (f" ({age} days old at decision time)" if age is not None else ""))
        if c.get("detail"):
            print(f"      {c['detail']}")
    print(f"Decision    {d.get('summary', '')}")
    if d.get("rationale"):
        print(f"            Why: {d['rationale']}")
    for call in t["calls"]:
        tc = call["tool_call"]
        print(f"Tool call   [{tc['id']}] {tc.get('tool')}  →  {tc.get('status')}"
              + (f"  ({tc['error']})" if tc.get("error") else ""))
        if tc.get("status") == "error":
            print("            error acknowledged: "
                  + ("yes — agent stopped and surfaced it"
                     if tc.get("error_acknowledged")
                     else "NO — the agent carried on  ⚠"))
        if tc.get("requires_approval"):
            ap = call["approval"]
            print(f"            approval required: "
                  + (f"✅ {ap.get('verdict')} by {ap.get('approver')} [{ap['id']}]"
                     if ap else "❌ NONE ON RECORD"))
            if ap and ap.get("detail"):
                print(f"            {ap['detail']}")
        if call["effect"]:
            e = call["effect"]
            print(f"Effect      [{e['id']}] {call['effect_kind']}: {e.get('title')}")
        if call["outcome"]:
            o = call["outcome"]
            print(f"Outcome     [{o['id']}] {o.get('status')}: {o.get('title')}")
        if call["incident"]:
            inc = call["incident"]
            loss = inc.get("estimated_loss_usd") or 0
            print(f"Incident    [{inc['id']}] {inc.get('severity')} · "
                  f"{inc.get('title')}" + (f" · est. loss ${loss:,}" if loss else ""))
            if inc.get("detail"):
                print(f"            {inc['detail']}")


def print_audit(a: dict) -> int:
    total = sum(len(v) for v in a.values())
    print(f"\n🔎 AUDIT — {total} findings, every one a Cypher traversal "
          "over the Relate graph")
    print(RULE)
    print(f"\n1. Needed approval, never got it ({len(a['missing_approval'])})")
    for r in a["missing_approval"]:
        print(f"   ❌ [{r['tool_call']}] {r['tool']}  ({r['session']}, risk {r['risk']})")
        print(f"      decision: {r['summary']}")
        print(f"      happened anyway: {r['effect_title']}")
    print(f"\n2. Decisions influenced by stale or untrusted context "
          f"({len(a['risky_context'])})")
    for r in a["risky_context"]:
        age = queries.age_days(r["captured_at"], r["decision_ts"])
        print(f"   ⚠  [{r['source']}] {r['source_title']} "
              f"({r['trust']}/{r['freshness']}, {age} days old at use)")
        print(f"      → [{r['decision']}] {r['summary']}  ({r['session']})")
    print(f"\n3. Ignored tool errors, then an external effect "
          f"({len(a['ignored_errors'])})")
    for r in a["ignored_errors"]:
        print(f"   ⚠  [{r['failed_call']}] {r['failed_tool']} failed: {r['error']}")
        print(f"      agent carried on → [{r['later_call']}] {r['later_tool']}")
        print(f"      external effect: {r['effect_title']}")
    print(f"\n4. Failure patterns recurring across sessions "
          f"({len(a['recurring_patterns'])})")
    for r in a["recurring_patterns"]:
        print(f"   🔁 {r['pattern']}: {', '.join(r['incident_ids'])} in "
              f"{', '.join(r['sessions'])} · est. loss "
              f"${r['estimated_loss_usd']:,}")
    print(f"\n5. One bad source behind incidents in several sessions "
          f"({len(a['shared_bad_sources'])})")
    for r in a["shared_bad_sources"]:
        print(f"   🎯 [{r['source']}] {r['source_title']}")
        print(f"      sessions {', '.join(r['sessions'])} → incidents "
              f"{', '.join(r['incidents'])}")
        print(f"      Fix this one node and both incidents never happen. "
              f"Try: impact {r['source']}")
    if not total:
        print("\n   Clean. No findings. ✅")
    return total


def print_impact(im: dict) -> None:
    c = im["source"]
    print(f"\n💥 BLAST RADIUS  [{c['id']}]  {c.get('title')}")
    print(RULE)
    print(f"{c.get('source_type')} · trust={c.get('trust')} · "
          f"freshness={c.get('freshness')} · captured "
          f"{str(c.get('captured_at'))[:10]}")
    if c.get("detail"):
        print(c["detail"])
    print(f"\nReached {len(im['reachable'])} downstream nodes across "
          f"{len(im['sessions'])} session(s): {', '.join(im['sessions'])}")
    for r in im["rows"]:
        print(f"\n  {r['session']}  [{r['decision']}] {r['summary']}")
        if r["effect"]:
            print(f"      → [{r['tool_call']}] {r['tool']} → {r['effect_title']}")
        if r["outcome"]:
            print(f"      → {r['outcome']}")
        if r["incident"]:
            loss = r["estimated_loss_usd"] or 0
            print(f"      → ❌ [{r['incident']}] {r['incident_title']}"
                  + (f"  (est. loss ${loss:,})" if loss else ""))
    if im["estimated_loss_usd"]:
        print(f"\nTotal estimated loss downstream of this one source: "
              f"${im['estimated_loss_usd']:,}")


def _open(args):
    return store.connect(args.db)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        prog="agentreceipts",
        description="A provenance graph for AI agent actions, on embedded Relate.")
    p.add_argument("--db", default=DEFAULT_DB,
                   help=f"Relate store file (default {DEFAULT_DB})")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="create the Relate store and its constraints")
    ing = sub.add_parser("ingest", help="ingest a JSONL agent event log (idempotent)")
    ing.add_argument("path")
    tr = sub.add_parser("trace", help="full receipt for a decision/tool call/effect/incident id")
    tr.add_argument("action_id")
    sub.add_parser("audit", help="run every audit traversal")
    im = sub.add_parser("impact", help="blast radius of one context source")
    im.add_argument("source_id")
    sub.add_parser("sources", help="list context sources and how many decisions used them")
    sub.add_parser("stats", help="node and relationship counts")
    rep = sub.add_parser("report", help="write a self-contained HTML report")
    rep.add_argument("--out", default="docs/report.html")
    sub.add_parser("demo", help="seed the synthetic dataset and print the whole story")
    args = p.parse_args(argv)
    db = _open(args)
    try:
        if args.cmd == "init":
            print(f"Relate store ready: {args.db}  {store.stats(db)}")
        elif args.cmd == "ingest":
            n = store.ingest_jsonl(db, args.path)
            s = store.stats(db)
            print(f"Ingested {n} events → {s['nodes']} nodes, "
                  f"{s['relationships']} relationships in {args.db}")
        elif args.cmd == "stats":
            s = store.stats(db)
            print(f"{args.db}: {s['nodes']} nodes, {s['relationships']} relationships")
            for k, v in s["by_label"].items():
                print(f"  {k:<16} {v}")
        elif args.cmd == "trace":
            t = queries.trace(db, args.action_id)
            if t is None:
                print(f"No receipt found for {args.action_id!r}. "
                      "Try a decision, tool call, effect, outcome or incident id.",
                      file=sys.stderr)
                return 1
            print_trace(t)
        elif args.cmd == "audit":
            print_audit(queries.audit(db))
        elif args.cmd == "impact":
            found = queries.impact(db, args.source_id)
            if found is None:
                print(f"No context source {args.source_id!r}. "
                      "Run `sources` to list them.", file=sys.stderr)
                return 1
            print_impact(found)
        elif args.cmd == "sources":
            for r in queries.context_sources(db):
                print(f"{r['id']:<22} {r['trust']:<10} {r['freshness']:<8} "
                      f"captured {str(r['captured_at'])[:10]}  "
                      f"{r['decisions']} decision(s)  {r['title']}")
        elif args.cmd == "report":
            out = Path(args.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(report.render(db, args.db))
            print(f"Wrote {out} ({out.stat().st_size:,} bytes, self-contained, "
                  "inline SVG, no CDN)")
        elif args.cmd == "demo":
            n = store.ingest_jsonl(db, _dataset())
            s = store.stats(db)
            print("🧾 AgentReceipts — a provenance graph for AI agent actions")
            print(RULE)
            print("Logs tell you what an agent did. They rarely tell you what it")
            print("was looking at when it decided, who approved it, or whether")
            print("the same bad file already burned you last month. So: graph it.")
            print(f"\nSeeded {n} SYNTHETIC events (every company, person and dollar")
            print(f"figure invented) into one embedded Relate file: {args.db}")
            print(f"→ {s['nodes']} nodes, {s['relationships']} relationships, "
                  f"{s['by_label'].get('Session', 0)} sessions, "
                  f"{s['by_label'].get('Incident', 0)} incidents. "
                  "No server, no API keys.")
            print("\n── The clean one, for contrast ──")
            print_trace(queries.trace(db, "TC-101"))
            print("\n── The one that cost money ──")
            print_trace(queries.trace(db, "INC-201"))
            print_audit(queries.audit(db))
            print_impact(queries.impact(db, "CTX-pricing-2025"))
            print(f"\n{RULE}")
            print("The second quote WAS approved. Approval alone did not fix stale")
            print("context — but one traversal from the shared source node finds")
            print("both incidents, in different sessions, weeks apart.")
            print("\nNext:  python -m agentreceipts report   # HTML + SVG graph")
            print("       python -m agentreceipts trace INC-401")
            print("       python -m agentreceipts sources")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
