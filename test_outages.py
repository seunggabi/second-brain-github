"""Provider failures from local fixtures: bounded retries, no duplicate writes and messages that say what to do."""
import subprocess
import unittest
from unittest.mock import patch

import brain
import store
from test_brain import REAL_API
from test_store import StoreTest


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

    def test_rate_limits_are_not_retried_and_say_what_to_check(self):
        cases = dict(rest=dict(stderr=b"gh: API rate limit exceeded (HTTP 403)"),
                     secondary=dict(stderr=b"gh: You have exceeded a secondary rate limit (HTTP 429)"),
                     graphql=dict(stdout=b'{"errors":[{"type":"RATE_LIMITED"}]}'))
        for name, output in cases.items():
            done = subprocess.CompletedProcess([], 1, output.get("stdout", b""), output.get("stderr", b""))
            with self.subTest(name), patch.object(store.subprocess, "run", return_value=done) as run:
                with self.assertRaisesRegex(RuntimeError, "Check gh authentication") as caught:
                    REAL_API("graphql", dict(query="mutation"))
                # Refused, so nothing was saved: not the "may or may not" kind.
                self.assertIs(type(caught.exception), RuntimeError)
                self.assertEqual(run.call_count, 1)

    def test_a_hung_or_missing_gh(self):
        for error, message in ((subprocess.TimeoutExpired("gh", 60), "Check your connection and retry"),
                               (FileNotFoundError(), "Install it from")):
            with self.subTest(message), patch.object(store.subprocess, "run", side_effect=error), \
                    self.assertRaisesRegex(RuntimeError, message):
                REAL_API("graphql", dict(query="query"))


if __name__ == "__main__":
    unittest.main()
