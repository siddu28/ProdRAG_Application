import os
import unittest
from unittest.mock import patch

with patch.dict(os.environ, LOCAL_RAG="true", GROQ_API_KEY="test"):
    from app.agents import intent
    from app.agents.nodes import planner


class IntentTests(unittest.TestCase):
    def test_fixed_routes(self):
        for question in ("Hello!", "Thanks", "Tell me a joke", "How are you?"):
            self.assertEqual(intent.classify(question), "help")
        for question in ("What is my name?", "I prefer Python examples.", "What did we discuss last time?",
                         "What did we discuss about Kubernetes so far?", "Remember that I prefer Python examples."):
            self.assertEqual(intent.classify(question), "memory")

    def test_simple_question_uses_no_planning_call(self):
        with patch.object(planner, "invoke") as invoke:
            for q in ("how to fix if pods are not running?", "Hi, how do I fix a pod?",
                      "Who manages the London office?", "What is Kubernetes HPA?"):
                mode = intent.classify(q)
                self.assertEqual(mode, "direct")
                result = planner.planner_node({"messages": [{"content": q}], "search_mode": mode})
                self.assertEqual(result["current_query"], q)
            invoke.assert_not_called()

    def test_rewriter_cannot_skip_search(self):
        for q, mode in [("How is it different from VPA?", "follow_up"),
                        ("What is HPA and how does VPA work?", "multi")]:
            self.assertEqual(intent.classify(q), mode)
            with patch.object(planner, "invoke", return_value="CONVERSATIONAL"):
                result = planner.planner_node({"messages": [{"content": q}], "search_mode": mode})
                self.assertEqual(result["current_query"], q)

    def test_semantic_threshold(self):
        with patch.object(intent, "social_vectors", return_value=[[1., 0.]]):
            with patch.object(intent, "embed_query", return_value=[1., 0.]):
                self.assertEqual(intent.classify("Nice to meet you"), "help")
            with patch.object(intent, "embed_query", return_value=[0., 1.]):
                self.assertEqual(intent.classify("Nice to meet you"), "direct")

    def test_multiple_searches_are_deduplicated_and_bounded(self):
        with patch.object(planner, "invoke", return_value="HPA\nHPA\nVPA\nPods\nOther"), patch.object(planner.frameworks, "safe_contexts", return_value=True):
            result = planner.planner_node({"messages": [{"content": "Compare HPA and VPA for Pods"}],
                                           "search_mode": "multi"})
            self.assertEqual(result["search_queries"], ["HPA", "VPA", "Pods"])
