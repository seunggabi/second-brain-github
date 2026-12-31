import contextlib
import io
import subprocess
import unittest
from datetime import date, timedelta
from unittest.mock import patch

import brain
import maintenance
import reminders
import store
import weekly
from test_brain import RepositoryTest


class MaintenanceTest(RepositoryTest):
    def later(self, days):
        return patch.object(brain, "today", return_value=(date.today() + timedelta(days=days)).isoformat())

    def test_it_changes_no_note_and_a_second_run_changes_nothing(self):
        for word in ("paint", "gate", "wood"):
            brain.remember(f"secret fence {word}", "hidden project")
        before, commits = store.load().entries, self.github.commits
        first = maintenance.run()
        kept = maintenance.state_path().read_bytes()
        self.assertEqual(first["waiting"]["patterns"], 1)
        # Everything was already there when the first run looked, so nothing is new.
        self.assertEqual(set(first["new"].values()), {0})
        self.assertEqual(maintenance.run(), first)
        self.assertEqual(maintenance.state_path().read_bytes(), kept)
        self.assertEqual((store.load().entries, self.github.commits), (before, commits))
        for text in (b"fence", b"hidden", *(k.encode() for k in before)):
            self.assertNotIn(text, kept)
        self.assertEqual(list(maintenance.state_path().parent.glob("tmp*")), [])

    def test_what_is_new_stays_new_for_the_day_and_not_longer(self):
        maintenance.run()
        with self.later(1):
            brain.remember(f"Renew the passport by {date.today() + timedelta(days=60)}", "a")
            for _ in range(2):
                self.assertEqual(maintenance.run()["new"]["dates"], 1)
            self.assertEqual(weekly.week(store.load(), "a")["night"], maintenance.summary())
        with self.later(2):
            found = maintenance.run()
            self.assertEqual((found["waiting"]["dates"], found["new"]["dates"]), (1, 0))

    def test_the_scheduler_starts_it_once_a_day_and_after_a_failure_again(self):
        with patch.object(reminders.subprocess, "run"), patch.object(maintenance, "run", wraps=maintenance.run) as run:
            self.assertEqual(reminders.main([]), 0)
            run.assert_not_called()
            with patch.object(store, "load", side_effect=RuntimeError("offline")), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(reminders.main(["--maintain"]), 1)
            for days, runs in ((0, 2), (0, 2), (1, 3), (0, 3), (5, 4)):
                with self.later(days):
                    self.assertEqual((reminders.main(["--maintain"]), run.call_count), (0, runs))
        self.assertIn("--maintain", reminders.schedule(maintain=True))
        self.assertNotIn("--maintain", reminders.schedule())

    def test_a_notification_that_fails_does_not_stop_it(self):
        brain.remember("pay", when=brain.today())
        failed = subprocess.CalledProcessError(1, "osascript")
        with patch.object(reminders.subprocess, "run", side_effect=failed), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(reminders.main(["--maintain"]), 1)
        self.assertIsNotNone(maintenance.summary())

    def test_a_failure_in_it_does_not_hold_back_a_reminder(self):
        brain.remember("pay", when=brain.today())
        with patch.object(reminders.subprocess, "run") as shown, contextlib.redirect_stderr(io.StringIO()), \
                patch.object(maintenance, "proposals", side_effect=ValueError("broken")):
            self.assertEqual(reminders.main(["--maintain"]), 1)
        shown.assert_called_once()

    def test_a_damaged_file_counts_as_none_and_a_removed_program_writes_none(self):
        self.assertIsNone(maintenance.summary())
        maintenance.state_path().parent.mkdir(parents=True, exist_ok=True)
        for content in ("", "[]", '{"day": "2026-01-01", "seen": {}}', '{"day": 5, "seen": {"links": {}}}'):
            maintenance.state_path().write_text(content)
            self.assertIsNone(weekly.week(store.load(), "")["night"], content)
        self.assertEqual(maintenance.run()["day"], brain.today())
        maintenance.state_path().unlink()
        with patch.object(maintenance.profiles, "removed", return_value=True), contextlib.suppress(ValueError):
            maintenance.run()
        self.assertFalse(maintenance.state_path().exists())


if __name__ == "__main__":
    unittest.main()
