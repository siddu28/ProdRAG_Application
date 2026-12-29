import os
import unittest
from unittest.mock import patch

with patch.dict(os.environ, LOCAL_RAG="true"):
    from app.agents import semantic_router as router


class SemanticRouterTests(unittest.TestCase):
    def setUp(self):
        setting = patch.object(router.settings, "SEMANTIC_ROUTING", True)
        setting.start()
        self.addCleanup(setting.stop)
        fallback = patch.object(router.settings, "GROQ_INTENT_FALLBACK", False)
        fallback.start()
        self.addCleanup(fallback.stop)

    @patch.object(router, "fallback")
    @patch.object(router, "embed_query")
    def test_rules_cost_nothing(self, embed, fallback):
        for q in ("What did I ask last?", "Hello", "My name is Sam", "I prefer Python."):
            self.assertEqual(router.route(q).source, "rule")
        embed.assert_not_called()
        fallback.assert_not_called()

    def test_margin_compares_labels_and_normalizes(self):
        with (patch.object(router, "EXAMPLES", {"previous": ("a","b"), "history": ("c",)}),
              patch.object(router, "prototypes", return_value=router.normalize([[2,0],[1,0],[3,4]]))):
            label, score, margin = router.scores([9,0])
            self.assertEqual(label, "previous")
            self.assertAlmostEqual(score, 1.)
            self.assertAlmostEqual(margin, .4)

    @patch.object(router, "embed_query", return_value=[1.])
    @patch.object(router, "fallback")
    def test_local_dispatch(self, fallback, embed):
        with patch.object(router, "scores", return_value=("previous",.93,.12)):
            decision = router.route("Can you refresh my memory about what I asked a moment ago?")
            self.assertEqual(decision.source, "bge")
            self.assertEqual(decision.history_request("paraphrase").scope, "previous_question")
        fallback.assert_not_called()

    @patch.object(router, "embed_query", return_value=[1.])
    @patch.object(router, "invoke", return_value='{"intent":"history"}')
    @patch.object(router.settings, "GROQ_INTENT_FALLBACK", True)
    def test_fallback_for_low_score_or_small_gap(self, invoke, embed):
        q = "Has Redis come up in another chat?"
        for score, margin in [(router.MIN_SCORE - .01,.21), (.95,.01)]:
            with patch.object(router, "scores", return_value=("direct",score,margin)):
                decision = router.route(q)
                self.assertEqual(decision.source, "groq")
                self.assertEqual(decision.history_request(q).scope, "other")
                self.assertEqual(decision.history_request(q).topic, "Redis")
        self.assertEqual(invoke.call_count, 2)

    @patch.object(router, "embed_query", side_effect=RuntimeError)
    @patch.object(router.settings, "GROQ_INTENT_FALLBACK", True)
    def test_untrusted_decisions_do_not_select_actions(self, embed):
        for value in ('{"intent":"save"}', '{"intent":"history","user":"other"}', "bad"):
            with patch.object(router, "invoke", return_value=value):
                self.assertEqual(router.route("Earlier request?").label, "clarify")
        with patch.object(router, "invoke", side_effect=TimeoutError):
            self.assertEqual(router.route("Earlier request?").label, "clarify")

    def test_rollback(self):
        with patch.object(router.settings,"SEMANTIC_ROUTING",False):
            self.assertEqual(router.route("What is Kubernetes HPA?").source,"legacy")

    @patch.object(router, "embed_query", return_value=[1.])
    @patch.object(router, "scores", return_value=("episode", .97, .18))
    @patch.object(router, "invoke", return_value='{"intent":"direct"}')
    def test_shared_topic_does_not_imply_previous_fix(self, invoke, scores, embed):
        result = router.route("How can I resolve a Redis timeout?")
        self.assertEqual(result.label, "direct")
        invoke.assert_not_called()

    @patch.object(router, "fallback")
    @patch.object(router, "embed_query")
    def test_worker_pod_and_historical_policy_skip_classifier(self, embed, fallback):
        for q in ("can you explain how to resolve an issue if a pod fails in a worker node ?",
                  "What was the previous annual leave policy?"):
            self.assertEqual(router.route(q).label, "direct")
        embed.assert_not_called()
        fallback.assert_not_called()

    @patch.object(router, "fallback")
    @patch.object(router, "embed_query", return_value=[1.])
    @patch.object(router, "scores", return_value=("episode", .82, .01))
    def test_local_uncertainty(self, scores, embed, fallback):
        self.assertEqual(router.route("What is a worker node?").label, "direct")
        self.assertEqual(router.route("How is it different?").label, "follow_up")
        self.assertEqual(router.route("Can you recall my job?").label, "clarify")
        fallback.assert_not_called()

    def test_repeated_inferred_recall_skips_prior_request(self):
        from unittest.mock import Mock
        db = Mock()
        db.execute.return_value.fetchone.side_effect = [
            dict(id=3, content="Bring back the latest prompt", recall_scope="previous_question"),
            dict(id=1, content="What is Kubernetes?", recall_scope=None)]
        text = router.history_search.previous_question(db, "owner", "thread")
        self.assertIn("What is Kubernetes?", text)
