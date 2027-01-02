import contextlib
import io
import os
import plistlib
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

import brain
import reminders
import store
from tests.test_brain import RepositoryTest

HOSTILE = '-x "quoted" $(id) `id` <b>&\\" & do shell script "id"'


def day(offset):
    return (date(2026, 6, 15) + timedelta(days=offset)).isoformat()


class ReminderTest(RepositoryTest):
    def setUp(self):
        super().setUp()
        # No test may show a real notification.
        for item in (patch.object(reminders.subprocess, "run"), patch.object(reminders.sys, "platform", "darwin"),
                     patch.object(brain, "today", return_value=day(0))):
            mock = item.start()
            self.addCleanup(item.stop)
            if item.attribute == "run":
                self.run_mock = mock

    def bodies(self):
        return [call.args[0][-2] for call in self.run_mock.call_args_list]

    def state(self):
        return store.cache_path("user/notes").with_suffix(".reminded")

    def test_count_only_and_once(self):
        for text, offset in ((HOSTILE, -1), ("today", 0), ("tomorrow", 1)):
            brain.remember(text, when=day(offset))
        done = brain.remember("finished", when=day(-1), task=True)["id"]
        brain.resolve(done, "done")
        self.assertEqual(reminders.remind(), 2)
        self.assertEqual(reminders.remind(), 0)
        self.assertEqual(self.bodies(), ["2 notes are due or overdue."])
        self.assertNotIn("quoted", repr(self.run_mock.call_args) + self.state().read_text())

    def test_a_weekly_event_is_announced_each_week(self):
        key = brain.remember("choir", when=day(0), when_kind="event", task=True)["id"]
        brain.tasks.set_repeat(key, "weekly", "UTC")
        said = []
        for on in (0, 1, 7, 8, 14):
            brain.today.return_value = day(on)
            said.append(reminders.remind())
        self.assertEqual(said, [1, 0, 1, 0, 1])

    def test_an_event_is_announced_on_its_day_and_never_late(self):
        brain.remember("concert", when=day(0), when_kind="event")
        brain.remember("dentist", when=day(-1), when_kind="event")
        self.assertEqual((reminders.remind(), self.bodies()), (1, ["1 event is today."]))
        brain.remember("pay", when=day(0))
        reminders.remind()
        self.assertEqual(self.bodies()[1:], ["1 note is due or overdue. 1 event is today."])
        brain.today.return_value = day(1)
        self.assertEqual((reminders.remind(), len(self.bodies())), (0, 2))

    def test_a_task_with_a_time_reminds_on_its_day_and_once_more_at_its_time(self):
        clock = patch.object(brain.tasks, "now")
        clock.start()
        self.addCleanup(clock.stop)
        zone = patch.dict(os.environ, TZ="UTC")
        self.addCleanup(time.tzset)
        zone.start()
        self.addCleanup(zone.stop)
        time.tzset()
        key = brain.remember("call", when="2026-06-15T14:00 UTC")["id"]
        brain.remember("concert", when="2026-06-15T14:00 UTC", when_kind="event")
        said = []
        for hour in (8, 9, 13, 14, 15):
            brain.tasks.now.return_value = datetime(2026, 6, 15, hour, 17, tzinfo=ZoneInfo("UTC"))
            said.append(reminders.remind())
        self.assertEqual(said, [2, 0, 0, 2, 0])
        brain.update(key, when="2026-06-15T18:00")
        self.assertEqual((reminders.remind(), reminders.remind()), (2, 0))
        brain.resolve(key, "clear_date")
        self.assertEqual(reminders.remind(), 0)

    def test_one_date_per_run(self):
        brain.remember("pay", when=day(0))
        reminders.remind()
        brain.today.side_effect = [day(0), day(1)]
        self.assertEqual(reminders.remind(), 0)

    def test_earlier_time_zone_does_not_repeat(self):
        brain.remember("pay", when=day(0))
        self.assertEqual(reminders.remind(), 1)
        brain.today.return_value = day(-1)
        self.assertEqual(reminders.remind(), 0)
        brain.today.return_value = day(0)
        self.assertEqual(reminders.remind(), 0)

    def test_one_reminder_a_day_when_the_clocks_change(self):
        zone = ZoneInfo("America/New_York")
        for first, count in (("2026-03-07", 71), ("2026-10-31", 73)):
            with self.subTest(first):
                self.run_mock.reset_mock()
                start = datetime.fromisoformat(first).replace(tzinfo=zone).timestamp()
                days = [datetime.fromtimestamp(start + 3600 * n, zone).date().isoformat() for n in range(count)]
                self.assertEqual(len(set(days)), 3)
                keys = [brain.remember(f"note {d}", when=d)["id"] for d in sorted(set(days))]
                for on in days:
                    brain.today.return_value = on
                    reminders.remind()
                self.assertEqual(self.run_mock.call_count, 3)
                for key in keys:
                    brain.forget(key)

    def test_missed_runs_and_edits_bring_one_reminder(self):
        keys = [brain.remember(f"note {n}", when=day(n))["id"] for n in range(4)]
        brain.today.return_value = day(9)
        self.assertEqual((reminders.remind(), reminders.remind()), (4, 0))
        # A new revision with the same due date is not a new reminder.
        brain.append(keys[0], "more")
        brain.update(keys[1], when=day(1), tags=["t"])
        self.assertEqual(reminders.remind(), 0)
        # Moved away and back between two runs.
        brain.update(keys[2], when=day(30))
        brain.update(keys[2], when=day(2))
        self.assertEqual(reminders.remind(), 0)
        self.assertEqual(self.bodies(), ["4 notes are due or overdue."])

    def test_the_weekly_review_is_announced_once_a_week(self):
        # day(0) is a Monday.
        self.assertEqual(reminders.remind_weekly(), 0)
        brain.set_status(brain._save("secret summary", "a", source="digest:2026-06-01/2026-06-08:")["id"], "draft")
        self.run_mock.side_effect = subprocess.CalledProcessError(1, "osascript")
        with self.assertRaises(subprocess.CalledProcessError):
            reminders.remind_weekly()
        self.run_mock.side_effect = None
        self.run_mock.reset_mock()
        # The missed week is not made up for, a week in an earlier time zone is not announced again.
        for on, count in ((2, 1), (3, 0), (6, 0), (7, 1), (6, 0), (7, 0), (30, 1)):
            brain.today.return_value = day(on)
            self.assertEqual((on, reminders.remind_weekly()), (on, count))
        self.assertEqual(set(self.bodies()), {"Weekly review: 1 note waits for you in the dashboard."})
        self.assertEqual(reminders.main([]), 0)
        self.assertEqual(len(self.bodies()), 3)
        self.assertIn("--weekly", reminders.schedule(weekly=True))
        self.assertNotIn("--weekly", reminders.schedule())

    def test_the_weekly_review_counts_projects_that_need_a_digest(self):
        brain.today.return_value = date.today().isoformat()
        for n in range(5):
            brain.remember(f"note {n}", "secret project")
        self.assertEqual(reminders.remind_weekly(), 0, "a project without a digest is only on the page")
        brain._save("Summary", "secret project", source="digest:2026-06-01/2026-06-08:")
        for row in list(store.load().entries.values()):
            if not row.get("source"):
                brain.update_memory(row["id"], row["text"] + ", changed", row["project"], row["text"], row["project"])
        self.assertEqual(reminders.remind_weekly(), 1)
        self.assertEqual(self.bodies(), ["Weekly review: 1 project has enough changes for a new digest."])

    def test_nothing_due(self):
        brain.remember("later", when=day(3))
        self.assertEqual(reminders.remind(), 0)
        self.run_mock.assert_not_called()

    def test_new_due_date_and_finished_snooze_remind_again(self):
        key = brain.remember("pay", when=day(-1))["id"]
        other = brain.remember("call", when=day(1))["id"]
        self.assertEqual(reminders.remind(), 1)
        brain.today.return_value = day(1)
        self.assertEqual(reminders.remind(), 2)
        brain.resolve(key, "snooze", day(2))
        self.assertEqual(reminders.remind(), 0)
        brain.today.return_value = day(2)
        self.assertEqual(reminders.remind(), 2)
        brain.update(other, when=day(0))
        self.assertEqual(reminders.remind(), 2)
        self.assertEqual(len(self.bodies()), 4)

    def test_snooze_without_a_run_in_between(self):
        key = brain.remember("pay", when=day(0))["id"]
        reminders.remind()
        brain.resolve(key, "snooze", day(1))
        brain.today.return_value = day(1)
        self.assertEqual(reminders.remind(), 1)

    def test_failed_notification_is_retried(self):
        brain.remember("pay", when=day(0))
        self.run_mock.side_effect = subprocess.CalledProcessError(1, "osascript secret-body")
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            self.assertEqual(reminders.main(["--show-text"]), 1)
        self.assertNotIn("secret-body", errors.getvalue())
        self.assertFalse(self.state().exists())
        self.assertEqual(list(self.state().parent.glob("tmp*")), [])
        self.run_mock.side_effect = None
        self.assertEqual(reminders.remind(), 1)

    def test_text_is_passed_as_one_argument(self):
        brain.remember(HOSTILE + "\nsecond line", when=day(0))
        reminders.remind(show_text=True)
        command = self.run_mock.call_args.args[0]
        self.assertEqual(command[-3:], ["--", "1 note is due or overdue.\n" + HOSTILE[:60], "Second brain"])
        self.assertNotIn("shell", self.run_mock.call_args.kwargs)
        self.assertNotIn(HOSTILE[:10], " ".join(command[:-3]))

    def test_other_systems(self):
        brain.remember(HOSTILE, when=day(0))
        with patch.object(reminders.sys, "platform", "linux"):
            reminders.notify(HOSTILE)
        self.assertEqual(self.run_mock.call_args.args[0][:3], ["notify-send", "--", "Second brain"])
        self.assertIn("&lt;b&gt;&amp;", self.run_mock.call_args.args[0][3])
        with patch.object(reminders.sys, "platform", "win32"), patch.object(reminders.store, "program", str):
            reminders.notify(HOSTILE)
        self.assertEqual(self.run_mock.call_args.args[0][-1], reminders.POWERSHELL)
        self.assertEqual(self.run_mock.call_args.kwargs["env"]["REMINDER_BODY"], HOSTILE)

    def test_linux_escapes_cannot_become_markup(self):
        with patch.object(reminders.sys, "platform", "linux"):
            reminders.notify(r"\074a href=\042x\042\076 <b>")
        self.assertEqual(self.run_mock.call_args.args[0][3], r"\\074a href=\\042x\\042\\076 &lt;b&gt;")

    def test_windows_setup_refuses_cmd_operators(self):
        with patch.object(reminders.sys, "platform", "win32"):
            for value in ("C:\\a&calc", "C:\\%TEMP%", "x|y"):
                with patch.dict(os.environ, BRAIN_CACHE_DIR=value), self.assertRaisesRegex(ValueError, "safe command"):
                    reminders.schedule()
            with patch.object(reminders.sys, "executable", "C:\\R&D\\python.exe"), self.assertRaises(ValueError):
                reminders.schedule()

    def test_setup_explains_sign_in_without_printing_tokens(self):
        with patch.dict(os.environ, GH_TOKEN="synthetic-value", GH_CONFIG_DIR="/cfg"):
            os.environ.pop("BRAIN_GH_USER", None)
            text = reminders.schedule()
        self.assertIn("BRAIN_GH_USER", text)
        self.assertIn("/cfg", text)
        self.assertNotIn("synthetic-value", text)

    def test_damaged_state_file_is_ignored(self):
        brain.remember("pay", when=day(0))
        self.state().parent.mkdir(parents=True, exist_ok=True)
        for content in ('["x"]', '"abc"', '{"a": 1}', "[1]", "5"):
            self.state().write_text(content)
            self.assertEqual(reminders.remind(), 1, content)

    def test_setup_refuses_line_breaks(self):
        for system in ("darwin", "linux", "win32"):
            with patch.object(reminders.sys, "platform", system), \
                    patch.dict(os.environ, BRAIN_CACHE_DIR="/a\n* * * * * id"), self.assertRaises(ValueError):
                reminders.schedule()

    def test_setup_makes_folders_absolute(self):
        for name in ("GH_CONFIG_DIR", "BRAIN_CACHE_DIR"):
            with patch.dict(os.environ, {name: "relative-dir"}):
                self.assertIn(os.path.abspath("relative-dir"), reminders.schedule())

    def test_a_windows_task_of_a_profile_names_its_cache_folder(self):
        # The folder of this clone may be long.
        with patch.object(reminders.sys, "platform", "win32"), patch.dict(os.environ, BRAIN_PROFILE="work"), \
                patch.object(reminders, "TASK_LENGTH", 9999):
            with patch.dict(os.environ, BRAIN_CACHE_DIR="/my notes/profiles/work"):
                text = reminders.schedule()
                self.assertIn(f'--profile work --cache \\"{os.path.abspath("/my notes/profiles/work")}\\"', text)
                self.assertNotIn("setx BRAIN_CACHE_DIR", text)
            for folder in ("/a&calc", "/50%", '/my "notes"'):
                with self.subTest(folder), patch.dict(os.environ, BRAIN_CACHE_DIR=f"{folder}/profiles/work"), \
                        self.assertRaisesRegex(ValueError, "safe command"):
                    reminders.schedule()
            usual = Path.home() / ".cache" / "second-brain-github" / "profiles" / "work"
            with patch.dict(os.environ, BRAIN_CACHE_DIR=str(usual)):
                # Another schedule can change BRAIN_CACHE_DIR for every task, so the usual folder is named too.
                self.assertIn(f"--profile work --cache {usual}", reminders.schedule())

    def test_a_windows_task_that_is_too_long_is_refused(self):
        script = str(Path("/app/reminders.py").resolve())
        with patch.object(reminders.sys, "platform", "win32"), patch.object(reminders.sys, "executable", "C:/python.exe"), \
                patch.object(reminders, "__file__", script):
            self.assertIn(f"C:/python.exe {script}", reminders.schedule())
            for length, fits in ((261, True), (262, False)):
                folder = "C:/" + "a" * (length - len(f"C:/python.exe {script} --profile work --cache C:/"))
                with self.subTest(length), patch.dict(os.environ, BRAIN_PROFILE="work", BRAIN_CACHE_DIR=folder), \
                        patch.object(reminders.os.path, "abspath", lambda path: path):
                    if fits:
                        self.assertIn(folder, reminders.schedule())
                    else:
                        self.assertRaisesRegex(ValueError, "262 characters", reminders.schedule)

    def test_a_long_windows_task_leaves_out_only_the_usual_cache_folder(self):
        home = "/Users/firstname.lastname"
        runtime = f"{home}/.second-brain-github/versions/0.1.0"
        usual = f"{home}/.cache/second-brain-github/profiles/work"
        every = dict(show_text=True, weekly=True, maintain=True, index=True)
        with patch.object(reminders.sys, "platform", "win32"), patch.object(reminders, "__file__", f"{runtime}/reminders.py"), \
                patch.object(reminders.sys, "executable", f"{runtime}/.venv/Scripts/pythonw.exe"), \
                patch.dict(os.environ, HOME=home, BRAIN_PROFILE="work", BRAIN_CACHE_DIR=usual):
            self.assertIn(f"--profile work --cache {usual}", reminders.schedule())
            text = reminders.schedule(**every)
            self.assertIn("--index --profile work", text)
            self.assertNotIn("--cache", text)
            self.assertIn("leaves out the cache folder", text)
            self.assertNotIn("leaves out the cache folder", reminders.schedule())
            own = f"/Volumes/{'a' * 60}/profiles/work"
            with patch.dict(os.environ, BRAIN_CACHE_DIR=own), \
                    self.assertRaisesRegex(ValueError, rf"The cache folder takes {len(own)}\. .*fewer options or a shorter BRAIN_CACHE_DIR"):
                reminders.schedule(**every)
            with patch.object(reminders, "TASK_LENGTH", 200), self.assertRaisesRegex(ValueError, "Python and the script take .*Choose fewer options\\.$"):
                reminders.schedule(**every)

    def test_a_task_uses_the_cache_folder_that_it_names(self):
        with tempfile.TemporaryDirectory() as home:
            folder = Path(home, ".second-brain-github", "profiles", "work")
            folder.mkdir(parents=True)
            (folder / "profile.json").write_text('{"repo": "user/notes", "account": "user"}', "utf-8")
            cache = str(Path(home, "my notes", "profiles", "work"))
            code = ("import os, runpy, sys\nsys.argv = sys.argv[1:]\nsys.path.insert(0, os.path.dirname(sys.argv[0]))\n"
                    "try:\n    runpy.run_path(sys.argv[0], run_name='__main__')\nfinally:\n    print(os.environ['BRAIN_CACHE_DIR'])")
            env = dict(os.environ, HOME=home, USERPROFILE=home, BRAIN_CACHE_DIR=str(Path(home, "other")))
            # setUp replaces subprocess.run.
            with subprocess.Popen([sys.executable, "-c", code, reminders.__file__, "--status", "--profile", "work", "--cache", cache],
                                  env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
                out, problem = child.communicate(timeout=50)
            self.assertEqual((child.returncode, out.splitlines()[-1]), (0, cache), problem)

    def test_two_profiles_have_two_schedules(self):
        for system in ("darwin", "linux", "win32"):
            texts = []
            for name in ("", "work", "home"):
                with patch.object(reminders.sys, "platform", system), patch.dict(os.environ, BRAIN_PROFILE=name), \
                        patch.object(reminders, "TASK_LENGTH", 9999):
                    texts.append(reminders.schedule())
            with self.subTest(system):
                if system == "darwin":
                    found = [plistlib.loads(t[t.index("<?xml"):t.index("</plist>") + 8].encode()) for t in texts]
                    self.assertEqual([f["Label"].rpartition(".")[2] for f in found], ["reminders", "reminders-work", "reminders-home"])
                    self.assertEqual([f["EnvironmentVariables"].get("BRAIN_PROFILE") for f in found], [None, "work", "home"])
                    self.assertIn("LaunchAgents/local.second-brain.reminders-work.plist", texts[1])
                elif system == "linux":
                    self.assertIn("BRAIN_PROFILE=work ", texts[1])
                else:
                    self.assertIn("/TN SecondBrainReminders-work", texts[1])
                    self.assertIn("--profile work", texts[1])
                    # Windows variables count for every task, so one profile must not set the repository of all.
                    self.assertNotIn("BRAIN_REPO", texts[1])
                    self.assertIn("/TN SecondBrainReminders ", texts[0])
        with contextlib.redirect_stderr(io.StringIO()) as problem:
            self.assertEqual(reminders.main(["--profile=work"]), 1)
        self.assertIn("--profile NAME", problem.getvalue())

    def test_setup_only_prints(self):
        with patch.dict(os.environ, BRAIN_CACHE_DIR="/a b/100%"):
            text = reminders.schedule()
            plist = plistlib.loads(text[text.index("<?xml"):text.index("</plist>") + 8].encode())
            self.assertEqual(plist["EnvironmentVariables"]["BRAIN_CACHE_DIR"], "/a b/100%")
            self.assertNotIn("--show-text", plist["ProgramArguments"])
            with patch.object(reminders.sys, "platform", "linux"):
                line = reminders.schedule(True).splitlines()[-1]
                self.assertIn("BRAIN_CACHE_DIR='/a b/100\\%'", line)
                self.assertEqual(shlex.split(line)[-1], "--show-text")
        with patch.object(reminders.sys, "platform", "win32"):
            self.assertIn("schtasks /Create /SC HOURLY", reminders.schedule())
        self.run_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
