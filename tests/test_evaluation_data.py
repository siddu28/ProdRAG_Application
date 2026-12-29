import unittest

from ui.evaluation_data import read_answers, read_study, ranked_rows, selection_evidence


class EvaluationDataTests(unittest.TestCase):
    def test_archived_cutoffs_and_splits(self):
        for study, count in (("Chunk size", 5), ("Overlap", 9)):
            frame = read_study(study)
            for split, supported in (("Development",63), ("Additional",45), ("Pilot",18)):
                for stage, depths in (("vector",[1,3,5,10,15]), ("reranked",[1,3,5])):
                    for k in depths:
                        rows, n, total = ranked_rows(frame, split, stage, k)
                        self.assertEqual((len(rows),n), (count,supported))
                        self.assertGreater(total,n)
                        self.assertIn("256/32", set(rows.label))
                        for metric in ["evidence_coverage","precision","recall","mrr","ndcg","hit","complete"]:
                            self.assertTrue(rows[metric].between(0,1).all())

    def test_fine_overlap_separates_packed_and_ranked_scores(self):
        frame = read_study("Fine overlap")
        for split, n in (("Development",63), ("Additional",45), ("Boundary probes",12)):
            rows, scored, _ = ranked_rows(frame, split, "reranked", 10)
            self.assertEqual((len(rows),scored), (6,n))
            self.assertTrue((rows.evidence_coverage >= rows.coverage).all())
        self.assertIn("96.60%", selection_evidence("256/32"))
        self.assertIn("22.3%", selection_evidence("256/32"))

    def test_frozen_quality_and_counts(self):
        cfg, label, quality, held, answers, total, scored = read_answers()
        self.assertEqual((label,cfg["final_k"],total,scored), ("256/32",10,20,18))
        self.assertEqual((len(answers), answers.answerable.sum()), (30,27))
        self.assertEqual(answers[~answers.answerable].abstained.sum(), 3)
        self.assertEqual(answers.complete.sum(), 25)
        self.assertEqual(quality["Held-out"].round(4).tolist(), [.8037,.6759,.8659,.9630])
        self.assertEqual(held.at["input_tokens","n"],30)

