import contextlib
import io
import json
import os
import subprocess
import sys
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

import brain
import jobs
import limits
import maintenance
import reminders
import store
from test_brain import RepositoryTest

BERLIN, SEOUL, NEW_YORK = (ZoneInfo(n) for n in ("Europe/Berlin", "Asia/Seoul", "America/New_York"))

REAL_API = store.api


def utc(*parts):
    return datetime(*parts, tzinfo=timezone.utc)


class JobTest(RepositoryTest):
    def setUp(self):
        super().setUp()
        self.runs, self.at = [], utc(2026, 6, 17, 10)
        item = patch.object(jobs, "now", lambda: self.at)
        item.start()
        self.addCleanup(item.stop)
        self.place("UTC")
        self.addCleanup(time.tzset)

    def place(self, name):
        item = patch.dict(os.environ, TZ=name)
        item.start()
        self.addCleanup(item.stop)
        time.tzset()

    def go(self, job="maintain", error=None, again=False):
        def action():
            self.runs.append(self.at)
            if error:
                raise error
            return True, 7
        return jobs.attempt(job, action, again)

    def row(self, job="maintain"):
        return jobs.read()["jobs"][job]

    def test_a_missed_job_runs_once_after_a_long_sleep(self):
        for job in ("maintain", "weekly"):
            with self.subTest(job):
                self.runs.clear()
                self.assertEqual([self.go(job) for _ in range(3)], ["ran", "done", "done"])
                self.at += timedelta(days=30, hours=5)
                self.assertEqual([self.go(job) for _ in range(3)], ["ran", "done", "done"])
                self.assertEqual(len(self.runs), 2)
        self.assertEqual([self.go("reminders") for _ in range(2)], ["ran", "ran"])

    def test_two_workers_at_the_same_moment(self):
        done = Path(os.environ["BRAIN_CACHE_DIR"], "done.txt")
        code = ("import sys, time, jobs, store\nstore.graphql = lambda *a, **k: dict(repository=dict(visibility='PRIVATE'))\ndef action():\n    open(sys.argv[1], 'a').write('x')\n    time.sleep(1)\n    return True, 1\n"
                "print(jobs.attempt('maintain', action))")
        workers = [subprocess.Popen([sys.executable, "-c", code, done], stdout=subprocess.PIPE, text=True,
                                    cwd=Path(__file__).parent, env=dict(os.environ, BRAIN_REPO="user/notes")) for _ in range(4)]
        said = sorted(w.communicate(timeout=30)[0].strip() for w in workers)
        self.assertEqual((done.read_text(), said.count("ran")), ("x", 1), said)
        self.assertLessEqual(set(said), {"ran", "running", "done"})

    def test_a_stopped_run_frees_its_job_after_the_limit_and_counts(self):
        owner, _ = jobs.claim("maintain")
        self.assertEqual({r["job"]: r["state"] for r in jobs.status()["jobs"]}["maintain"], "running")
        self.at += jobs.LEASE - timedelta(minutes=1)
        self.assertEqual(self.go(), "running")
        self.at += timedelta(minutes=2)
        self.assertEqual(self.go(), "ran")
        # The first worker wakes up late. It must not touch what the second one wrote.
        before = self.row()
        jobs.release("maintain", owner, error="failed")
        self.assertEqual(self.row(), before)
        self.at += timedelta(days=1)
        for _ in range(jobs.RETRIES):
            self.assertTrue(jobs.claim("maintain")[0])
            self.at += timedelta(minutes=31)
        self.assertEqual((self.go(), len(self.runs)), ("gave up", 1), "a job that crashes does not start every hour")

    def test_the_retry_budget_and_a_retry_by_hand(self):
        for _ in range(jobs.RETRIES):
            with self.assertRaises(ValueError):
                self.go(error=ValueError("secret text"))
        self.assertEqual((self.go(), self.row()["failed"], len(self.runs)), ("gave up", 3, 3))
        self.assertNotIn("secret", jobs.state_path().read_text())
        self.assertEqual(self.go(again=True), "ran")
        self.assertEqual((self.row()["failed"], self.row()["count"], self.row()["error"]), (0, 7, ""))
        self.assertEqual((self.go(), self.go(again=True)), ("done", "ran"))
        with self.assertRaises(ValueError):
            self.at += timedelta(days=1)
            self.go(error=ValueError())
        self.at += timedelta(days=1)
        self.assertEqual(self.go(), "ran", "a new day has a new budget")

    def test_a_weekly_job_that_gave_up_is_tried_the_next_day(self):
        for _ in range(jobs.RETRIES):
            with self.assertRaises(ValueError):
                self.go("weekly", error=ValueError())
        self.assertEqual((self.go("weekly"), self.row("weekly")["next"]), ("gave up", "2026-06-18T00:00:00+00:00"))
        self.at += timedelta(days=1)
        self.assertEqual(self.go("weekly"), "ran")

    def test_offline_and_a_request_limit_use_no_retry(self):
        for _ in range(5):
            self.assertEqual(self.go(error=store.Offline()), "offline")
        self.assertEqual((self.row()["failed"], self.row()["error"]), (0, "offline"))
        limit = limits.RateLimited((self.at + timedelta(minutes=40)).timestamp())
        self.assertEqual([self.go(error=limit), self.go()], ["limited", "waiting"])
        self.at += timedelta(minutes=41)
        self.assertEqual((self.go(), self.row()["failed"]), ("ran", 0))

    def test_both_days_of_a_daylight_saving_change(self):
        for start, hours in ((utc(2026, 3, 28, 23), 23), (utc(2026, 10, 24, 22), 25)):
            with self.subTest(hours):
                # Every hour of the short and the long day, and one more.
                keys = [jobs.key("maintain", start + timedelta(hours=n), BERLIN) for n in range(hours + 1)]
                self.assertEqual((len(set(keys[:-1])), len(set(keys))), (1, 2))
                hourly = {jobs.key("reminders", start + timedelta(hours=n), BERLIN) for n in range(hours)}
                self.assertEqual(len(hourly), hours, "the repeated hour is its own hour")
                day = jobs.period("maintain", start, BERLIN)
                row = dict(jobs.EMPTY, done=f"maintain@{day}")
                self.assertEqual(jobs.next_run("maintain", row, start, BERLIN), start + timedelta(hours=hours))
                # The same with the time zone of the computer.
                self.place("Europe/Berlin")
                self.at, count = start, len(self.runs)
                for _ in range(hours):
                    self.go()
                    self.at += timedelta(hours=1)
                self.assertEqual(len(self.runs) - count, 1)
                self.assertEqual(datetime.fromisoformat(self.row()["next"]), start + timedelta(hours=hours))

    def test_a_changed_time_zone(self):
        self.place("Asia/Seoul")
        self.at = utc(2026, 6, 16, 23)
        self.assertEqual((self.go(), self.row()["done"]), ("ran", "maintain@2026-06-17"))
        self.assertEqual(jobs.status()["zone"], "Asia/Seoul")
        # Still the evening of the 16th there.
        self.place("America/New_York")
        self.assertEqual((jobs.status()["before"], jobs.status()["zone"], self.go()), ("Asia/Seoul", "America/New_York", "done"))
        self.at = utc(2026, 6, 17, 12)
        self.assertEqual(self.go(), "done")
        self.at = utc(2026, 6, 18, 12)
        self.assertEqual(self.go(), "ran")
        self.assertEqual([jobs.key("maintain", utc(2026, 6, 16, 23), z) for z in (SEOUL, NEW_YORK)],
                         ["maintain@2026-06-17", "maintain@2026-06-16"])

    def test_a_clock_that_goes_back(self):
        right = self.at
        self.at = right + timedelta(days=400)
        self.assertEqual(self.go(), "ran")
        self.go("weekly", error=limits.RateLimited((self.at + timedelta(minutes=30)).timestamp()))
        jobs.claim("index")
        self.at = right
        self.assertEqual([self.go(j) for j in ("maintain", "weekly", "index")], ["ran"] * 3)
        self.assertEqual([self.go(j) for j in ("maintain", "weekly", "index")], ["done"] * 3)
        self.at += timedelta(days=1)
        jobs.claim("maintain")
        self.at -= timedelta(minutes=10)
        self.assertEqual(self.go(), "running", "a small step back does not let a second worker in")

    def test_a_damaged_state_file(self):
        self.go()
        whole = json.loads(jobs.state_path().read_text())
        for text in ("", "{", "[]", "null", '{"zone": 1, "jobs": []}', "[" * 100_000, json.dumps(dict(whole, jobs={}))):
            with self.subTest(text[:20]):
                jobs.state_path().write_text(text)
                self.assertEqual([self.go(), self.go()], ["ran", "done"])
        for name, value in dict(tried="x", done="maintain@2026-6-1", success="soon", next=1, wait="2026-06-17", failed=-1,
                                count="1", error="text", lease=dict(owner="a", until="")).items():
            with self.subTest(name):
                state = jobs.read()
                state["jobs"]["maintain"][name] = value
                jobs.state_path().write_text(json.dumps(state))
                self.assertEqual(self.go(), "ran")

    def test_an_unsettled_job_is_asked_again(self):
        self.assertEqual([jobs.attempt("weekly", lambda: (False, 0)) for _ in range(2)], ["ran", "ran"])


