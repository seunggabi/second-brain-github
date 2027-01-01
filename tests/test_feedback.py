import json
import threading
import unittest
from unittest.mock import patch

import brain
import feedback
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


if __name__ == "__main__":
    unittest.main()
