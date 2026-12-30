"""Advisory comparison tests. Only the dedicated BGE evaluation needs the model."""
import unittest
import numpy as np

from app.ingestion.comparison import Profile, compare, nearest
from app.ingestion.versioning import compare_pair


def single(line):
    v = np.array([[1., 0.]], dtype=np.float32)
    return Profile(line, v, [line], v)


class ComparisonTests(unittest.TestCase):
    def test_perfect_cosine_does_not_override_a_changed_fact(self):
        for a,b in [("20 days", "30 days"), ("10 hours", "10 minutes"),
                    ("Wednesday", "Friday"), ("permitted", "prohibited"), ("2.5%", "2.7%")]:
            with self.subTest(a=a):
                old, new = [single("The standard policy states " + v) for v in (a,b)]
                match = compare_pair("b.txt", new, "a.txt", old)
                self.assertEqual(match["classification"], "potential_conflict")
                self.assertFalse(match["automatic"])
                self.assertEqual(match["similarity"], 1.)
                self.assertTrue(match["changes"])

    def test_distinct_scope_and_extra_passage(self):
        old = single("Employees receive 25 days of leave.")
        self.assertEqual(compare(single("Contractors receive 15 days of leave."),old)["classification"],
                         "complementary")
        extra = Profile("",old.chunks,old.lines + ["Submit requests by email."],np.eye(2))
        result = compare(old,extra)
        self.assertEqual(result["coverage"],.5)
        self.assertEqual(result["classification"],"complementary")

    def test_identifier_determines_revision(self):
        a = single("Document ID: TAX17")
        match = compare_pair("new.txt",a,"old.txt",a)
        self.assertTrue(match["automatic"])
        self.assertEqual(match["classification"], "revision")

    def test_blockwise_matches(self):
        rng = np.random.default_rng(123)
        a, b = rng.normal(size=(271,10)), rng.normal(size=(385,10))
        a /= np.linalg.norm(a,axis=1,keepdims=True)
        b /= np.linalg.norm(b,axis=1,keepdims=True)
        x, y, i, j = nearest(a,b)
        scores = a @ b.T
        np.testing.assert_allclose(x,scores.max(axis=1))
        np.testing.assert_allclose(y,scores.max(axis=0))
        np.testing.assert_array_equal(i,scores.argmax(axis=1))
        np.testing.assert_array_equal(j,scores.argmax(axis=0))
