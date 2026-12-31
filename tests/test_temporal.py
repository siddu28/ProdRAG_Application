from datetime import UTC, datetime
import unittest
from unittest.mock import patch

from app.services.retrieval.temporal import periods, resolve, intent


def dt(year, month=1, day=1):
    return datetime(year, month, day, tzinfo=UTC)


def event(number, activation, start=None, end=None, doc="policy"):
    return dict(document_id=doc, version_id=f"{doc}-{number}", version_number=number,
                activated_at=activation, effective_from=start, effective_until=end)


class TimeTests(unittest.TestCase):
    def setUp(self):
        self.history = periods([
            event(1, dt(2026), dt(2024)), event(2, dt(2026, 5), dt(2026, 7), dt(2027)),
            event(1, dt(2026), doc="unrelated")])

    def ids(self, text, now=dt(2026, 9)):
        return [set(g) for g in resolve(self.history, text, now)[1]]

    def test_boundaries(self):
        self.assertEqual(self.ids("Current policy", dt(2026, 6, 30)), [{"policy-1", "unrelated-1"}])
        self.assertEqual(self.ids("Current policy", dt(2026, 7)), [{"policy-2", "unrelated-1"}])
        self.assertEqual(self.ids("Current policy", dt(2027)), [{"unrelated-1"}])
        self.assertEqual(self.ids("Policy as of 2023-12-31"), [])
        self.assertEqual(self.ids("What was the policy in 2025?"), [{"policy-1"}])
        self.assertEqual(self.ids("How about last year?"), [{"policy-1"}])
        self.assertEqual(self.ids("Policy in 2026"), [{"policy-2", "unrelated-1"}, {"policy-1"}])

    def test_previous_and_compare(self):
        self.assertEqual(self.ids("What was our previous leave policy?"), [{"policy-1"}])
        self.assertEqual(self.ids("Compare previous and current versions"), [{"policy-1"}, {"policy-2"}])
        self.assertEqual(self.ids("Compare policy in 2025 and 2026-08-01"), [{"policy-1"}, {"policy-2"}])
        self.assertEqual(self.ids("Compare 2020 and 2025"), [])
        self.assertEqual(self.ids("Compare leave policy v1 and v2"), [{"policy-1"}, {"policy-2"}])
        self.assertEqual(self.ids("What about yesterday?"), [{"policy-2", "unrelated-1"}])
        self.assertEqual(self.ids("Which policy as of 2026-07-01?"), [{"policy-2", "unrelated-1"}])
        self.assertEqual(self.ids("What was our policy before the latest update?"), [{"policy-1"}])

    def test_restore_keeps_both_periods(self):
        self.history = periods([event(1, dt(2020)), event(2, dt(2021)), event(1, dt(2023))])
        self.assertEqual(self.ids("as of 2020-02-01"), [{"policy-1"}])
        self.assertEqual(self.ids("as of 2022-01-01"), [{"policy-2"}])
        self.assertEqual(self.ids("today"), [{"policy-1"}])

    def test_expired_restore_does_not_cut_off_valid_policy(self):
        self.history = periods([
            event(1, dt(2026, 12, 27), dt(2025), dt(2026)),
            event(2, dt(2026, 12, 28), dt(2026, 1, 2), dt(2027, 12)),
            event(1, dt(2026, 12, 29), dt(2025), dt(2026)),
        ])
        question = "How many days of annual leave are employees entitled to?"
        self.assertEqual(self.ids(question, dt(2026, 12, 30)), [{"policy-2"}])
        self.assertEqual(self.ids("Leave policy in 2025"), [{"policy-1"}])
        self.assertEqual(self.ids("Leave policy as of 2026-01-01"), [])
        self.assertEqual(self.ids("Leave policy as of 2026-01-02"), [{"policy-2"}])
        self.assertEqual(self.ids(question, dt(2027, 12)), [])

    def test_valid_restore_still_retires_predecessor_after_expiry(self):
        self.history = periods([
            event(1, dt(2024), end=dt(2027)), event(2, dt(2025)),
            event(1, dt(2026), end=dt(2027)),
        ])
        self.assertEqual(self.ids("today", dt(2026)), [{"policy-1"}])
        self.assertEqual(self.ids("today", dt(2027)), [])

    def test_invalid_date(self):
        for q in ["as of 2025-02-29", "as of 02/03/2024"]:
            with self.assertRaises(ValueError):
                self.ids(q)
        self.assertEqual(intent("How do I use port 2025?", dt(2026)), ["current"])
        self.assertEqual(intent("Explain CVE-2025-1234", dt(2026)), ["current"])

    def test_comparison_keeps_both_sources(self):
        from app.agents.nodes import retriever
        groups = resolve(self.history, "compare previous and current policy", dt(2026, 9))[1]
        state = dict(period_groups=groups, current_query="compare", plan=[])
        def search(query, **kwargs):
            vid, = kwargs["versions"]
            return [dict(content=f"Leave {vid}", source="policy.txt", version_id=vid)]
        with patch.object(retriever, "get_stream_writer", return_value=lambda x: None), \
             patch.object(retriever, "passages", side_effect=lambda r, **kwargs: r), \
             patch.object(retriever, "search_enterprise_knowledge", side_effect=search):
            docs = retriever.retrieve_node(state)["documents"]
            self.assertEqual(len(docs), 2)
            self.assertIn("previous | v1", docs[0])
            self.assertIn("current | v2", docs[1])

