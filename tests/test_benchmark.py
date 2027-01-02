"""The published benchmark table matches its raw results and its fixed questions. Measures nothing."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT / "benchmarks"))
import compare_upstream  # noqa: E402
import untuned  # noqa: E402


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

    def test_the_untuned_questions_follow_their_plan(self):
        self.assertEqual(untuned.check(), [])
        both = [untuned.load(half) for half in ("closed", "open")]
        for (notes, questions), counts in zip(both, ([150, 150, 80], [125, 125, 60]), strict=True):
            self.assertEqual([sum(q["kind"] == k for q in questions) for k in untuned.NAMES], counts)
            self.assertEqual([q["id"] for q in questions if q["gold"][0] not in q["haystack"]], [])
        self.assertFalse({n["text"] for n in both[0][0]} & {n["text"] for n in both[1][0]})

    def test_the_closed_questions_did_not_change_after_they_were_measured(self):
        if untuned.RESULTS.exists():
            for run in json.loads(untuned.RESULTS.read_text("utf-8")):
                self.assertEqual(run["set_sha256"], untuned.closed_digest(), run["commit"])

    def test_the_page_says_the_same_as_the_script_of_the_untuned_questions(self):
        run, groups = compare_upstream.untuned_groups()
        printed = untuned.summary(run["here"], run["upstream"]["probe"], first=True)[::2]
        for group, line in zip(groups, printed, strict=True):
            self.assertTrue(line.startswith("{name} ({n}), first 5: upstream {0:.3f}, here {1:.3f}, only upstream {losses}, only here {wins},".format(
                *group["recall5"], **group)), line)
            self.assertTrue(line.endswith(f"corrected {group['corrected']:.4f}: {group['better']}"), line)
        for row in run["here"] + run["upstream"]["probe"]:
            self.assertEqual(row["recall5"], float(row["id"].removeprefix("q-") in row["ranked"][:5]), row["id"])

    def test_no_second_run_after_a_change_of_the_closed_questions(self):
        upstream = dict(commit=compare_upstream.COMMIT, probe=[])
        runs = [dict(set_sha256="a", src_tree="1", upstream=upstream)]
        self.assertIsNone(untuned.kept_scores([], "a", "1"))
        self.assertIs(untuned.kept_scores(runs, "a", "2"), upstream)
        for digest, tree in (("a", "1"), ("b", "1"), ("b", "2")):
            with self.assertRaises(AssertionError):
                untuned.kept_scores(runs, digest, tree)

    def test_no_second_run_where_the_record_is_only_in_another_branch(self):
        with tempfile.TemporaryDirectory() as folder:
            root, name = Path(folder), ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
            untuned.git("init", "-q", "-b", "main", at=root)
            untuned.git(*name, "commit", "-q", "--allow-empty", "-m", "start", at=root)
            self.assertEqual(untuned.kept_runs(root), [])
            untuned.git("switch", "-q", "-c", "scored", at=root)
            (root / "benchmarks").mkdir()
            (root / "benchmarks/untuned.json").write_text('[{"commit": "a"}]', "utf-8")
            untuned.git("add", "-A", at=root)
            untuned.git(*name, "commit", "-q", "-m", "result", at=root)
            self.assertEqual(untuned.kept_runs(root), [{"commit": "a"}])
            untuned.git("switch", "-q", "main", at=root)
            with self.assertRaises(AssertionError):
                untuned.kept_runs(root)

    def test_an_older_sentence_is_seen_behind_another_number(self):
        self.assertEqual(untuned.spoken("30일과 12개, 2026년"), "삼십일과 십이개, 2026년")
        self.assertEqual(untuned.spoken("after 30 days"), "after 30 days")

    def test_a_shared_word_is_seen_behind_its_ending(self):
        self.assertTrue(untuned.shared("도서관에서 빌린 책", "도서관은 언제 닫나"))
        self.assertTrue(untuned.shared("The bakeries close early", "a bakery in town"))
        self.assertTrue(untuned.shared("방 번호는 512", "room 512"))
        self.assertFalse(untuned.shared("The dog sleeps in the hall", "where is the puppy at night"))
        self.assertTrue(untuned.shared("약을 먹는다", "무슨 약이 필요한가"))
        self.assertFalse(untuned.shared("고양이는 상자에서 잔다", "집에서 기르는 동물"))

    def test_the_number_of_untuned_questions_is_enough_for_the_difference_in_the_plan(self):
        for n, share, gap in ((143, 0.30, 0.15), (150, 0.30, 0.15), (68, 0.40, 0.25), (80, 0.40, 0.25)):
            self.assertGreaterEqual(untuned.power(n, share, gap), 0.8)
        self.assertLess(untuned.power(125, 0.30, 0.15), 0.8)

    def test_three_groups_are_corrected_as_three_tests(self):
        for given, wanted in (([0.01, 0.04, 0.03], [0.03, 0.06, 0.06]), ([0.5, 0.9, 0.01], [1, 1, 0.03])):
            for a, b in zip(untuned.holm(given), wanted, strict=True):
                self.assertAlmostEqual(a, b)
        kinds = [(kind, i) for kind in untuned.NAMES for i in range(20)]
        ours = [dict(id=f"{k}{i}", kind=k, recall5=1.0, recall10=1.0) for k, i in kinds]
        # Seven questions found by one side only: p = 0.016. Six: 0.031, which is not enough beside two others.
        theirs = [dict(r, recall5=float(i >= dict(zip(untuned.NAMES, (7, 6, 0)))[k])) for r, (k, i) in zip(ours, kinds)]
        self.assertEqual([line.split(": ")[-1] for line in untuned.summary(ours, theirs, first=True)[::2]],
                         ["here", "no clear difference", "no clear difference"])
        self.assertEqual([line.split(": ")[-1] for line in untuned.summary(ours, theirs, first=False)[::2]], ["for orientation only"] * 3)


class LanguageReportTest(unittest.TestCase):
    """benchmarks/languages.py judges each language on its own."""

    def setUp(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
        self.addCleanup(sys.path.pop, 0)
        import languages

        self.languages = languages
        self.questions = [("ko", "가", ["a"]), ("en", "b", ["b"]), ("cross", "c", ["c"])]

    def found(self, *orders, model="m"):
        return dict(model=model, orders=list(orders))

    def test_a_loss_in_one_language_fails_although_the_total_is_the_same(self):
        away = ["x1", "x2", "x3", "x4", "x5"]
        base = self.found(["a"], [*away, "b"], ["c"])
        candidate = self.found([*away, "a"], ["b"], ["c"])
        text, code = self.languages.report(self.questions, base, candidate)
        self.assertEqual(code, 1)
        self.assertIn("**Lost: Korean.**", text)
        self.assertIn("a: 1 to 6", text)
        self.assertEqual(self.languages.report(self.questions, base, base)[1], 0)

    def test_a_missing_run_or_another_model_is_incomplete(self):
        base = self.found(["a"], ["b"], ["c"])
        for candidate in None, self.found(["a"], ["b"], ["c"], model="n"):
            text, code = self.languages.report(self.questions, base, candidate)
            self.assertEqual(code, 2)
            self.assertIn("Incomplete", text)

    def test_the_questions_cover_every_group(self):
        notes, questions = self.languages.probe()
        self.assertEqual({group for group, _, _ in questions}, set(self.languages.GROUPS))
        self.assertTrue(all(set(answers) <= set(notes) for _, _, answers in questions))


if __name__ == "__main__":
    unittest.main()