class RunTest(RepositoryTest):
    def setUp(self):
        super().setUp()
        for item in (patch.object(reminders.subprocess, "run"), patch.object(reminders.sys, "platform", "darwin")):
            item.start()
            self.addCleanup(item.stop)
        self.shown = reminders.subprocess.run

    def main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = reminders.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_status_and_dry_run_change_nothing_and_show_no_text(self):
        brain.remember("secret plan", "secret project", when=brain.today())
        every = ("--weekly", "--maintain", "--index")
        with patch.object(store, "api", side_effect=AssertionError("no request")):
            code, out, _ = self.main(*every, "--dry-run")
        self.assertEqual((code, out.count("would run"), jobs.state_path().exists()), (0, 4, False), out)
        commits = self.github.commits
        self.assertEqual(self.main(*every)[0], 0)
        self.assertEqual((self.shown.call_count, self.github.commits), (1, commits), "no job changes a note")
        kept = jobs.state_path().read_text()
        out = self.main("--status")[1] + self.main(*every, "--dry-run")[1]
        self.assertRegex(out, r"index: done, last success \d{4}-.*count 1, failed 0 of 3")
        self.assertRegex(out, r"maintain@\S+: done, next ")
        self.assertNotIn("secret", out + kept)
        self.assertEqual(jobs.state_path().read_text(), kept)
        self.assertEqual(self.main("setup", "--status")[0], 1)
        self.assertIn("--index", reminders.schedule(index=True))

    def test_offline_stops_quietly_and_the_next_run_repairs(self):
        brain.remember("pay", when=brain.today())
        lost = subprocess.CompletedProcess([], 1, b"", b"error connecting to api.github.com\ncheck your internet connection")
        with patch.object(store, "api", REAL_API), patch.object(store.subprocess, "run", return_value=lost):
            for _ in range(4):
                code, _, err = self.main("--maintain")
                self.assertEqual((code, "not reached" in err), (0, True), err)
        self.assertEqual((jobs.read()["jobs"]["maintain"]["failed"], jobs.read()["jobs"]["reminders"]["error"]), (0, "offline"))
        self.shown.reset_mock()
        self.assertEqual(self.main("--maintain")[0], 0)
        self.shown.assert_called_once()
        self.assertIsNotNone(maintenance.summary())

    def test_a_retry_runs_only_that_job(self):
        self.assertEqual(self.main("--maintain")[0], 0)
        with patch.object(maintenance, "run", wraps=maintenance.run) as run:
            code, out, _ = self.main("--retry", "maintain")
        self.assertEqual((code, out, run.call_count), (0, "maintain: ran\n", 1))
        self.assertEqual(jobs.read()["jobs"]["index"]["success"], "")

    def test_the_weekly_notice_stays_open_until_there_is_something(self):
        self.main("--weekly")
        self.assertEqual(jobs.read()["jobs"]["weekly"]["done"], "")
        with patch.object(reminders, "remind_weekly", return_value=2):
            self.main("--weekly")
        self.assertEqual(jobs.read()["jobs"]["weekly"]["count"], 2)
        self.assertNotEqual(jobs.read()["jobs"]["weekly"]["done"], "")

    def test_the_index_job_repairs_the_local_copy(self):
        key = brain.remember("Garden plan")["id"]
        store.load()
        path = store.cache_path("user/notes")
        cached = json.loads(path.read_text())
        name = store.entry_path(key)
        cached["blobs"][name][1] = cached["blobs"][name][1].replace("Garden", "Gxrden")
        path.write_text(json.dumps(cached))
        self.assertIn("Gxrden", store.load().entries[key]["text"], "a plain read trusts the copy")
        self.assertEqual(maintenance.check_index(), 1)
        self.assertEqual(store.load().entries[key]["text"], "Garden plan")


if __name__ == "__main__":
    unittest.main()
