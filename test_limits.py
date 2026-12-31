import json
import os
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

import limits
import store

BODY = b'{"data": 1}'


def answer(status=200, body=BODY, **headers):
    head = "".join(f"{k.replace('_', '-')}: {v}\r\n" for k, v in headers.items())
    return subprocess.CompletedProcess([], int(status >= 400 or b"errors" in body),
                                       f"HTTP/2.0 {status} X\r\n{head}\r\n".encode() + body, b"gh: failed (HTTP %d)" % status)


class LimitTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.clock, self.slept, self.answers, self.sent = 1_800_000_000.0, [], [], []

        def sleep(seconds):
            # A save on another thread must get through while this one waits.
            self.assertTrue(limits._lock.acquire(blocking=False))
            limits._lock.release()
            self.slept.append(seconds)
            self.clock += seconds

        def run(args, input=None, **options):
            self.sent.append(input)
            return self.answers.pop(0)
        for target in (patch.dict(os.environ, BRAIN_CACHE_DIR=folder.name, BRAIN_GH_USER=""), patch.dict(limits._until, clear=True),
                       patch.object(limits.time, "time", lambda: self.clock), patch.object(limits.time, "sleep", sleep),
                       patch.object(store.subprocess, "run", run)):
            target.start()
            self.addCleanup(target.stop)

    def test_a_short_limit_is_waited_out(self):
        self.answers = [answer(429, b"{}", retry_after=5), answer()]
        self.assertEqual(store.api("x"), dict(data=1))
        self.assertAlmostEqual(sum(self.slept), 5)

    def test_a_long_limit_is_reported_and_shared_between_processes(self):
        self.answers = [answer(403, b"{}", x_ratelimit_remaining=0, x_ratelimit_reset=int(self.clock) + 900)]
        with self.assertRaises(limits.RateLimited) as caught:
            store.api("x")
        self.assertEqual(caught.exception.retry_at, self.clock + 901)
        limits._until.clear()
        with self.assertRaisesRegex(limits.RateLimited, "Try again after"):
            store.api("y")
        self.assertEqual((len(self.sent), self.slept), (1, []))
        with patch.dict(os.environ, GH_TOKEN="another"):
            self.answers = [answer()]
            store.api("x")
        self.clock += 902
        self.answers = [answer()]
        store.api("x")

    def test_limits_without_a_time_and_in_a_graphql_answer(self):
        for reply in (answer(403, b'{"message": "You have exceeded a secondary rate limit"}'),
                      answer(200, b'{"errors": [{"type": "RATE_LIMITED"}]}')):
            limits._until.clear()
            self.clock += 5000
            self.answers = [reply]
            with self.assertRaises(limits.RateLimited) as caught:
                store.api("x")
            self.assertEqual(caught.exception.retry_at, self.clock + 60)
        self.clock += 5000
        self.answers = [answer(403, b'{"message": "Not allowed"}', x_ratelimit_remaining=9)]
        with self.assertRaisesRegex(RuntimeError, "Check gh authentication"):
            store.api("x")

    def test_a_lost_answer_to_the_last_allowed_write_is_not_sent_again(self):
        for reset in (2, 900):
            limits._until.clear()
            self.sent, self.clock = [], self.clock + 5000
            self.answers = [answer(502, b"", x_ratelimit_remaining=0, x_ratelimit_reset=int(self.clock) + reset), answer()]
            with self.assertRaises(store.Unconfirmed):
                store.api("graphql", dict(query="mutation{}", variables={}))
            self.assertEqual(len(self.sent), 1)

    def test_a_write_is_tried_a_few_times_and_never_after_success(self):
        write = dict(query="mutation{}", variables={})
        self.answers = [answer(429, b"{}", retry_after=1) for _ in range(9)]
        with self.assertRaises(limits.RateLimited):
            store.api("graphql", write)
        self.assertEqual(len(self.sent), limits.TRIES)
        self.clock += 100
        # The last allowed request succeeded: only the next one has to wait.
        self.sent, self.answers = [], [answer(200, BODY, x_ratelimit_remaining=0, x_ratelimit_reset=int(self.clock) + 900)]
        self.assertEqual(store.api("graphql", write), dict(data=1))
        self.assertEqual(len(self.sent), 1)
        with self.assertRaises(limits.RateLimited):
            store.api("graphql", write)
        self.assertEqual(len(self.sent), 1)

    def test_a_damaged_file_does_not_stop_requests(self):
        path = limits.state_path(limits.account(dict(os.environ)))
        for text in ("{", "[]", json.dumps(dict(until=9e12)), '{"until": "x"}'):
            path.write_text(text)
            self.answers = [answer()]
            self.assertEqual(store.api("x"), dict(data=1))


class SharedReadTest(unittest.TestCase):
    def test_identical_reads_use_one_request_but_not_across_a_write(self):
        started, go, calls, results = threading.Event(), threading.Event(), [], []

        def slow():
            calls.append(1)
            started.set()
            go.wait(5)
            return len(calls)
        threads = [threading.Thread(target=lambda: results.append(limits.shared(("k",), slow))) for _ in range(3)]
        threads[0].start()
        started.wait(5)
        joined, future = threading.Semaphore(0), next(iter(limits._running.values()))
        wait = future.result
        future.result = lambda: (joined.release(), wait())[1]
        threads[1].start()
        threads[2].start()
        self.assertTrue(joined.acquire(timeout=5) and joined.acquire(timeout=5))
        limits.wrote()
        self.assertEqual(limits.shared(("k",), lambda: "fresh"), "fresh")
        go.set()
        for thread in threads:
            thread.join(5)
        self.assertEqual((len(calls), results), (1, [1, 1, 1]))
        self.assertEqual(limits._running, {})


if __name__ == "__main__":
    unittest.main()
