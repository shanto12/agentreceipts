# Devpost submission — AgentReceipts

> Drafted fields, ready to paste. Everything below is honest about AI
> authorship and synthetic data; please do not soften either.

## Project title

AgentReceipts

## Tagline

Every AI agent action gets a receipt you can traverse — instruction, context,
decision, approval, effect, incident, in one embedded Relate graph file.

## Inspiration

AI agents now send the emails, issue the refunds and export the files. When one
of them gets it wrong, the post-mortem is miserable: the rationale is in a chat
transcript, the file it read is in a workspace, the approval (or the missing
approval) is in another system, the tool error it walked past is in a log line
nobody kept, and the fact that the *same* stale file caused a similar incident
last month is in nobody's head at all.

Those are not logging problems. They are relationship questions — "what was
this decision based on?", "what else did that file touch?", "has this happened
before?" — and relationship questions want a graph. Relate made the shape
obvious: if the provenance graph is a single embedded file, it can live where
the agent lives, ship with the incident ticket, and be opened by anyone with
`pip install relate-db`. No server, no credentials, no network in the audit path.

There is a fitting honesty note here: this project was built by an AI agent
under a standing human directive (full disclosure below). An agent did the
work, and you deserve a receipt that says so. That is the product.

## What it does

AgentReceipts ingests an agent event log (JSONL) into an embedded Relate graph
and answers the questions logs cannot:

- **`trace <id>`** — one receipt end to end, starting from any decision, tool
  call, effect, outcome or incident id: who instructed it, every context source
  the decision actually used with its trust, freshness and age at decision
  time, the rationale, each tool call, whether approval was required and
  whether it exists, what happened in the outside world, and the incident.
- **`audit`** — five Cypher traversals: actions that needed approval and never
  got it; decisions influenced by stale or untrusted context; ignored tool
  errors followed by an external effect; failure patterns recurring across
  sessions; and one bad source sitting behind incidents in several sessions.
- **`impact <source>`** — the blast radius of a single context source, via a
  variable-length traversal: every decision, session, external effect and
  incident downstream of one file, with the total estimated loss.
- **`report`** — a self-contained HTML report (inline SVG graph, no CDN, no
  JavaScript) showing the live graph, every finding, and the exact Cypher that
  produced it.
- **`demo`** — one command seeds the synthetic dataset and prints the whole story.

The bundled synthetic dataset is 5 sessions and 3 incidents. An ops agent
quotes a renewal from a pricing file exported 90 days earlier that still
contains a retired 30% discount; the CRM check that would have caught it
returns 503, the agent carries on, sends a binding quote with no approval, and
$7,600 is gone. Two weeks later a different session, a different customer and
the *same file* cost another $9,200 — and that second quote **was** approved,
because the approval card never showed the file's age. In logs those are two
unrelated incidents. In the graph they are one shared `ContextSource` node, and
one traversal finds both: $16,800 downstream of one node.

It also stays quiet where it should: a clean approved refund on fresh context
and a calendar error the agent acknowledged and stopped for produce no
findings, and the tests assert those absences. A third incident is a near miss
where an untrusted scraped web page talks a research agent into exporting a
contact list.

## How we built it

Python 3.12 and `relate-db` 1.6.0, nothing else at runtime — no LLM, no API
keys, no network.

The schema is 11 labels (`Agent`, `Session`, `Instruction`, `ContextSource`,
`Decision`, `ToolCall`, `Approval`, `ExternalEffect`, `Artifact`, `Outcome`,
`Incident`) with edges pointing downstream along the causal chain
(`RECEIVED`, `INSTRUCTED`, `INFLUENCED`, `CALLED`, `APPROVED_BY`, `PRODUCED`,
`RESULTED_IN`, `CAUSED`, `SIMILAR_TO`, `RAN`, `IN_SESSION`), which is what
makes blast radius a single forward traversal.

