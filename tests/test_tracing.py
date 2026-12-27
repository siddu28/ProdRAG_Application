import unittest
from unittest.mock import Mock

from app.tracing import describe_question, skip_http_trace


class TraceTests(unittest.TestCase):
    def test_refresh_reads_and_pipeline_have_no_duplicate_http_traces(self):
        for path in ("/conversations", "/conversations/123", "/memories"):
            self.assertTrue(skip_http_trace({"method": "GET", "path": path}))
        for path in ("/query", "/query/stream", "/documents"):
            self.assertTrue(skip_http_trace({"method": "POST", "path": path}))
        self.assertFalse(skip_http_trace({"method": "DELETE", "path": "/conversations/123"}))

    def test_cached_sources_do_not_imply_a_new_search(self):
        span = Mock()
        result = dict(status="Response generated.", seconds=1.2, calls=3, tokens=100,
                      steps=[], sources=["private text"], thought_process=["Context Retrieved"])
        describe_question(span, result)
        self.assertIn("Qdrant", span.message)
        self.assertNotIn("private text", span.message)
        describe_question(span, dict(result, cache="semantic"))
        self.assertIn("Semantic cache hit", span.message)
        self.assertNotIn("Qdrant", span.message)
