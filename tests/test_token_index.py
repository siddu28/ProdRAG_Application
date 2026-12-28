from pathlib import Path
import unittest
from unittest.mock import patch

from app.services.retrieval.token_budget import pack, split_document, tokenizer


@unittest.skipUnless(Path("storage/models/bge/tokenizer.json").exists(), "Local BGE model required")
class TokenIndexTests(unittest.TestCase):
    def test_recursive_overlap(self):
        chunks = split_document(" ".join(["pod"] * 400))
        self.assertEqual([len(c.split()) for c in chunks], [256, 176])

    def test_budget_counts_source_and_trims_final_chunk(self):
        docs = ["a\none two", "b\nthree four"]
        length = lambda s: len(tokenizer().encode(s, add_special_tokens=False).ids)
        first = "CONTENT: a\none two"
        budget = length(first) + length("CONTENT: b\n")
        self.assertEqual(pack(docs, budget), [first])
        self.assertEqual(pack(docs, budget + 1), [first, "CONTENT: b\nthree"])
        self.assertEqual(pack(docs, 0), [])

    def test_cache_keys_and_vector_scope_change_together(self):
        from app.services import answer_cache as cache
        scope = ("user", "thread", "1.0")
        with patch.object(cache.settings, "QDRANT_COLLECTION", "old"):
            key, tag = cache.key(scope, "query"), cache.tag(scope)
        with patch.object(cache.settings, "QDRANT_COLLECTION", "new"):
            self.assertNotEqual(cache.key(scope, "query"), key)
            self.assertNotEqual(cache.tag(scope), tag)
