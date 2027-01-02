import contextlib
import io
import json
import os
import random
import threading
import unittest
from unittest.mock import patch

import brain
import cli
import dashboard
import feedback
import preferences
import store
from tests.test_brain import RepositoryTest


def waits_for_the_lock(case, path, change):
    """change must not read or write while another program holds the lock of path."""
    other = threading.Thread(target=change)
    with store.locked(path):
        other.start()
        other.join(0.3)
        case.assertTrue(other.is_alive(), "it did not wait for the lock")
    other.join(30)
    case.assertFalse(other.is_alive())


class FeedbackTest(RepositoryTest):
    def test_votes_stay_local_without_text_and_recall_is_unchanged(self):
        first = brain.remember("PLANTnote engine oil")["id"]
        second = brain.remember("PLANTnote engine filter")["id"]
        before, commits = feedback.preview("PLANTquery engine")["now"], self.github.commits
        query = "engine"
        order = feedback.preview(query)["now"]
        feedback.vote(order[0], "irrelevant", query)
        feedback.vote(order[1], "irrelevant", query)
        feedback.vote(order[1], "useful", "  ENGINE ")
        self.assertEqual([v["vote"] for v in feedback.votes()], ["irrelevant", "useful"])
        report = feedback.preview(query)
        self.assertEqual((report["now"], report["with_votes"]), (order, order[::-1]))
        # Without GitHub the same votes and the same local copy give the same result.
        with patch.object(store, "api", side_effect=AssertionError("network")):
            self.assertEqual(feedback.preview(query), report)
        self.assertEqual(set(order), {first, second})
        stored = feedback.path().read_text()
        self.assertNotIn("PLANT", stored)
        self.assertNotIn("engine", stored)
        self.assertNotIn(json.loads(stored)["salt"], json.dumps(feedback.votes()))
        self.assertEqual(self.github.commits, commits)
        self.assertEqual(feedback.votes(reset=True), [])
        self.assertFalse(feedback.path().exists())
        with self.assertRaises(ValueError):
            feedback.vote("0" * 32, "useful", query)

    def test_a_vote_waits_for_another_writer(self):
        key = brain.remember("a note")["id"]
        waits_for_the_lock(self, feedback.path(), lambda: feedback.vote(key, "useful", "note"))
        self.assertEqual(len(feedback.votes()), 1)

    def test_a_damaged_file_is_reported_and_kept(self):
        key = brain.remember("a note")["id"]
        feedback.vote(key, "useful", "note")
        self.assertEqual(feedback.path().stat().st_mode & 0o777, 0o600)
        for damaged in ('{"salt": "s", "votes": [1]}', "[" * 100_000):
            feedback.path().write_text(damaged)
            with self.assertRaisesRegex(ValueError, "damaged"):
                feedback.vote(key, "useful", "note")
            self.assertEqual(feedback.path().read_text(), damaged)
        self.assertEqual(feedback.votes(reset=True), [])


class RankingTest(RepositoryTest):
    """A fixed corpus: eight notes with the same word, newest first."""

    def setUp(self):
        super().setUp()
        for i in range(8):
            brain.remember(f"engine note number {i}")
        self.plain = self.search()

    def search(self, query="engine", limit=20):
        return [r["id"] for r in brain.search_memories(query, limit=limit)]

    def output(self):
        recalled = brain.recall("engine", topK=3)
        return json.dumps([brain.search_memories("engine", limit=3), recalled])

    def test_off_reads_no_vote_and_changes_no_byte(self):
        before = self.output()
        feedback.vote(self.plain[3], "useful", "engine")
        with patch.object(feedback, "read", side_effect=AssertionError("read")):
            self.assertEqual(self.output(), before)
        self.assertEqual(preferences.TABLE["rank_by_votes"].default, False)

    def test_preview_and_search_give_the_same_order_and_reset_restores_it(self):
        feedback.vote(self.plain[5], "useful", "engine")
        feedback.vote(self.plain[0], "irrelevant", "ENGINE ")
        feedback.enable(True)
        report = feedback.preview("engine")
        self.assertEqual((report["now"], report["with_votes"]), (self.plain, self.search()))
        self.assertNotEqual(self.search(), self.plain)
        self.assertEqual(self.search("note"), self.plain)
        self.assertEqual([r["id"] for r in brain.recall("engine", topK=8)["results"]], self.search())
        self.assertEqual([r["id"] for r in dashboard.load(dict(
            query="engine", mode="keyword", tag="", project=""))["rows"]], self.search())
        feedback.votes(reset=True)
        self.assertEqual(self.search(), self.plain)

    def test_a_vote_brings_in_nothing_and_the_bound_holds(self):
        feedback.vote(self.plain[3], "useful", "engine")
        feedback.enable(True)
        self.assertEqual(self.search(limit=3), self.plain[:3])
        self.assertEqual({r["id"] for r in brain.recall("engine", topK=3)["results"]}, set(self.plain[:3]))
        rows, worst = [dict(id=str(i)) for i in range(12)], 0
        for seed in range(3000):
            choose = random.Random(seed)
            votes = {r["id"]: choose.choice((None, *feedback.VOTES)) for r in rows}
            with patch.object(feedback, "mine", return_value=votes):
                found = feedback.arrange({}, "engine", rows)
            self.assertCountEqual(found, rows)
            worst = max([worst, *(abs(i - int(r["id"])) for i, r in enumerate(found))])
        self.assertEqual(worst, 6)

    def test_the_note_named_by_id_stays_first(self):
        key = self.plain[2]
        brain.remember(f"see {key} for the engine")
        found = self.search(key)
        self.assertEqual(found[0], key)
        feedback.vote(key, "irrelevant", key)
        feedback.enable(True)
        self.assertEqual(self.search(key), found)

    def test_another_account_or_repository_gets_the_plain_order(self):
        feedback.vote(self.plain[3], "useful", "engine")
        feedback.enable(True)
        voted = self.search()
        with patch.dict(os.environ, BRAIN_GH_USER="somebody-else"):
            self.assertEqual(self.search(), self.plain)
        with patch.object(store, "repository", return_value="octocat/other"):
            self.assertIsNone(feedback.read())
        self.assertNotEqual(voted, self.plain)
        self.assertEqual(self.search(), voted)

    def test_damaged_votes_give_the_plain_order(self):
        feedback.vote(self.plain[3], "useful", "engine")
        feedback.enable(True)
        for damaged in ("no json", '{"salt": 1}', "[]"):
            feedback.path().write_text(damaged)
            self.assertEqual(self.search(), self.plain)
        feedback.path().unlink()
        feedback.path().mkdir()
        self.addCleanup(feedback.path().rmdir)
        self.assertEqual(self.search(), self.plain)
        feedback.settings_file().write_text("no json")
        self.assertFalse(feedback.enabled())

    def test_the_command_line_can_ask_without_votes_and_reset_needs_a_yes(self):
        feedback.vote(self.plain[3], "useful", "engine")
        feedback.enable(True)

        def run(*argv):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                return cli.main([*argv, "--json"]), out.getvalue()
        for plain, expected in (([], self.search()), (["--no-votes"], self.plain)):
            code, out = run("search_memories", "--query", "engine", *plain)
            self.assertEqual((code, [r["id"] for r in json.loads(out)]), (0, expected))
        self.assertFalse(feedback.PLAIN.get())
        self.assertEqual(run("votes", "--reset")[0], 2)
        self.assertEqual(len(feedback.votes()), 1)
        self.assertEqual(run("votes", "--reset", "--yes")[0], 0)
        self.assertEqual(feedback.votes(), [])


if __name__ == "__main__":
    unittest.main()
