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


def quota(remaining, reset, limit=5000, resource="core", body=BODY):
    return answer(200, body, x_ratelimit_remaining=remaining, x_ratelimit_limit=limit, x_ratelimit_reset=int(reset),
                  x_ratelimit_resource=resource)


class ReserveTest(unittest.TestCase):
    def setUp(self):
        LimitTest.setUp(self)
        self.addCleanup(os.environ.pop, "BRAIN_GH_RESERVE", None)
        os.environ.pop("BRAIN_GH_RESERVE", None)
        self.reset = int(self.clock) + 900

    def background(self, path="x", payload=None):
        # Another process has nothing in memory, only the files.
        limits._until.clear()
        with limits.background():
            return store.api(path, payload)

    def test_background_work_stops_at_the_mark_and_people_go_on(self):
        self.answers = [quota(500, self.reset)]
        store.api("x")
        self.sent = []
        with self.assertRaises(limits.Deferred) as caught:
            self.background()
        self.assertEqual((caught.exception.retry_at, self.sent), (self.reset + 1, []))
        self.assertRegex(str(caught.exception), "500 of 5000 REST .* goes on after ")
        # A save, and a read, of a person.
        self.answers = [quota(499, self.reset), quota(498, self.reset)]
        store.api("x")
        store.api("x", method="DELETE")
        # GraphQL has its own allowance and its own mark.
        self.answers = [quota(4000, self.reset, resource="graphql")]
        self.background("graphql", dict(query="query{}"))
        self.clock = self.reset + 2
        self.answers = [quota(4999, self.clock + 3600)]
        self.assertEqual(self.background(), dict(data=1))

    def test_another_account_has_its_own_mark(self):
        self.answers = [quota(1, self.reset), quota(4000, self.reset)]
        store.api("x")
        with patch.dict(os.environ, GH_TOKEN="another"):
            store.api("x")
            self.answers = [quota(3999, self.reset)]
            self.background()
        with self.assertRaises(limits.Deferred):
            self.background()

    def test_missing_or_odd_headers_change_nothing(self):
        for reply in (answer(), answer(200, BODY, x_ratelimit_remaining=1), quota("few", self.reset), quota(1, 9e9),
                      quota(1, self.reset, resource="search")):
            self.answers = [reply, answer()]
            store.api("x")
            self.background()
        path = limits.state_path(limits.account(dict(os.environ)))
        path.with_name(path.name.replace("limit-", "budget-").replace(".json", "-core.json")).write_text("[")
        self.answers = [answer()]
        self.background()

    def test_the_quota_answer_and_the_setting_and_a_late_answer(self):
        row = dict(limit=5000, remaining=30, reset=self.reset)
        self.answers = [answer(200, json.dumps(dict(resources=dict(core=row, graphql=row))).encode())]
        store.api("rate_limit")
        # An older answer that arrives late does not give requests back.
        self.answers = [quota(4000, self.reset)]
        store.api("x")
        for path in ("x", "graphql"):
            with self.assertRaises(limits.Deferred):
                self.background(path)
        os.environ["BRAIN_GH_RESERVE"] = "10,40"
        self.answers = [quota(29, self.reset)]
        self.background()
        with self.assertRaises(limits.Deferred):
            self.background("graphql")
        os.environ["BRAIN_GH_RESERVE"] = "0"
        self.answers = [answer()]
        self.background("graphql")
        # Asking for the quota itself is free.
        os.environ["BRAIN_GH_RESERVE"] = "5000"
        self.answers = [answer()]
        self.background("rate_limit")

    def test_a_real_backoff_holds_everybody(self):
        self.answers = [answer(403, b"{}", x_ratelimit_remaining=0, x_ratelimit_reset=self.reset)]
        with self.assertRaises(limits.RateLimited):
            store.api("x")
        for call in (lambda: store.api("x"), self.background):
            with self.assertRaises(limits.RateLimited):
                call()
        self.assertEqual(len(self.sent), 1)

    def test_only_a_run_that_writes_is_bulk_work(self):
        marked = limits.bulk(lambda name, apply=False: limits._background.get())
        self.assertEqual((marked("x"), marked("x", True), marked("x", apply=False)), (False, True, False))
        with limits.background():
            self.assertTrue(marked("x"))
            with limits.foreground():
                self.assertFalse(marked("x"))
        self.assertFalse(limits._background.get())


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
