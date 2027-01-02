import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import brain
import cli
import compare
import feedback
import preferences
import proposals
import simulate
import store
from tests.test_brain import RepositoryTest
from tests.test_proposals import ProposalTest


def model(close, width=2):
    """A model that gives each text the wanted closeness to any query. It has a rule, so the real search would save vectors."""
    import numpy as np

    def encode(texts):
        rows = [[close(t), (1 - close(t) ** 2) ** 0.5] for t in texts]
        return np.array([row + [0] * (width - 2) for row in rows])
    return SimpleNamespace(encode=encode, tokenizer=None, rule="r", name="m", license="x")


class SettingsCompareTest(RepositoryTest):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        for item in (patch.dict(os.environ, HOME=folder.name),
                     patch.object(brain, "prepare", lambda text, _: text)):
            item.start()
            self.addCleanup(item.stop)
        # The query is close to itself, the first note to it by 0.3 and the second by 0.9.
        close = {"harbor": 1.0, "weak note": 0.3, "near note": 0.9}
        self.active = model(lambda text: close.get(text, 0.0))
        self.weak, self.near = (brain.remember(t)["id"] for t in ("weak note", "near note"))

    def ready(self):
        for item in (patch.object(brain, "embedding_model", lambda: self.active),
                     patch.object(brain, "model_state", return_value="ready")):
            item.start()
            self.addCleanup(item.stop)

    def files(self):
        return {str(p): p.read_bytes() for folder in (self.home, Path(os.environ["BRAIN_CACHE_DIR"]))
                for p in folder.rglob("*") if p.is_file() and not p.name.endswith(".lock")}

    def test_a_setting_moves_results_and_writes_nothing(self):
        self.ready()
        store.load()
        before, commits = self.files(), self.github.commits
        found = simulate.settings(["harbor"], "search_least_meaning", "40")
        self.assertEqual(self.files(), before)
        self.assertEqual(self.github.commits, commits)
        answer = found["queries"][0]
        self.assertEqual((answer["lost"], answer["added"], answer["mode"]), ([self.weak], [], ["hybrid", "hybrid"]))
        self.assertEqual(found["values"], [20, 40])
        self.assertEqual([r["why"][0]["meaning"] for r in answer["results"]], [0.9, 0.3])
        self.assertEqual(len(answer["milliseconds"]), 2)
        self.assertEqual((brain.OTHER_MODEL.get(), brain.TRIED.get()), (None, {}))
        # The stored side is what recall gives.
        self.assertEqual([r["id"] for r in brain.recall("harbor")["results"]],
                         [r["id"] for r in answer["results"] if r["rank"][0]])

    def test_a_held_note_is_in_no_answer(self):
        self.ready()
        row = {**store.load().entries[self.near], "tags": ["held:test"]}
        self.github.files[store.entry_path(self.near)] = store.dump(row)
        self.github.commits += 1
        answer = simulate.settings(["harbor"], "search_least_meaning", "10")["queries"][0]
        self.assertEqual([r["id"] for r in answer["results"]], [self.weak])

    def test_the_same_value_moves_nothing(self):
        self.ready()
        found = simulate.settings(["harbor"], "search_least_meaning", "20")
        answer = found["queries"][0]
        self.assertTrue(found["identical"])
        self.assertEqual((answer["added"], answer["lost"], answer["moved"]), ([], [], []))

    def test_votes_move_one_side_and_stay(self):
        self.ready()
        feedback.vote(self.weak, "useful", "harbor")
        saved = feedback.path().read_bytes()
        answer = simulate.settings(["harbor"], "rank_by_votes", "on")["queries"][0]
        self.assertEqual(sorted(answer["moved"]), sorted([self.weak, self.near]))
        self.assertEqual(feedback.path().read_bytes(), saved)
        self.assertFalse(feedback.enabled())

    def test_without_the_model_it_says_so_and_downloads_nothing(self):
        found = simulate.settings(["weak"], "search_least_meaning", "40")
        self.assertIn("only words were matched", found["fallback"])
        self.assertEqual(found["queries"][0]["mode"], ["keyword", "keyword"])
        brain.download_model.assert_not_called()

    def test_lost_access_shows_nothing_and_a_stop_leaves_no_trace(self):
        self.ready()
        with patch.object(store, "repository_info", side_effect=ValueError("denied")), self.assertRaisesRegex(ValueError, "denied"):
            simulate.settings(["harbor"], "search_least_meaning", "40")
        before = self.files()
        with patch.object(brain, "rank", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            simulate.settings(["harbor"], "search_least_meaning", "40")
        self.assertEqual((brain.OTHER_MODEL.get(), brain.TRIED.get()), (None, {}))
        self.assertEqual(set(self.files()) - set(before) - {str(store.cache_path("user/notes"))}, set())

    def test_another_model_is_compared_and_its_size_named(self):
        self.ready()
        folder = self.home / "other"
        folder.mkdir()
        with self.assertRaisesRegex(ValueError, "model folder needs"):
            simulate.settings(["harbor"], first="active", second=str(folder))
        close = {"harbor": 1.0, "weak note": 0.9, "near note": 0.3}
        other = model(lambda text: close.get(text, 0.0), width=3)
        with patch.object(compare, "adapter", return_value=other), patch("tokenizers.Tokenizer.from_file"):
            found = simulate.settings(["harbor"], first="active", second=str(folder))
        self.assertEqual(found["dimensions"], [2, 3])
        self.assertIn("cannot be compared", found["stored_vectors"])
        self.assertEqual(found["queries"][0]["moved"], [self.weak, self.near])

    def test_the_command_takes_queries_and_changes_no_setting(self):
        self.ready()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["settings", "search_least_meaning", "40", "--compare", "harbor", "--json"]), 0)
            self.assertEqual(cli.main(["settings", "trash_days", "3", "--compare", "harbor", "--json"]), 1)
        self.assertEqual(preferences.TABLE["search_least_meaning"].read(), 20)


