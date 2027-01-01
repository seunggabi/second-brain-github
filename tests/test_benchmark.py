"""The published benchmark table matches its raw results and its fixed questions. Measures nothing."""
import hashlib
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT / "benchmarks"))
import compare_upstream  # noqa: E402


class BenchmarkTest(unittest.TestCase):
    def test_the_tables_show_the_raw_results(self):
        self.assertEqual(compare_upstream.TABLE.read_text("utf-8"), compare_upstream.table(),
                         "Run python benchmarks/compare_upstream.py --table")
        readme = (ROOT / "README.md").read_text("utf-8")
        for row in compare_upstream.markdown(compare_upstream.short(json.loads(compare_upstream.RESULTS.read_text("utf-8")))):
            self.assertIn(row, readme)

    def test_the_probe_set_did_not_change_after_it_was_measured(self):
        now = hashlib.sha256(compare_upstream.PROBE.read_bytes()).hexdigest()
        for name, part in json.loads(compare_upstream.RESULTS.read_text("utf-8")).items():
            self.assertEqual(part["probe_sha256"], now, name)
        notes, questions = compare_upstream.probe()
        self.assertEqual([q["id"] for q in questions if set(q["gold"]) - {n["id"] for n in notes} or not q["gold"]], [])

    def test_the_scores_of_the_probe_set_follow_from_the_ranks(self):
        gold = {q["id"]: q["gold"] for q in compare_upstream.probe()[1]}
        saved = json.loads(compare_upstream.RESULTS.read_text("utf-8"))
        for row in saved["quality"]["probe"] + saved["upstream"]["probe"]:
            for k in (5, 10):
                share = sum(g in row["ranked"][:k] for g in gold[row["id"]]) / len(gold[row["id"]])
                self.assertAlmostEqual(row[f"recall{k}"], share, 3, row["id"])

    def test_a_side_is_named_only_when_the_sign_test_passes(self):
        better = compare_upstream.better
        for side, sign in (("here", 1), ("upstream", -1)):
            self.assertEqual(better([sign] * 6 + [0] * 9), side)  # p = 0.031
            self.assertEqual(better([sign] * 5), "no clear difference")  # p = 0.0625
            self.assertEqual(better([sign] * 8 + [-sign] * 2), "no clear difference")  # p = 0.109
        self.assertEqual(better([0, 0]), "no clear difference")

    def test_the_sample_takes_a_share_of_each_type(self):
        questions = [dict(id=i, category="ab"[i % 4 == 0]) for i in range(40)] + [dict(id=99, category="rare")]
        chosen = compare_upstream.stratified(questions, 8)
        self.assertEqual([q["id"] for q in chosen], [0, 4, 1, 2, 3, 5, 6, 7, 99])


if __name__ == "__main__":
    unittest.main()
