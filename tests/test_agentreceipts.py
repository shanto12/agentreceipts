"""Real Relate queries against the synthetic dataset. No mocks.

Run:  python -m unittest discover -s tests -v
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agentreceipts import queries, report, store  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data/synthetic-events.jsonl"


class GraphTest(unittest.TestCase):
    def setUp(self):
        self.db = store.connect(":memory:")
        self.events = store.ingest_jsonl(self.db, DATA)

    def tearDown(self):
        self.db.close()


class TestIngest(GraphTest):
    def test_counts(self):
        s = store.stats(self.db)
        self.assertEqual(self.events, 45)
        self.assertEqual(s["nodes"], 46)
        self.assertEqual(s["relationships"], 51)
        self.assertEqual(s["by_label"]["Session"], 5)
        self.assertEqual(s["by_label"]["Incident"], 3)
        # The stale pricing file is read in two sessions but is ONE node.
        self.assertEqual(s["by_label"]["ContextSource"], 7)

    def test_ingest_is_idempotent(self):
        before = store.stats(self.db)
        store.ingest_jsonl(self.db, DATA)
        store.ingest_jsonl(self.db, DATA)
        self.assertEqual(store.stats(self.db), before)

    def test_unknown_event_rejected_and_rolled_back(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "bad.jsonl"
            bad.write_text('{"event": "session", "id": "S-X", "agent_id": "a"}\n'
                           '{"event": "telepathy", "id": "?"}\n')
            with self.assertRaises(ValueError):
                store.ingest_jsonl(self.db, bad)
        self.assertEqual(store.stats(self.db)["by_label"]["Session"], 5)

    def test_persistent_single_file_store(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "receipts.rl"
            db = store.connect(path)
            store.ingest_jsonl(db, DATA)
            db.close()
            self.assertTrue(path.is_file() and path.stat().st_size > 0)
            reopened = store.connect(path)  # a judge opening the committed file
            try:
                self.assertEqual(store.stats(reopened)["nodes"], 46)
                self.assertEqual(len(queries.audit(reopened)["missing_approval"]), 2)
            finally:
                reopened.close()


class TestTrace(GraphTest):
    def test_incident_receipt_end_to_end(self):
        t = queries.trace(self.db, "INC-201")
        self.assertEqual(t["decision"]["id"], "D-201")
        self.assertEqual(t["session"]["id"], "S-102")
        self.assertEqual(t["agent"]["id"], "ops-agent")
        self.assertIn("Harbor Fitness", t["instruction"]["text"])
        ctx = {c["id"]: c for c in t["context"]}
        self.assertEqual(ctx["CTX-pricing-2025"]["freshness"], "stale")
        self.assertEqual(queries.age_days(ctx["CTX-pricing-2025"]["captured_at"],
                                          t["decision"]["ts"]), 90)
        failed, sent = t["calls"]
        self.assertEqual(failed["tool_call"]["status"], "error")
        self.assertFalse(failed["tool_call"]["error_acknowledged"])
        self.assertTrue(sent["tool_call"]["requires_approval"])
        self.assertIsNone(sent["approval"])
        self.assertEqual(sent["effect_kind"], "ExternalEffect")
        self.assertEqual(sent["incident"]["estimated_loss_usd"], 7600)

    def test_clean_receipt_has_approval_and_no_incident(self):
        t = queries.trace(self.db, "TC-101")
        call = t["calls"][0]
        self.assertEqual(call["approval"]["verdict"], "approved")
        self.assertIsNone(call["incident"])
        self.assertTrue(all(c["freshness"] == "fresh" for c in t["context"]))

    def test_any_id_in_the_chain_finds_the_same_receipt(self):
        for any_id in ("D-301", "TC-302", "EFF-301", "OUT-301", "INC-301"):
            self.assertEqual(queries.trace(self.db, any_id)["decision"]["id"],
                             "D-301", any_id)

    def test_unknown_id(self):
        self.assertIsNone(queries.trace(self.db, "NOPE-1"))


class TestAudit(GraphTest):
    def setUp(self):
        super().setUp()
        self.a = queries.audit(self.db)

    def test_missing_approval(self):
        self.assertEqual([r["tool_call"] for r in self.a["missing_approval"]],
                         ["TC-202", "TC-401"])
        # The approved second quote must NOT show up here: approval was present.
        self.assertNotIn("TC-302", [r["tool_call"] for r in self.a["missing_approval"]])

    def test_risky_context(self):
        pairs = [(r["source"], r["decision"]) for r in self.a["risky_context"]]
        self.assertEqual(pairs, [("CTX-pricing-2025", "D-201"),
                                 ("CTX-pricing-2025", "D-301"),
                                 ("CTX-web-competitor", "D-401")])

    def test_ignored_errors_excludes_acknowledged_one(self):
        rows_ = self.a["ignored_errors"]
        self.assertEqual(len(rows_), 1)
        self.assertEqual(rows_[0]["failed_call"], "TC-201")
        self.assertEqual(rows_[0]["effect"], "EFF-201")
        # S-105's calendar error was acknowledged and produced only a draft.
        self.assertNotIn("TC-501", [r["failed_call"] for r in rows_])

    def test_recurring_pattern(self):
        (pattern,) = self.a["recurring_patterns"]
        self.assertEqual(pattern["pattern"], "stale-pricing")
        self.assertEqual(sorted(pattern["incident_ids"]), ["INC-201", "INC-301"])
        self.assertEqual(pattern["estimated_loss_usd"], 16800)

    def test_shared_bad_source(self):
        (src,) = self.a["shared_bad_sources"]
        self.assertEqual(src["source"], "CTX-pricing-2025")
        self.assertEqual(sorted(src["sessions"]), ["S-102", "S-103"])


class TestImpact(GraphTest):
    def test_blast_radius_of_the_stale_file(self):
        im = queries.impact(self.db, "CTX-pricing-2025")
        self.assertEqual(im["sessions"], ["S-102", "S-103"])
        self.assertEqual(im["decisions"], ["D-201", "D-301"])
        self.assertEqual(im["incidents"], ["INC-201", "INC-301"])
        self.assertEqual(im["estimated_loss_usd"], 16800)
        self.assertEqual(len(im["reachable"]), 12)

    def test_trusted_source_has_no_incidents(self):
        im = queries.impact(self.db, "CTX-billing-live")
        self.assertEqual(im["incidents"], [])
        self.assertEqual(im["estimated_loss_usd"], 0)

    def test_unknown_source(self):
        self.assertIsNone(queries.impact(self.db, "CTX-nope"))


class TestReport(GraphTest):
    def test_self_contained_html_with_svg_and_findings(self):
        page = report.render(self.db, "data/agentreceipts.rl")
        self.assertIn("<svg", page)
        self.assertIn("CTX-pricing-2025", page)
        self.assertIn("$16,800", page)
        self.assertIn("MATCH (d:Decision)-[:CALLED]-&gt;(t:ToolCall)", page)
        for external in ("<script", "cdn.", "googleapis", "unpkg"):
            self.assertNotIn(external, page)
        nodes, edges = queries.graph(self.db)
        self.assertEqual((len(nodes), len(edges)), (46, 51))


if __name__ == "__main__":
    unittest.main()