class ProposalImpactTest(ProposalTest):
    def test_lost_and_new_answers_and_session_lines_without_a_write(self):
        keys = self.notes("first harbor note", "second harbor note")
        number = self.tag(keys, "zebra")["proposal"]["number"]
        store.load()
        def files():
            # The copy of the notes is refreshed by every read.
            return {str(p): p.read_bytes() for folder in (self.home.parent, Path(os.environ["BRAIN_CACHE_DIR"]))
                    for p in folder.rglob("*") if p.is_file() and p.suffix != ".lock"}
        before, commits, saved = [store.load().entries[k] for k in keys], self.github.commits, files()
        found = simulate.proposal(number, ["zebra"])
        self.assertEqual(files(), saved)
        self.assertEqual(sorted(found["queries"][0]["added"]), sorted(keys))
        self.assertEqual((self.github.commits, [store.load().entries[k] for k in keys]), (commits, before))
        self.assertEqual(found["sessions"][0]["omitted"], [])

    def test_a_move_into_an_excluded_project_takes_the_lines_away(self):
        keys = self.notes("first harbor note", "second harbor note")
        number = self.ai("bulk_edit", ids=keys, project="b", apply=True)["proposal"]["number"]
        preferences.change("excluded", add=["b"], apply=True)
        sessions = {s["project"]: s for s in simulate.proposal(number, [])["sessions"]}
        self.assertEqual(len(sessions["a"]["omitted"]), 2)
        self.assertEqual(sessions["b"]["added"], [])

    def test_a_stale_proposal_is_refused(self):
        keys = self.notes("first harbor note", "second harbor note")
        number = self.ai("bulk_edit", ids=keys, project="b", apply=True)["proposal"]["number"]
        brain.update(keys[0], project="c")
        with self.assertRaisesRegex(ValueError, "stale"):
            simulate.proposal(number, ["harbor"])


del ProposalTest

if __name__ == "__main__":
    unittest.main()
