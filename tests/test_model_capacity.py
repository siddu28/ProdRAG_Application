"""CPU model lifecycle tests using synthetic vectors only."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import sleep
import unittest
from unittest.mock import Mock, patch

import numpy as np

from app.services.retrieval import embedding


class CapacityTests(unittest.TestCase):
    def test_first_load_is_serialized(self):
        start = Barrier(6)
        fake = object()
        def build(*args, **kwargs):
            sleep(.03)
            return fake
        def load(_):
            start.wait(timeout=5)
            return embedding.get_embedding_model()
        with patch.object(embedding, "model", None), patch.object(embedding.settings, "LOCAL_RAG", True), \
                patch.object(embedding.settings, "BGE_THREADS", 2, create=True), \
                patch("fastembed.TextEmbedding", side_effect=build) as factory, \
                ThreadPoolExecutor(max_workers=6) as pool:
            self.assertEqual(list(pool.map(load, range(6))), [fake]*6)
            factory.assert_called_once()

    def test_vector_scope_is_exact_and_per_turn(self):
        model = Mock()
        model.query_embed.side_effect = lambda text: iter([np.array([len(text)])])
        with patch.object(embedding, "model", model), patch.object(embedding.settings, "LOCAL_RAG", True):
            for _ in range(2):
                stats = dict(embedding_calls=0, embedding_reuses=0, embedding_ms=0)
                token = embedding.query_scope.set(({}, stats))
                try:
                    first = embedding.embed_query("pods")
                    first[0] = 999
                    self.assertEqual(embedding.embed_query("pods"), [4])
                    self.assertEqual(embedding.embed_query("pods failing"), [12])
                    self.assertEqual(stats["embedding_calls"], 2)
                    self.assertEqual(stats["embedding_reuses"], 1)
                finally:
                    embedding.query_scope.reset(token)
            self.assertEqual(model.query_embed.call_count, 4)
            self.assertIsNone(embedding.query_scope.get())
