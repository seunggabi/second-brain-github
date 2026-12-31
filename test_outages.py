"""Provider failures from local fixtures: bounded retries, no duplicate writes and messages that say what to do."""
import json
import os
import subprocess
import tempfile
import time
import unittest
from datetime import datetime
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

    def refused(self, output, limits):
        """Run a write that GitHub refuses, and answer the question about the limits with `limits`."""
        def run(args, **_):
            if args[-1] == "rate_limit":
                return subprocess.CompletedProcess(args, 0, json.dumps(dict(resources=limits)).encode(), b"")
            return subprocess.CompletedProcess(args, 1, output.get("stdout", b""), output.get("stderr", b""))
        # A limit is remembered on purpose, so each case needs its own memory of it.
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, BRAIN_CACHE_DIR=folder), \
                patch.dict(store.limits._until, clear=True), patch.object(store.subprocess, "run", side_effect=run) as calls, \
                self.assertRaisesRegex(RuntimeError, "rate limit is reached") as caught:
            REAL_API("graphql", dict(query="mutation"))
        # Refused, so nothing was saved: not the "may or may not" kind. And the write is sent once.
        self.assertIs(type(caught.exception), RuntimeError)
        self.assertEqual([c.args[0][-1] for c in calls.call_args_list], ["-", "rate_limit"])
        return str(caught.exception)

    def test_a_primary_rate_limit_says_when_to_try_again(self):
        reset = 1_900_000_000
        limits = dict(core=dict(remaining=5, reset=reset + 999), graphql=dict(remaining=0, reset=reset))
        when = f"{datetime.fromtimestamp(reset).astimezone():%Y-%m-%d %H:%M %z}"
        message = self.refused(dict(stderr=b"gh: API rate limit exceeded for user ID 1. (HTTP 403)"), limits)
        self.assertIn(f"Try again after {when}.", message)
        self.assertNotIn("user", message)
        # With the headers that GitHub sends, the time is known without a second question.
        reset = int(time.time()) + 600
        when = f"{datetime.fromtimestamp(reset + 1).astimezone():%Y-%m-%d %H:%M}"
        answer = subprocess.CompletedProcess([], 1, (
            f"HTTP/2.0 200 OK\r\nX-RateLimit-Remaining: 0\r\nX-RateLimit-Reset: {reset}\r\n\r\n"
            '{"errors":[{"type":"RATE_LIMITED"}]}').encode(), b"")
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, BRAIN_CACHE_DIR=folder), \
                patch.dict(store.limits._until, clear=True), patch.object(store.subprocess, "run", return_value=answer) as calls, \
                self.assertRaisesRegex(store.limits.RateLimited, f"Try again after {when}.*Nothing was changed"):
            REAL_API("graphql", dict(query="mutation"))
        self.assertEqual(calls.call_count, 1)

    def test_a_secondary_rate_limit_says_to_wait(self):
        limits = dict(core=dict(remaining=5, reset=1), graphql=dict(remaining=5, reset=1))
        for stderr in (b"gh: You have exceeded a secondary rate limit (HTTP 403)", b"gh: Too Many (HTTP 429)"):
            with self.subTest(stderr):
                self.assertIn("Wait a few minutes", self.refused(dict(stderr=stderr), limits))

    def test_a_hung_or_missing_gh(self):
        for error, message in ((subprocess.TimeoutExpired("gh", 60), "Check your connection and retry"),
                               (FileNotFoundError(), "Install it from")):
            with self.subTest(message), patch.object(store.subprocess, "run", side_effect=error), \
                    self.assertRaisesRegex(RuntimeError, message):
                REAL_API("graphql", dict(query="query"))


if __name__ == "__main__":
    unittest.main()