The one modelling decision everything falls out of: **a context source is a
single node across sessions**, carrying `source_type`, `trust`, `freshness` and
`captured_at`. Ingest is idempotent `MERGE` on `id` under unique constraints,
one transaction per file, so replaying a log never duplicates a receipt and a
bad line rolls the whole file back. Every finding is Cypher kept as a named
constant in `agentreceipts/queries.py` — `NOT EXISTS {}` for missing approvals,
a two-tool-call pattern with a timestamp comparison for ignored errors,
`collect(DISTINCT ...)` and `reduce` for recurrence, typed variable-length
paths for impact, existential subqueries to resolve any id back to its
decision. Python only formats.

17 `unittest` tests run the real queries against real Relate stores, including
a persistent file that is closed and reopened the way a judge would open the
committed one. The HTML report and SVG layout are generated from the graph; the
demo video stills are rendered from CLI output captured at build time.

## Challenges we ran into

- **Modelling, not code.** The first instinct is to copy the context into each
  session, which reproduces the log file in a graph costume and makes
  recurrence unfindable. Sharing the source node — and keeping session identity
  on the decision instead — is what turned "two incidents" into "one node".
- **Edge direction.** `INSTRUCTED_BY` and `READ` read nicely in English and
  point the wrong way for a blast-radius traversal. Edges now follow causality,
  with `APPROVED_BY` the deliberate exception.
- **Audits that cry wolf.** An early ignored-error rule flagged the agent that
  correctly stopped on a calendar conflict. The fix was modelling
  `error_acknowledged` and requiring an `ExternalEffect` downstream, then
  writing tests that assert the clean cases produce *no* findings.
- **Ingest speed and safety.** Statement-at-a-time autocommit against a file
  store was slow; one transaction per JSONL file fixed the speed and gave
  all-or-nothing ingest for free.
- **Unbounded reachability.** A bare `[*1..6]` blast radius wandered back
  through sessions and instructions and inflated the count. Typing the
  relationship list made the number mean something.
- **Legibility.** A graph report nobody can read is a screenshot, not a tool —
  the SVG uses causal columns, session-ordered rows and hover detail, and the
  report prints the Cypher behind every claim.

No query had to be weakened to fit Relate: `MERGE ... SET n += $props`,
`properties()`, list comprehensions, `reduce`, `OPTIONAL MATCH`, existential
subqueries and typed variable-length paths all worked on day one.

## Accomplishments that we're proud of

- One command from clone to the full story, and a committed Relate store judges
  can query before ingesting anything.
- The December incident. Approval was present and the money still left, which
  is the real-world lesson most "human in the loop" demos skip — and the graph
  is what makes it visible.
- Findings that are traversals, printed next to their own Cypher, with tests
  asserting both the hits and the silences.
- Zero API keys, zero network, zero LLM calls, and a demo video made of real
  terminal output rather than mock-ups.

## What we learned

Embedded changes what a graph is for. A graph *server* is infrastructure you
justify; a graph *file* is an artefact you can commit, attach to a ticket, hand
to an auditor, or keep next to the agent that wrote it. Provenance is exactly
the kind of data that wants to travel with the evidence.

Also: the schema is the product. Once context sources were shared nodes with
honest capture times, every interesting question became a short query. Before
that, no amount of Python would have found the recurrence.

And approvals are only as good as the context shown on the approval card.

## What's next for AgentReceipts

- Adapters that emit these events from real agent harnesses, so receipts are a
  by-product rather than a discipline.
- **Pre-flight checks**: run the audit traversals *before* an external effect —
  block the send when the pricing node is 90 days old, and put context age and
  trust on the approval card itself.
- Inferred `SIMILAR_TO` from shared sources, tools and error shapes instead of
  supplied pattern keys.
- A fleet merge: one receipt file per agent, joined on shared context nodes.
- A policy layer over the traversals (per-tool approval rules, freshness
  budgets per source type).

