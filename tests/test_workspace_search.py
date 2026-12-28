import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

with patch.dict(os.environ, LOCAL_RAG="true", GROQ_API_KEY="test"):
    from app.services.retrieval import qdrant_service as service


class WorkspaceTests(unittest.TestCase):
    def test_search_ignores_mismatched_and_unowned_uploads(self):
        def hit(text, folder, owner=None):
            return SimpleNamespace(score=.9, payload=dict(text=text, source="demo.txt",
                                                         workspace=owner, source_type=folder))
        hits = [hit("public","true"), hit("mine","uploads/a/hash","a"),
                hit("foreign","uploads/b/hash","b"), hit("owner missing","uploads/b/hash")]
        with patch.object(service, "embed_query", return_value=[1.]), patch.object(
                service.client, "query_points", return_value=SimpleNamespace(points=hits)) as query:
            result = service.search_enterprise_knowledge("demo", workspace="a")
            self.assertEqual([r["content"] for r in result], ["public","mine"])
            scopes = query.call_args.kwargs["query_filter"].should
            self.assertEqual(scopes[1].match.value, "a")
            public = service.search_enterprise_knowledge("demo")
            self.assertEqual([r["content"] for r in public], ["public"])
