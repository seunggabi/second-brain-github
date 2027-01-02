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
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

import brain
import jobs
import limits
import maintenance
import reminders
import store
from tests.test_brain import RepositoryTest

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

    def test_a_scheduled_job_stops_at_the_low_mark_says_why_and_still_frees_its_lease(self):
        marks, reset = [], self.at.timestamp() + 600

        def action():
            marks.append(limits._background.get())
            raise limits.Deferred(reset, 5, 5000, "graphql")
        with patch("sys.stderr", new_callable=io.StringIO) as said:
            self.assertEqual(jobs.attempt("maintain", action), "limited")
        self.assertIn("5 of 5000 GraphQL", said.getvalue())
        row = jobs.read()["jobs"]["maintain"]
        self.assertEqual((row["lease"], row["error"], datetime.fromisoformat(row["wait"]).timestamp()), (None, "limited", reset))
        # Reminders are what the user waits for, and a run that a person asks for is not held back.
        for job, again in (("reminders", False), ("maintain", True)):
            jobs.attempt(job, lambda: (marks.append(limits._background.get()), (True, 0))[1], again)
        self.assertEqual(marks, [True, False, False])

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
                                    cwd=Path(jobs.__file__).parent, env=dict(os.environ, BRAIN_REPO="user/notes")) for _ in range(4)]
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
        self.assertEqual((self.go(), len(self.runs)), ("waiting", 1), "a job that crashes does not start every hour")

    def test_the_retry_budget_and_a_retry_by_hand(self):
        for _ in range(jobs.RETRIES):
            with self.assertRaises(ValueError):
                self.go(error=ValueError("secret text"))
        self.assertEqual((self.go(), self.row()["failed"], len(self.runs)), ("waiting", 3, 3))
        self.assertNotIn("secret", jobs.state_path().read_text())
        self.assertEqual(self.go(again=True), "ran")
        self.assertEqual((self.row()["failed"], self.row()["count"], self.row()["error"]), (0, 7, ""))
        self.assertEqual((self.go(), self.go(again=True)), ("done", "ran"))
        with self.assertRaises(ValueError):
            self.at += timedelta(days=1)
            self.go(error=ValueError())
        self.at += timedelta(days=1)
        self.assertEqual(self.go(), "ran", "a new day has a new budget")

    def test_a_job_that_fails_all_night_still_runs_in_the_morning(self):
        # A Monday, then every hour for a week. Only from 7 to 10 o'clock it can work, as when a screen has to be on.
        start, ran, tries = utc(2026, 6, 15), dict(weekly=[], maintain=[], index=[]), dict(weekly=0, maintain=0, index=0)
        for hour in range(7 * 24):
            self.at = start + timedelta(hours=hour)
            for job in ran:
                def action():
                    tries[job] += 1
                    self.at += timedelta(seconds=20)
                    if not 7 <= self.at.hour < 10:
                        raise ValueError
                    return True, 1
                with contextlib.suppress(ValueError):
                    if jobs.attempt(job, action) == "ran":
                        ran[job].append(self.at.day)
        self.assertEqual(ran, dict(weekly=[15], maintain=list(range(15, 22)), index=list(range(15, 22))))
        self.assertEqual(tries["weekly"], 8, "a notice is tried on every call")
        self.assertLess(tries["maintain"], 7 * 8, "the limit still saves most of the tries")

    def test_a_run_across_midnight_leaves_the_new_day_to_do(self):
        self.at = utc(2026, 6, 17, 23, 55)

        def slow():
            self.at += timedelta(minutes=10)
            return True, 1
        self.assertEqual(jobs.attempt("maintain", slow), "ran")
        self.assertEqual(self.row()["done"], "maintain@2026-06-17")
        self.assertEqual(self.go(), "ran")

    def test_a_run_that_the_user_stops_gives_the_lease_back(self):
        for error in (KeyboardInterrupt(), SystemExit()):
            with self.assertRaises(type(error)):
                self.go(error=error)
            self.assertEqual((self.row()["lease"], self.row()["error"], self.row()["failed"]), (None, "stopped", 0))
        self.assertEqual(self.go(), "ran")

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

    def test_a_program_that_was_removed_leaves_no_file(self):
        path, state = jobs.state_path(), jobs.read()
        # Removed after the path was read, which is the check of store.repository().
        with patch.object(maintenance.profiles, "removed", return_value=True):
            maintenance.save(path, state)
        self.assertEqual([p.name for p in path.parent.iterdir() if p.is_file()], [])
        maintenance.save(path, state)
        self.assertTrue(path.exists())

    def test_status_names_the_limit_only_where_there_is_one(self):
        for job in ("weekly", "maintain"):
            for _ in range(4):
                with contextlib.suppress(ValueError):
                    jobs.attempt(job, Mock(side_effect=ValueError))
        out = self.main("--status")[1]
        self.assertRegex(out, r"weekly: due.* failed 4, last problem: failed\n")
        self.assertRegex(out, r"maintain: waiting.* failed 3 of 3, last problem: failed\n")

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

    def test_offline_asks_github_only_once(self):
        with patch.object(store, "load", side_effect=store.Offline("GitHub was not reached.")) as load:
            self.assertEqual(self.main("--weekly", "--maintain", "--index")[0], 0)
        self.assertEqual(load.call_count, 1)

    def test_a_broken_state_file_does_not_hold_back_a_reminder(self):
        brain.remember("pay", when=brain.today())
        with patch.object(store, "locked", side_effect=PermissionError(13, "Permission denied", "state")):
            code, _, err = self.main("--maintain")
        self.assertEqual((code, "not found" in err or "Permission denied" in err), (1, True), err)
        self.shown.assert_called_once()
        self.assertIsNone(maintenance.summary(), "without the lease nothing else runs")

    def test_without_a_repository_status_says_so(self):
        for flag in ("--status", "--dry-run"):
            with patch.dict(os.environ, BRAIN_REPO=""):
                code, out, err = self.main(flag)
            self.assertEqual((code, out, "BRAIN_REPO" in err), (1, "", True))

    def test_a_week_that_was_announced_is_done_also_without_the_state_file(self):
        with patch.object(reminders, "announced", return_value=True):
            self.main("--weekly")
        self.assertNotEqual(jobs.read()["jobs"]["weekly"]["done"], "")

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
        for name in ("load", "fetch_blobs"):
            with patch.object(store, name, side_effect=store.Offline("GitHub was not reached.")), self.assertRaises(store.Offline):
                maintenance.check_index()
            self.assertEqual(json.loads(path.read_text()), cached, "nothing leaves the copy before GitHub has answered")
        self.assertEqual(maintenance.check_index(), 1)
        self.assertEqual(store.load().entries[key]["text"], "Garden plan")


if __name__ == "__main__":
    unittest.main()
