# 🧾 AgentReceipts — a provenance graph for AI agent actions

**Logs tell you what an agent did. AgentReceipts tells you what it was looking
at when it decided, who approved it, which tool error it walked past, and
whether the same bad file already burned you last month.**

Every agent action becomes a receipt in one embedded
[Relate by Neo4j](https://neo4j.com) graph file — instruction → context →
decision → tool call → approval → effect → outcome → incident — and the
interesting questions turn into Cypher traversals instead of log archaeology.

![AgentReceipts report: provenance graph and audit findings](docs/report.png)

> **AI disclosure, up front.** Built on Dec 11, 2026 during the Relate by
> Neo4j Hackathon contest period with significant AI assistance (Muse, an
> AI agent, wrote most of the code and docs under Shanto Mathew's standing
> hackathon directive); synthetic data; Relate Apache-2.0. This project is
> itself an argument for the product: an agent did the work, and you deserve
> a receipt that says so. See [AI disclosure](#ai-disclosure) for the full
> statement. No part of this was hand-coded by a human, and nothing here
> claims otherwise.

## The 30-second story

The bundled synthetic dataset has 5 agent sessions and 3 incidents. The one
that matters:

1. **Nov 18** — an ops agent quotes a renewal from `pricing-2025.csv`, a file
   exported **90 days earlier** that still contains a retired 30% discount.
   The CRM tier check that would have caught it returns `503`. The agent
   carries on, sends a binding quote with **no approval**, and the customer
   accepts within the hour. **$7,600 gone.**
2. **Dec 2** — a different session, a different customer, **the same file**.
   This time a human *does* approve the send — but the approval card never
   showed the file's age. **Another $9,200.**

In logs those are two unrelated incidents weeks apart. In the graph they are
one shared `ContextSource` node with two incident paths hanging off it, and
`impact CTX-pricing-2025` finds both in a single traversal:
**$16,800 downstream of one node. Fix that node, prevent the next incident.**

The dataset also includes the contrasts an audit must *not* flag: a clean
approved refund on fresh context, and a calendar error the agent acknowledged
and stopped for — plus a near miss where an untrusted scraped web page talks a
research agent into exporting a contact list.

## Quickstart (< 2 minutes)

Requires Python 3.10+. No server, no account, no API keys.

```bash
git clone https://github.com/shanto12/agentreceipts && cd agentreceipts
pip install relate-db
python -m agentreceipts demo
```

That seeds the synthetic events into `data/agentreceipts.rl` (a single
embedded Relate file — the repo also ships one pre-built, so you can query
before ingesting anything) and prints the whole story: a clean receipt, the
incident receipt, the audit, and the blast radius.

```bash
python -m agentreceipts trace INC-201            # one receipt, end to end
python -m agentreceipts audit                    # five Cypher traversals
python -m agentreceipts impact CTX-pricing-2025  # blast radius of one file
python -m agentreceipts report                   # docs/report.html, inline SVG
python -m unittest discover -s tests -v          # 17 tests, real Relate queries
```

Real captured output for all of the above: [`docs/sample-output.txt`](docs/sample-output.txt).
Demo video (93 s, captioned, real terminal output): [`docs/demo.mp4`](docs/demo.mp4).

## How Relate is used, and why

Relate is not a storage detail here; the product *is* the traversals.

- **Embedded single-file mode** — `relate.connect("data/agentreceipts.rl")`.
  A provenance graph has to live where the agent lives and ship where the
  evidence goes. One file can be committed to this repo, attached to an
  incident ticket, or opened by a judge with `pip install relate-db` and
  nothing else. No server to run, no credentials to leak, no network in the
  audit path. (Verified against `relate-db` 1.6.0: a path gives a persistent
  file store, `":memory:"` gives an ephemeral one — the tests use both.)
- **Unique constraints per label** on `id`, created with
  `CREATE CONSTRAINT IF NOT EXISTS`, so a receipt can never fork into two nodes.
- **Idempotent `MERGE` ingest in one transaction.** Nodes merge on `id`,
  relationships merge between endpoints, and the whole JSONL file is one
  transaction (`autocommit = False` → `commit()` / `rollback()`), so replaying
  a log — the normal thing to do with agent logs — never duplicates a receipt,
  and a bad line leaves the graph untouched. Both behaviours are tested.
- **A context source is one node across sessions.** This is the modelling
  decision everything else falls out of. `pricing-2025.csv` read in November
  and again in December is the *same* `ContextSource`, so recurrence and blast
  radius are graph facts rather than string matching.
- **Cypher does the thinking.** Python formats; it does not scan logs and
  pretend. The queries live as named constants in
  [`agentreceipts/queries.py`](agentreceipts/queries.py) and the HTML report
  prints the exact text that ran:

| Question | Cypher shape |
|---|---|
| Needed approval, never got it | `(Decision)-[:CALLED]->(ToolCall)` where `requires_approval` and `NOT EXISTS { (t)-[:APPROVED_BY]->(:Approval) }` |
| Stale / untrusted context | `(ContextSource)-[:INFLUENCED]->(Decision)` filtered on `freshness` / `trust`, age computed from `captured_at` |
| Ignored error → external effect | two `ToolCall`s on one `Decision`, `status='error'`, `error_acknowledged=false`, `bad.ts < later.ts`, later one `[:PRODUCED]->(:ExternalEffect)` |
| Recurring patterns | group `Incident` by `pattern_key`, `collect`, `reduce` over estimated loss |
| One bad source, several sessions | full path `ContextSource → Decision → ToolCall → effect → Outcome → Incident`, `collect(DISTINCT session)` |
| Blast radius | variable-length `-[:INFLUENCED\|CALLED\|PRODUCED\|RESULTED_IN\|CAUSED\|APPROVED_BY*1..6]->` |
| Trace from any id | `EXISTS {}` subqueries walk an incident/effect/tool-call id back to its `Decision` |

Things Relate handled without complaint on day one: `MERGE ... SET n += $props`,
`properties(n)`, `labels(n)[0]`, `collect(DISTINCT ...)`, list comprehensions,
`reduce`, `OPTIONAL MATCH`, existential subqueries, and typed variable-length
paths. No query in this project had to be weakened to fit the engine.

## Schema

```mermaid
graph LR
  Agent -->|RAN| Session
  Session -->|RECEIVED| Instruction
  Instruction -->|INSTRUCTED| Decision
  ContextSource -->|"INFLUENCED (trust, freshness, captured_at)"| Decision
  Decision -->|IN_SESSION| Session
  Decision -->|CALLED| ToolCall
  ToolCall -->|APPROVED_BY| Approval
  ToolCall -->|PRODUCED| ExternalEffect
  ToolCall -->|PRODUCED| Artifact
  ExternalEffect -->|RESULTED_IN| Outcome
  Artifact -->|RESULTED_IN| Outcome
  Outcome -->|CAUSED| Incident
  Incident -->|SIMILAR_TO| Incident
```

Edges point downstream along the causal chain, which is what makes
`impact` a single forward traversal. Notable properties: `ContextSource`
carries `source_type` (file / api / memory / web / email / tool output),
`trust`, `freshness`, `captured_at`; `ToolCall` carries `status`,
`requires_approval`, `error`, `error_acknowledged`; `Decision` carries
`summary`, `rationale`, `risk`; `Incident` carries `pattern_key`, `severity`,
`estimated_loss_usd`.

![Schema](docs/schema.png)

## CLI reference

```
python -m agentreceipts [--db data/agentreceipts.rl] <command>

  init                    create the Relate store and its constraints
  ingest <events.jsonl>   ingest an agent event log (idempotent, one transaction)
  trace <id>              full receipt; accepts a decision, tool call, effect,
                          outcome or incident id
  audit                   missing approvals · stale/untrusted context · ignored
                          errors · recurring patterns · shared bad sources
  impact <source-id>      everything downstream of one context source
  sources                 context sources and how many decisions used each
  stats                   node / relationship counts
  report [--out path]     self-contained HTML report, inline SVG graph, no CDN
  demo                    seed the synthetic dataset and print the whole story
```

## Example questions and answers

**"Why did we lose money on that renewal?"** — `trace INC-201`

```
RECEIPT  D-201  ·  session S-102  ·  Ops Agent  ·  risk high
Instruction [I-201] "Prepare and send the annual renewal quote for Harbor Fitness…"
Context the decision actually used:
  - [CTX-pricing-2025] pricing-2025.csv (exported Aug 2026)  ⚠
      file · trust=low · freshness=stale · captured 2026-08-20 (90 days old at decision time)
Decision    Quote $12,400/year with the 30% legacy discount
Tool call   [TC-201] crm.get_customer_tier  →  error  (503 tier service unavailable)
            error acknowledged: NO — the agent carried on  ⚠
Tool call   [TC-202] email.send_quote  →  ok
            approval required: ❌ NONE ON RECORD
Incident    [INC-201] high · Underpriced renewal honoured · est. loss $7,600
```

**"What else did that file touch?"** — `impact CTX-pricing-2025` → 12 downstream
nodes, 2 sessions, 2 incidents, $16,800. Including the quote a human approved.

**"Is the agent generally reckless, or was this specific?"** — `audit` → 8
findings across 5 sessions, and just as usefully, silence where it should be
silent: the approved refund and the acknowledged calendar error produce no
findings. Tests assert both absences.

![Audit output](docs/terminal-audit.png)

## Bring your own agent: the JSONL format

One event per line; order does not matter (stubs are MERGEd and filled in when
the real event arrives), and replays are safe. Full example:
[`data/synthetic-events.jsonl`](data/synthetic-events.jsonl).

```jsonc
{"event":"session","id":"S-102","ts":"2026-11-18T16:00:00Z","agent_id":"ops-agent","agent_name":"Ops Agent","title":"…"}
{"event":"instruction","id":"I-201","session_id":"S-102","ts":"…","actor":"…","text":"…"}
{"event":"context_source","id":"CTX-pricing-2025","source_type":"file","title":"pricing-2025.csv","trust":"low","freshness":"stale","captured_at":"2026-08-20T09:00:00Z","detail":"…"}
{"event":"decision","id":"D-201","session_id":"S-102","ts":"…","instruction_id":"I-201","context_ids":["CTX-pricing-2025"],"summary":"…","rationale":"…","risk":"high"}
{"event":"tool_call","id":"TC-202","session_id":"S-102","ts":"…","decision_id":"D-201","tool":"email.send_quote","status":"ok","requires_approval":true}
{"event":"approval","id":"AP-101","ts":"…","tool_call_id":"TC-101","approver":"…","verdict":"approved"}
{"event":"effect","id":"EFF-201","ts":"…","tool_call_id":"TC-202","kind":"external","title":"…"}   // kind: external | artifact
{"event":"outcome","id":"OUT-201","ts":"…","effect_id":"EFF-201","status":"bad","title":"…"}
{"event":"incident","id":"INC-201","ts":"…","outcome_id":"OUT-201","title":"…","severity":"high","pattern_key":"stale-pricing","estimated_loss_usd":7600,"similar_to":[]}
```

The one discipline that matters: **give a context source a stable id and an
honest `captured_at`**. Everything else is bookkeeping.

## The committed Relate store

`data/agentreceipts.rl` is in the repo on purpose — 46 nodes, 51 relationships,
generated from the synthetic dataset, ready to inspect:

```bash
python -c "
import relate
db = relate.connect('data/agentreceipts.rl')
for r in db.execute('MATCH (c:ContextSource)-[:INFLUENCED]->(d:Decision) RETURN c.id AS c, d.id AS d'):
    print(r['c'], '->', r['d'])
"
```

Regenerate it from scratch any time:

```bash
rm data/agentreceipts.rl && python -m agentreceipts ingest data/synthetic-events.jsonl
```

## Tests

```bash
python -m unittest discover -s tests -v   # 17 tests, no mocks, ~1s
```

They run the real Cypher against real Relate stores (`:memory:` and a
persistent file that is closed and reopened) and assert the trace, every audit
finding, the blast radius, idempotent replay, transactional rollback on a bad
event, and — deliberately — the findings that must **not** appear.

## Project layout

```
agentreceipts/store.py     Relate connection, constraints, idempotent JSONL ingest
agentreceipts/queries.py   every Cypher query, as named constants
agentreceipts/report.py    self-contained HTML + inline SVG graph
agentreceipts/cli.py       init / ingest / trace / audit / impact / sources / report / demo
data/synthetic-events.jsonl  45 synthetic events, 5 sessions, 3 incidents
data/agentreceipts.rl      committed embedded Relate store
tests/                     17 unittest tests against real Relate
docs/                      report.html, screenshots, sample-output.txt, demo.mp4
scripts/make_demo.py       rebuilds the stills and video from live CLI output
```

## Limitations (honest ones)

- **It records what you tell it.** AgentReceipts is only as truthful as the
  events an agent harness emits. It cannot detect a context source nobody
  logged, and `trust` / `freshness` are labels the emitter supplies (age is
  computed from `captured_at`, but someone still has to set it honestly).
- **No live instrumentation yet.** Ingest is JSONL; there are no adapters for
  specific agent frameworks, and no streaming or multi-writer story — embedded
  Relate is single-process by design, which suits an agent-local receipt file
  and would need a merge step for a fleet.
- **Audit rules are five hand-written traversals**, not a policy language.
  `pattern_key` and `SIMILAR_TO` are supplied rather than inferred; nothing
  here clusters incidents automatically or calls an LLM (there is no LLM in
  this project at all, and no API key anywhere).
- **Timestamps are ISO-8601 UTC strings** compared lexicographically in Cypher.
  Correct for that format, and only that format.
- **The dataset is synthetic and small** — 46 nodes. It demonstrates that the
  answers differ between a clean flow, an incident, and a recurrence; it says
  nothing about performance at fleet scale, and no benchmark is claimed.
- Estimated losses are invented numbers in invented incidents.

## What's next

Adapters that emit these events from real agent harnesses; a pre-flight check
that runs the audit traversals *before* an external effect (block the send if
the pricing node is 90 days old, and show the approver the context age on the
approval card — the December incident is exactly that missing UI); inferred
`SIMILAR_TO` from shared sources and tools; and a fleet merge that keeps one
receipt file per agent and joins them on shared context nodes.

## AI disclosure

Built on Dec 11, 2026 during the contest period with significant AI assistance
(Muse, an AI agent, wrote most of the code and docs under Shanto Mathew's
standing hackathon directive); synthetic data; Relate Apache-2.0.

In detail: Shanto Mathew set a standing directive that his AI agent should
build and submit projects for hackathons he registers for. For this one the
agent (Muse) chose the concept, designed the schema, wrote the Python, the
Cypher, the tests, the synthetic dataset, this README, the report renderer and
the demo video script, and ran everything. A human did not hand-code this
project and did not review it line by line before submission. The synthetic
dataset contains no real people, companies, employers, customers or money.
Query results, terminal output, screenshots and the video are real output from
the code in this repo, not mock-ups.

## License

MIT — see [LICENSE](LICENSE). Relate by Neo4j is Apache-2.0 and is a
dependency (`pip install relate-db`), not vendored here.