## Built with

relate, neo4j, cypher, python, embedded-database, graph-database, cli, svg,
html, unittest, ffmpeg, pillow, ai-agents, observability, provenance

## Relate capabilities used

Embedded single-file store (`relate.connect("data/agentreceipts.rl")`) plus
`:memory:` in tests; Cypher `MERGE` with parameter maps (`SET n += $props`);
unique constraints (`CREATE CONSTRAINT IF NOT EXISTS ... REQUIRE n.id IS
UNIQUE`); explicit transactions with commit/rollback; `OPTIONAL MATCH`;
existential subqueries (`NOT EXISTS {}`, `EXISTS {}`); typed variable-length
paths (`[:INFLUENCED|CALLED|PRODUCED|RESULTED_IN|CAUSED|APPROVED_BY*1..6]`);
aggregation with `collect(DISTINCT ...)`, list comprehensions and `reduce`;
`properties()`, `labels()`, `type()` and `coalesce()`. Verified against
`relate-db` 1.6.0 on Python 3.12. Relate is Apache-2.0 and is a dependency, not
vendored.

## AI tools statement (significant AI use)

Built on Dec 11, 2026 during the contest period with significant AI assistance
(Muse, an AI agent, wrote most of the code and docs under Shanto Mathew's
standing hackathon directive); synthetic data; Relate Apache-2.0.

In detail, and without hedging: Shanto Mathew registered for the hackathon and
has a standing directive that his AI agent should build and submit projects for
hackathons he registers for. The agent (Muse) chose the concept, designed the
schema, wrote the Python, the Cypher, the tests, the synthetic dataset, the
README, this submission text, the report renderer and the demo video script,
and ran and verified everything. A human did not hand-code this project and did
not review it line by line before submission. "We" in the fields above means
that human-plus-agent arrangement, with the agent doing the building.

The dataset is entirely synthetic: no real people, companies, employers,
customers, orders or money. All query results, terminal output, screenshots
and video frames are real output from the code in the repository. No third-party
music, stock assets or logos are used; the Neo4j and Relate names appear in text
only.

## Setup instructions (summary)

```bash
git clone https://github.com/shanto12/agentreceipts && cd agentreceipts
pip install relate-db
python -m agentreceipts demo                     # seeds data/agentreceipts.rl, prints the story
python -m agentreceipts trace INC-201
python -m agentreceipts audit
python -m agentreceipts impact CTX-pricing-2025
python -m agentreceipts report                   # docs/report.html
python -m unittest discover -s tests -v          # 17 tests
```

Python 3.10+. No server, account or API key. `data/agentreceipts.rl` is
committed and inspectable as-is; regenerate with
`rm data/agentreceipts.rl && python -m agentreceipts ingest data/synthetic-events.jsonl`.
Full instructions, schema diagram, JSONL format and limitations are in the README.

## Video and demo notes

`docs/demo.mp4` — 93 seconds, 1920×1080 H.264, burned-in captions, no music and
no narration (readable muted, which is how judges watch). Slides: title, the
problem, schema, then real captured terminal output for `trace INC-201`,
`audit` and `impact CTX-pricing-2025`, the HTML report screenshot, and why
Relate. Rebuild it any time with `python scripts/make_demo.py` (needs Pillow and
ffmpeg); it re-runs the CLI, so the video can never drift from the code.

Screenshots for the gallery: `docs/report.png`, `docs/terminal-trace.png`,
`docs/terminal-audit.png`, `docs/terminal-impact.png`, `docs/schema.png`,
`docs/title.png`.

## Links to fill in at submission

- Repository: `https://github.com/shanto12/agentreceipts (topics: relate, relate-neo4j-hackathon)`
- Video: `https://github.com/shanto12/agentreceipts/blob/main/docs/demo.mp4 (93s, captioned; also try no-login report: https://shanto12.github.io/agentreceipts/report.html)`
