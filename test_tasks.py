import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import brain
import portability
import store
import tasks
from test_organize import BulkCase


class TaskCase(BulkCase):
    def task(self, text="water the plants", due="2026-01-31", project="p"):
        return brain.remember(text, project=project, when=due, task=True)["id"]

    def at(self, moment):
        clock = patch.object(tasks, "now", return_value=datetime.fromisoformat(moment))
        clock.start()
        self.addCleanup(clock.stop)

    def row(self, key):
        return store.load().entries[key]


class RepeatTest(TaskCase):
    def finish(self, key, action="done", **more):
        return tasks.finish_occurrence(key, self.row(key)["repeat"]["occurrence"], action, **more)

    def test_month_end_and_leap_day(self):
        self.at("2024-01-01T00:00:00+00:00")
        for due, expected in (("2024-01-31", ["2024-02-29", "2024-03-31", "2024-04-30"]),
                              ("2027-01-29", ["2027-02-28", "2027-03-29"]), ("2024-02-29", ["2024-03-29"]),
                              ("2024-12-15", ["2025-01-15"])):
            key = self.task(due, due)
            tasks.set_repeat(key, "monthly", "Asia/Seoul")
            self.assertEqual([self.finish(key)["due"] for _ in expected], expected)
        key = self.task("w", "2024-02-26")
        tasks.set_repeat(key, "weekly", "UTC")
        self.assertEqual(self.finish(key)["due"], "2024-03-04")

    def test_the_time_zone_decides_what_is_past(self):
        # Clocks in New York go forward on 2026-03-08 and back on 2026-11-01.
        for moment, zone, expected in (("2026-03-09T03:30:00+00:00", "America/New_York", "2026-03-08"),
                                       ("2026-03-09T04:30:00+00:00", "America/New_York", "2026-03-09"),
                                       ("2026-11-02T04:30:00+00:00", "America/New_York", "2026-11-01"),
                                       ("2026-11-02T05:30:00+00:00", "America/New_York", "2026-11-02"),
                                       ("2026-03-08T16:00:00+00:00", "Asia/Seoul", "2026-03-09")):
            with self.subTest(moment, zone=zone):
                self.at(moment)
                key = self.task(moment + zone, "2026-02-20")
                tasks.set_repeat(key, "daily", zone)
                self.assertEqual(self.finish(key)["due"], expected)
        self.at("2026-03-10T12:00:00+00:00")
        key = self.task("late", "2026-02-20")
        tasks.set_repeat(key, "weekly", "UTC")
        self.assertEqual(self.finish(key)["due"], "2026-03-13")

    def test_a_repeated_delivery_changes_nothing(self):
        self.at("2026-01-31T00:00:00+00:00")
        key = self.task()
        tasks.set_repeat(key, "daily", "UTC")
        self.assertEqual(tasks.finish_occurrence(key, "2026-01-31", "done")["changed"], True)
        commits, row = self.github.commits, self.row(key)
        for action in ("done", "skip"):
            again = tasks.finish_occurrence(key, "2026-01-31", action)
            self.assertEqual((again["changed"], again["completed"], again["due"]), (False, True, "2026-02-01"))
        self.assertEqual((self.github.commits, self.row(key)), (commits, row))
        with self.assertRaisesRegex(ValueError, "current occurrence"):
            tasks.finish_occurrence(key, "2026-02-02", "done")

    def test_two_deliveries_at_once_complete_one(self):
        self.at("2026-01-31T00:00:00+00:00")
        key = self.task()
        tasks.set_repeat(key, "daily", "UTC")
        self.github.before_commit = lambda: tasks.finish_occurrence(key, "2026-01-31", "done")
        self.assertEqual(tasks.finish_occurrence(key, "2026-01-31", "done")["changed"], False)
        self.assertEqual(self.row(key)["repeat"]["done"], {"2026-01": [31]})

    def test_skip_edit_and_history(self):
        self.at("2026-01-01T00:00:00+00:00")
        key = self.task()
        tasks.set_repeat(key, "monthly", "UTC")
        edited = self.finish(key, "edit", when="2026-02-03", note="bring the ladder")
        self.assertEqual((edited["due"], edited["repeat"]["note"]), ("2026-02-03", "bring the ladder"))
        row = self.finish(key)
        self.assertEqual((row["due"], row["repeat"]), ("2026-02-28", dict(
            every="monthly", timezone="UTC", occurrence="2026-02-28", day=31, done={"2026-01": [31]})))
        self.assertEqual(self.finish(key, "skip")["due"], "2026-03-31")
        self.assertEqual(self.row(key)["repeat"]["done"], {"2026-01": [31]})
        brain.undo(key)
        brain.undo(key, to_revision=3)
        self.assertEqual((self.row(key)["due"], self.row(key)["repeat"]["done"]), ("2026-02-03", {}))
        self.finish(key)
        tasks.set_repeat(key, "never")
        self.assertEqual(brain.resolve(key, "done")["repeat"]["done"], {"2026-01": [31]})
        brain.resolve(key, "reopen")
        self.assertEqual(tasks.set_repeat(key, "daily", "UTC")["repeat"]["done"], {"2026-01": [31]})

    def test_wrong_use_is_refused(self):
        key, plain = self.task(), brain.remember("plain", project="p")["id"]
        for call in (lambda: tasks.set_repeat(key, "daily"), lambda: tasks.set_repeat(key, "daily", "Mars/Base"),
                     lambda: tasks.set_repeat(key, "daily", "America"), lambda: tasks.set_repeat(key, "daily", "../UTC"),
                     lambda: tasks.set_repeat(plain, "daily", "UTC"), lambda: tasks.set_repeat(key, "never"),
                     lambda: tasks.finish_occurrence(key, "2026-01-31", "done")):
            with self.assertRaises(ValueError):
                call()
        tasks.set_repeat(key, "daily", "UTC")
        for call in (lambda: brain.resolve(key, "done"), lambda: brain.move_task(key, "done"),
                     lambda: self.finish(key, "edit"), lambda: self.finish(key, "done", note="x")):
            with self.assertRaises(ValueError):
                call()
        self.assertEqual(brain.move_task(key, "in_progress")["task"], "in_progress")

    def test_years_of_completions_and_other_versions(self):
        key = self.task(due="2026-01-01")
        tasks.set_repeat(key, "daily", "Asia/Seoul")
        row = self.row(key)
        row["repeat"]["done"] = {f"{y}-{m:02}": list(range(1, 29)) for y in range(2016, 2026) for m in range(1, 13)}
        self.github.files[store.entry_path(key)] = store.dump(row)
        self.github.commits += 1
        self.at("2026-01-01T00:00:00+00:00")
        self.finish(key)
        self.assertLess(len(self.github.files[store.entry_path(key)]), 150_000)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "notes.json")
            self.assertEqual(portability.export_notes(path)["refused"], [])
        # A rule from a later version is kept and simply not used.
        row = dict(self.row(key), repeat=dict(every="yearly", more=1))
        self.github.files[store.entry_path(key)] = store.dump(row)
        self.github.commits += 1
        brain.append(key, "more")
        self.assertEqual(self.row(key)["repeat"], dict(every="yearly", more=1))
        self.assertEqual(portability.note_problem(self.row(key), {key}), "missing or invalid repeat")


if __name__ == "__main__":
    unittest.main()
