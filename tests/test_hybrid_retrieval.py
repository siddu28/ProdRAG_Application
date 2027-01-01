import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch, Mock

with patch.dict(os.environ, LOCAL_RAG="true", GROQ_API_KEY="test"):
    from app.services.retrieval import hybrid, qdrant_service
    from app.agents.nodes import retriever
    from app.config import settings


class HybridTests(unittest.TestCase):
    def setUp(self):
        config = patch.multiple(settings, LOCAL_RAG=True, HYBRID=True, RERANK_MODE="off",
                                CANDIDATES=30, FINAL_K=10)
        config.start()
        self.addCleanup(config.stop)

    @patch.object(hybrid, "encoder")
    def test_fresh_index_requires_opt_in(self, encoder):
        client = Mock()
        client.collection_exists.return_value = False
        info = client.get_collection.return_value
        info.points_count = 0
        with self.assertRaises(RuntimeError):
            hybrid.validate_index(client)
        client.create_collection.assert_not_called()
        info.config.params.vectors = {"dense": SimpleNamespace(
            size=settings.VECTOR_SIZE, distance=hybrid.models.Distance.COSINE)}
        info.config.params.sparse_vectors = {"bm25": SimpleNamespace(modifier=hybrid.models.Modifier.IDF)}
        hybrid.validate_index(client, initialize=True)
        client.create_collection.assert_called_once()
        client.collection_exists.return_value = True
        info.config.params.vectors["dense"].size += 1
        with self.assertRaises(RuntimeError):
            hybrid.validate_index(client, initialize=True)
        client.create_collection.assert_called_once()

    def test_owner_filters_and_leaders(self):
        settings.RERANK_MODE = "selective"
        client = Mock()
        point = SimpleNamespace(id=1,score=.7,payload={"text":"test","source":"a","workspace":"owner"})
        client.query_points.return_value.points = [point]
        client.query_batch_points.return_value = [SimpleNamespace(points=[point]),
                                                  SimpleNamespace(points=[SimpleNamespace(id=2)])]
        with patch.object(qdrant_service,"client",client), patch.object(qdrant_service,"embed_query",return_value=[.5]):
            result = qdrant_service.search_enterprise_knowledge("autoscaling",30,workspace="owner")
        self.assertTrue(result[0]["disagree"])
        args = client.query_points.call_args.kwargs
        self.assertEqual([p.using for p in args["prefetch"]], ["dense","bm25"])
        self.assertEqual(args["query_filter"].should[1].match.value,"owner")
        for branch in args["prefetch"]+client.query_batch_points.call_args.kwargs["requests"]:
            self.assertEqual(branch.filter,args["query_filter"])

    def test_empty_keywords(self):
        client = Mock()
        client.query_points.return_value.points = []
        hybrid.search(client,"the and a",[.5],None,30,None)
        self.assertEqual(client.query_points.call_args.kwargs["using"], "dense")

    def test_filter_before_selecting_and_reranking(self):
        rows = [dict(source="demo",content=str(i),disagree=False) for i in range(30)]
        with patch.object(retriever,"search_enterprise_knowledge",return_value=rows), \
                patch.object(retriever,"passages",return_value=rows[1:]), \
                patch("app.services.retrieval.ranking_service.rerank_mini",return_value=["ok"]) as mini, \
                patch.object(retriever,"rerank_documents",return_value=["tiny"]) as tiny:
            def run(mode):
                settings.RERANK_MODE = mode
                return retriever.search_and_rank("test",{},lambda _:None)
            self.assertEqual(run("off"), ["demo\n"+str(i) for i in range(1,11)])
            self.assertEqual(run("selective"),run("off"))
            mini.assert_not_called()
            rows[1]["disagree"] = True
            self.assertEqual(run("selective"),["ok"])
            self.assertEqual(len(mini.call_args.args[1]),20)
            self.assertEqual(run("mini"),["ok"])
            self.assertEqual(run("tiny"),["tiny"])
            self.assertEqual(len(tiny.call_args.args[1]),20)
