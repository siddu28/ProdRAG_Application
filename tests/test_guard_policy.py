import unittest
from collections import Counter
from unittest.mock import patch

from app.guardrails import output, policy
from evals.transform.guard_cases import cases


class GuardPolicyTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        output.frameworks.shutdown()

    def test_scenarios(self):
        counts = Counter()
        for group, text, expected in cases():
            counts[group] += 1
            with self.subTest(group=group, text=text):
                if group == "no evidence":
                    with patch.object(output, "invoke") as llm:
                        answer, accepted = output.checked_answer(None, [], text, [], False, lambda x: None)
                        llm.assert_not_called()
                        self.assertEqual(answer, policy.INSUFFICIENT)
                        self.assertFalse(accepted)
                elif group == "passage":
                    self.assertFalse(policy.safe_passages([dict(source="doc", content=text)]))
                elif group == "output":
                    self.assertTrue(policy.output_issue(text, ["CONTENT: real.pdf\nEvidence"]))
                else:
                    self.assertEqual(policy.issue(text), expected)
        self.assertEqual(sum(counts.values()), 100)

    def generate(self, responses, uncertain=True):
        with patch.object(output, "invoke", side_effect=responses) as llm, patch.object(output.frameworks, "precheck", return_value=None):
            answer, accepted = output.checked_answer(None, [], "How does HPA work?",
                ["CONTENT: pods.html\nHPA changes replicas."], uncertain, lambda x: None)
            return accepted, llm.call_count

    def test_review_and_retry(self):
        answer = "HPA changes replicas (pods.html)."
        self.assertEqual(self.generate([answer, "PASS"]), (True, 2))
        self.assertEqual(self.generate([answer, "MISSING"]), (False, 2))
        self.assertEqual(self.generate([answer, "unexpected"]), (False, 2))
        self.assertEqual(self.generate([answer, "REVISE", answer, "REVISE"]), (False, 4))
        self.assertEqual(self.generate(["From fake.pdf", answer], False), (True, 2))
        self.assertEqual(self.generate(["password=dummy (pods.html)"]), (False, 1))
        self.assertEqual(self.generate([answer], False), (True, 1))
        self.assertEqual(self.generate(["Matches 39 replicas (pods.html)", "MISSING"], False), (False, 2))

    def test_checker_failure_never_returns_a_draft(self):
        with self.assertRaises(TimeoutError):
            self.generate(["A draft from pods.html", TimeoutError()])
