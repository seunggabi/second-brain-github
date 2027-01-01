"""Provider failures from local fixtures: bounded retries, no duplicate writes and messages that say what to do."""
import contextlib
import os
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

import brain
import limits
import store
from tests.test_brain import REAL_API
from tests.test_store import StoreTest


class OutageTest(StoreTest):
    def commits(self, fail=None, before=False):
        """Count commit attempts, and let fail() raise instead of GitHub's answer."""
        real, seen = self.github.api, []

        def api(path, payload=None):
            if payload and payload["query"].startswith("mutation"):
                seen.append(payload)
                if fail and before:
                    fail()
                answer = real(path, payload)
                if fail:
                    fail()
                return answer
            return real(path, payload)
        return patch.object(store, "api", api), seen

    def texts(self):
        return sorted(r["text"] for r in store.load().entries.values())

    def test_a_read_that_stays_stale_stops_after_the_retry_limit(self):
        def stale():
            raise store.Conflict("The repository changed during this request. Refresh and retry.")
        fake, seen = self.commits(stale, before=True)
        with fake, self.assertRaisesRegex(store.Conflict, "Refresh and retry"):
            brain.save_memory("one")
        self.assertEqual(len(seen), store.RETRIES)
        self.assertEqual(self.texts(), [])

    def test_a_date_from_the_text_is_never_lost_with_the_answer(self):
        def lost():
            raise store.Offline("No answer")
        with patch.object(brain.dates, "sets_due", lambda: True), patch.object(brain, "today", lambda: "2027-01-01"):
            for before, there in ((True, []), (False, ["2027-06-05"])):
                fake, seen = self.commits(lost, before=before)
                with self.subTest(before=before):
                    with fake, contextlib.suppress(RuntimeError):
                        brain.remember("Call Kim on June 5")
                    # The note and its date are one commit, so there is never one without the other.
                    self.assertEqual([r.get("due") for r in store.load().entries.values()], there)
            again = brain.remember("Call Kim on June 5")
        self.assertEqual((again["created"], [r["due"] for r in store.load().entries.values()]), (False, ["2027-06-05"]))

    def test_a_timeout_after_the_write_does_not_write_twice(self):
        def timeout():
            raise store.Unconfirmed("GitHub did not respond in time.")
        fake, seen = self.commits(timeout)
        with fake:
            brain.save_memory("one")
        self.assertIs(brain.save_memory("one")["created"], False)
        self.assertEqual((len(seen), self.texts()), (1, ["one"]))

    def test_a_timeout_before_the_write_is_reported_and_can_be_repeated(self):
        def timeout():
            raise store.Unconfirmed("GitHub did not respond in time.")
        fake, seen = self.commits(timeout, before=True)
        with fake, self.assertRaisesRegex(store.Unconfirmed, "Read the note before you try again"):
            brain.save_memory("one")
        self.assertEqual((len(seen), self.texts()), (1, []))
        brain.save_memory("one")
        self.assertEqual(self.texts(), ["one"])

    def test_a_truncated_tree_is_not_read_as_an_empty_repository(self):
        real = self.github.api

        def api(path, payload=None):
            return dict(truncated=True, tree=[]) if "/git/trees/" in path else real(path, payload)
        with patch.object(store, "api", api), self.assertRaisesRegex(ValueError, "Use a dedicated repository"):
            brain.save_memory("one")
        self.assertEqual(self.github.files, {"README.md": "x"})

    def test_a_rate_limit_says_when_to_try_again_and_that_nothing_was_saved(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        reset = int(time.time()) + 900
        for number, head in enumerate((f"HTTP/2.0 403 Forbidden\nX-Ratelimit-Remaining: 0\nX-Ratelimit-Reset: {reset}",
                                       "HTTP/2.0 429 Too Many Requests\nRetry-After: 900")):
            answer = subprocess.CompletedProcess([], 1, f"{head}\n\n{{}}".encode(), b"gh: rate limit for user ID 1")
            with self.subTest(head), patch.dict(os.environ, BRAIN_CACHE_DIR=f"{folder.name}/{number}"), \
                    patch.dict(limits._until, clear=True), \
                    patch.object(store.subprocess, "run", return_value=answer) as calls, \
                    self.assertRaises(RuntimeError) as caught:
                REAL_API("graphql", dict(query="mutation"))
            # Refused, so nothing was saved: not the "may or may not" kind. And the write is sent once.
            self.assertNotIsInstance(caught.exception, store.Unconfirmed)
            self.assertEqual(calls.call_count, 1)
            self.assertRegex(str(caught.exception), r"Try again after \d{4}-\d\d-\d\d \d\d:\d\d:\d\d .*Nothing was changed")
            self.assertNotIn("user", str(caught.exception))

    def test_a_hung_or_missing_gh(self):
        for error, message in ((subprocess.TimeoutExpired("gh", 60), "Check your connection and retry"),
                               (FileNotFoundError(), "Install it from")):
            with self.subTest(message), patch.object(store.subprocess, "run", side_effect=error), \
                    self.assertRaisesRegex(RuntimeError, message):
                REAL_API("graphql", dict(query="query"))


if __name__ == "__main__":
    unittest.main()
