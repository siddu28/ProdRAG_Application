import unittest
from evals.baseline.score import judgments, metrics


class TestScores(unittest.TestCase):
    def test_overlap_and_partial_spans(self):
        text = "abc def ghi"
        sample = dict(evidence=[dict(document="a",start=0,end=len(text))], relevant_contexts=[text])
        chunks = {0:dict(document="a",start=0,end=7),1:dict(document="a",start=4,end=11),
                  2:dict(document="b",start=0,end=11)}
        spans,overlap,weights = judgments(sample,chunks,{"a":text})
        self.assertEqual(weights,{0:2/3,1:2/3})
        partial = metrics([2,0],spans,overlap,set(weights))
        self.assertEqual(partial["evidence_coverage"],2/3)
        self.assertEqual(partial["recall"],.5)
        self.assertEqual(partial["precision"],.5)
        self.assertEqual(partial["mrr"],.5)
        self.assertEqual(partial["complete"],0)
        self.assertAlmostEqual(partial["ndcg"],.386852807)
        both = metrics([0,1,2],spans,overlap,set(weights))
        self.assertEqual(both["complete"],1)
        self.assertEqual(both["ndcg"],1)
        self.assertEqual(both["precision"],2/3)

    def test_multiple_evidence_units_and_miss(self):
        spans=[{1,2},{1}]
        overlap={0:{0:{1,2}},1:{1:{1}}}
        self.assertEqual(metrics([0],spans,overlap,{0,1})["evidence_coverage"],.5)
        self.assertEqual(metrics([1,0],spans,overlap,{0,1})["complete"],1)
        self.assertFalse(any(metrics([2],spans,overlap,{0,1}).values()))
