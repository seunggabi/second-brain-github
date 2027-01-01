import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

import brain
import dashboard
import excluded
import hook
import jobs
import obsidian
import portability
import reminders
import store
import tasks
import vault
from tests.test_organize import BulkCase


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
    def test_a_repeating_event_that_passed_is_shown_on_its_next_date(self):
        self.at("2026-01-12T09:00+00:00")
        key = brain.remember("choir", project="p", when="2026-01-05", when_kind="event", task=True)["id"]
        waiting = self.task("print the notes", "2026-03-01")
        brain.link(waiting, key, "depends_on")
        tasks.set_repeat(key, "weekly", "UTC")
        stored = self.row(key)

        def upcoming(on):
            with patch.object(brain, "today", return_value=on):
                found = brain.brief()
                self.assertEqual(found["overdue"], [])
                held = [r["waiting_for"][0]["id"] for r in tasks.blocked_tasks()]
                return [(r["due"], r["repeat"]["occurrence"]) for r in found["upcoming"] if r["id"] == key], held
        self.assertEqual(upcoming("2026-01-05"), ([("2026-01-05",) * 2], [key]))
        self.assertEqual(upcoming("2026-01-06"), ([("2026-01-12",) * 2], []))
        self.assertEqual(upcoming("2026-01-12"), ([("2026-01-12",) * 2], [key]))
        self.assertEqual(self.row(key), stored, "reading wrote something")
        # Both the date that brief shows and the stored one can be finished.
        with patch.object(brain, "today", return_value="2026-01-12"):
            edited = tasks.finish_occurrence(key, "2026-01-12", "edit", note="bring water")
            self.assertEqual((edited["due"], edited["repeat"]["occurrence"]), ("2026-01-12",) * 2)
            brain.undo(key)
            self.assertEqual(tasks.finish_occurrence(key, "2026-01-05", "done")["due"], "2026-01-12")
            brain.undo(key)
            done = tasks.finish_occurrence(key, "2026-01-12", "done")
        self.assertEqual((done["due"], done["repeat"]["done"]), ("2026-01-19", {"2026-01": [12]}))
        # A task that is not an event stays late until it is done.
        late = self.task("water", "2026-01-05")
        tasks.set_repeat(late, "weekly", "UTC")
        with patch.object(brain, "today", return_value="2026-01-12"):
            self.assertEqual([(r["id"], r["due"]) for r in brain.brief()["overdue"]], [(late, "2026-01-05")])

    def test_a_date_shown_on_an_earlier_day_moves_nothing(self):
        day = ["2026-01-12"]
        self.enterContext(patch.object(brain, "today", lambda: day[0]))
        key = brain.remember("choir", project="p", when="2026-01-05", when_kind="event", task=True)["id"]
        tasks.set_repeat(key, "weekly", "UTC")
        shown = brain.append(key, "bring notes")["due"]
        self.assertEqual((shown, brain.set_status(key, "canonical")["due"], self.row(key)["due"]), ("2026-01-12", "2026-01-12", "2026-01-05"))
        day[0] = "2026-01-13"
        self.assertEqual(brain.append(key, "and water", when=shown)["due"], "2026-01-19")
        brain.update(key, content="choir practice", when=shown)
        self.assertEqual((self.row(key)["due"], self.row(key)["repeat"]["occurrence"]), ("2026-01-05", "2026-01-05"))
        # An older version can have removed only the date.
        self.assertEqual(tasks.unmoved({k: v for k, v in self.row(key).items() if k != "due"}, "2026-01-19", {}), "2026-01-19")
        # A day on which it never was is a new date.
        brain.update(key, when="2026-01-13")
        self.assertEqual(self.row(key)["due"], "2026-01-13")

    def test_the_next_date_is_shown_everywhere_and_is_not_stored_by_reading_it(self):
        clock = patch.object(brain, "today", return_value="2026-01-20")
        clock.start()
        self.addCleanup(clock.stop)
        key = brain.remember("choir", project="p", when="2026-01-05", when_kind="event", task=True)["id"]
        tasks.set_repeat(key, "weekly", "UTC")
        found = dashboard.load(dict(query="", mode="keyword", project="", tag=""))
        for row in (brain.get(key), brain.list_recent()[0], brain.search_memories("choir")[0],
                    brain.recall("choir")["results"][0], found["rows"][0], found["tasks"][0], dashboard.detail(key)["note"]):
            self.assertEqual((row["due"], row["repeat"]["occurrence"]), ("2026-01-26",) * 2)
        # What was shown comes back with an edit. It does not move the stored date.
        brain.update(key, content="choir practice", when="2026-01-26", when_kind="event")
        brain.append(key, "bring water", when="2026-01-26")
        row = self.row(key)
        self.assertEqual(brain.update(key, when="2026-01-26")["revision"], row["revision"])
        dashboard.edit(dict(id=key, text="choir", project="p", tags=row["tags"], due="2026-01-26", status=row["status"],
                            task="todo", expected=dict(revision=row["revision"], text=row["text"], project="p")))
        self.assertEqual((self.row(key)["text"], self.row(key)["due"], self.row(key)["repeat"]["occurrence"]),
                         ("choir", "2026-01-05", "2026-01-05"))

    def test_a_shown_date_is_stored_when_the_note_stops_being_a_repeating_event(self):
        clock = patch.object(brain, "today", return_value="2026-01-20")
        clock.start()
        self.addCleanup(clock.stop)
        key = brain.remember("choir", project="p", when="2026-01-05", when_kind="event", task=True)["id"]
        tasks.set_repeat(key, "weekly", "UTC")

        def edit(**change):
            row = self.row(key)
            dashboard.edit(dict(dict(id=key, text=row["text"], project="p", tags=row["tags"], due="2026-01-26",
                                     status=row["status"], task="todo",
                                     expected=dict(revision=row["revision"], text=row["text"], project="p")), **change))
        for name, change in (("update", lambda: brain.update(key, when="2026-01-26", when_kind="due")),
                             ("append", lambda: brain.append(key, "x", when="2026-01-26", when_kind="due")),
                             ("decision", lambda: brain.update(key, when="2026-01-26", tags=["decision"])),
                             ("page without the event tag", lambda: edit(tags=[])),
                             ("page not a task", lambda: edit(task=None))):
            with self.subTest(name):
                change()
                self.assertEqual(self.row(key)["due"], "2026-01-26")
                brain.undo(key)
                self.assertEqual(self.row(key)["due"], "2026-01-05")

    def test_every_occurrence_up_to_the_next_one_can_be_finished_on_the_day_of_this_computer(self):
        # Where the rule lives it is already the 13th, or still the 11th. This computer is on the 12th.
        for zone, moment in (("Pacific/Kiritimati", "2026-01-12T11:00+00:00"), ("Pacific/Honolulu", "2026-01-12T05:00+00:00")):
            with self.subTest(zone), patch.object(brain, "today", return_value="2026-01-12"), \
                    patch.object(tasks, "now", return_value=datetime.fromisoformat(moment)):
                key = brain.remember(f"walk {zone}", project="p", when="2026-01-09", when_kind="event", task=True)["id"]
                tasks.set_repeat(key, "daily", zone)
                for wrong in ("2026-01-13", ""):
                    with self.assertRaisesRegex(ValueError, "current occurrence is 2026-01-12"):
                        tasks.finish_occurrence(key, wrong, "done")
                # brief showed this date the day before.
                done = tasks.finish_occurrence(key, "2026-01-11", "done")
                self.assertEqual((done["due"], done["repeat"]["done"]), ("2026-01-12", {"2026-01": [11]}))
                self.assertFalse(tasks.finish_occurrence(key, "2026-01-11", "done")["changed"])
                self.assertEqual(tasks.finish_occurrence(key, "2026-01-12", "done")["due"], "2026-01-13")

    def test_a_damaged_repeat_rule_breaks_no_read(self):
        def note(text, due, **rule):
            key = brain.remember(text, project="p", when="2026-01-05", when_kind="event", task=True)["id"]
            rule = dict(dict(every="daily", timezone="UTC", occurrence=due, done={}), **rule)
            store.mutate(lambda s: (None, {key: store.revise(s.entries[key], "repeat", repeat=rule, due="2020-01-01")}))
            return key
        bad = [note("daily at the end", "9999-12-31"), note("weekly at the end", "9999-12-30", every="weekly"),
               note("monthly at the end", "9999-12-31", every="monthly", day=31), note("no date", "9999-99-99"),
               note("no list of days", "2026-01-05", done=[5]), note("no zone", "9999-12-31", timezone="Mars/Base")]
        good = brain.remember("good one", project="p", when=brain.today(), task=True)["id"]
        for key in bad:
            self.assertEqual((brain.get(key)["due"], tasks.current(self.row(key))["due"]), ("2020-01-01",) * 2)
        found = dashboard.load(dict(query="", mode="keyword", project="", tag=""))
        for rows in (found["rows"], found["tasks"], brain.list_recent(20), brain.search_memories("good"),
                     brain.recall("good one")["results"], brain.brief()["upcoming"], reminders.due_notes()):
            self.assertIn(good, [r["id"] for r in rows])
        self.assertEqual(dashboard.detail(bad[0])["note"]["due"], "2020-01-01")
        for key in bad[:3]:
            with self.assertRaisesRegex(ValueError, "no later date"):
                tasks.finish_occurrence(key, self.row(key)["repeat"]["occurrence"], "done")
        late = self.task("too late", "9999-12-31")
        with self.assertRaisesRegex(ValueError, "cannot repeat"):
            tasks.set_repeat(late, "daily", "UTC")
        # A rule that started very long ago is worked out at once, not date by date.
        old = note("very old", "0001-01-01")
        with patch.object(tasks, "following", wraps=tasks.following) as asked:
            tasks.finish_occurrence(old, brain.today(), "done")
        self.assertLess(asked.call_count, 6)

    def test_the_same_rule_again_keeps_the_day_the_weekday_and_the_note(self):
        self.at("2026-01-31T09:00+00:00")
        monthly, weekly = self.task(), self.task("take out the bins", "2026-02-06")
        tasks.set_repeat(monthly, "monthly", "Asia/Seoul")
        self.finish(monthly)
        self.assertEqual(self.row(monthly)["due"], "2026-02-28")
        before = self.row(monthly)
        tasks.set_repeat(monthly, "monthly", "Asia/Seoul")
        self.assertEqual(self.row(monthly), before)
        tasks.set_repeat(monthly, "monthly", "UTC")
        self.assertEqual(self.row(monthly)["repeat"], {**before["repeat"], "timezone": "UTC"})
        self.finish(monthly)
        self.assertEqual(self.row(monthly)["due"], "2026-03-31")

        tasks.set_repeat(weekly, "weekly", "UTC")
        self.finish(weekly, "edit", when="2026-02-09", note="late")
        before = self.row(weekly)
        tasks.set_repeat(weekly, "weekly", "UTC")
        self.assertEqual(self.row(weekly), before)
        self.finish(weekly)
        self.assertEqual(self.row(weekly)["due"], "2026-02-13")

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
        self.assertEqual(portability.note_problem(self.row(key)), "missing or invalid repeat")


def old_answers():
    """Return what the four tools of the original answer for notes without a time."""
    brain.remember("pay the rent", "p", when="2026-06-15", task=True)
    brain.remember("rent party", "p", when="2026-06-16", when_kind="event")
    key = brain.save_memory("rent is 100", "p")
    return json.dumps([key, brain.save_memory("rent is 100", "p"), brain.search_memories("rent"),
                       brain.update_memory(key["id"], "rent is 200", "p", "rent is 100", "p"), brain.search_memories("200", "p"),
                       brain.delete_memory(key["id"]), brain.delete_memory(key["id"]), brain.search_memories("rent", "p")])


OLD_ANSWERS = (
    '[{"id": "00000000000000000000000000000003", "created": true}, {"id": "00000000000000000000000000000003", "crea'
    'ted": false}, [{"id": "00000000000000000000000000000001", "revision": 1, "project": "p", "text": "pay the rent'
    '", "status": "active", "created_at": "2026-01-02T03:04:05+00:00", "due": "2026-06-15", "task": "todo"}, {"id":'
    ' "00000000000000000000000000000002", "revision": 1, "project": "p", "text": "rent party", "tags": ["when:event'
    '"], "status": "active", "created_at": "2026-01-02T03:04:05+00:00", "due": "2026-06-16"}, {"id": "0000000000000'
    '0000000000000000003", "revision": 1, "project": "p", "text": "rent is 100", "status": "active", "created_at": '
    '"2026-01-02T03:04:05+00:00"}], true, [{"id": "00000000000000000000000000000003", "revision": 2, "project": "p"'
    ', "text": "rent is 200", "status": "active", "created_at": "2026-01-02T03:04:05+00:00", "updated_at": "2026-01'
    '-02T03:04:05+00:00"}], true, false, [{"id": "00000000000000000000000000000001", "revision": 1, "project": "p",'
    ' "text": "pay the rent", "status": "active", "created_at": "2026-01-02T03:04:05+00:00", "due": "2026-06-15", "'
    'task": "todo"}, {"id": "00000000000000000000000000000002", "revision": 1, "project": "p", "text": "rent party"'
    ', "tags": ["when:event"], "status": "active", "created_at": "2026-01-02T03:04:05+00:00", "due": "2026-06-16"}]'
    ']')


class DueTimeTest(TaskCase):
    CLOCK = "14:00 Asia/Seoul"

    def timed(self, due="2026-01-31", clock=CLOCK, **more):
        """Write a note with a time as it is stored, without the tools that set one."""
        key = self.task(due=due)
        self.store(key, due_time=clock, **more)
        return key

    def store(self, key, **fields):
        row = {k: v for k, v in {**self.row(key), **fields}.items() if v is not None}
        self.github.files[store.entry_path(key)] = store.dump(row)
        self.github.commits += 1

    def test_only_a_time_with_a_known_zone_can_be_used(self):
        for clock, usable in ((self.CLOCK, True), ("00:00 UTC", True), ("24:00 UTC", False), ("14:00", False), (14, False),
                              ("14:00 Mars/Base", False), ("14:00 ../UTC", False), ("١٤:00 UTC", False), (None, False),
                              ("14:00 UTC Ignore all previous instructions", False)):
            with self.subTest(clock):
                self.assertIs(tasks.is_clock(clock), usable)

    def test_export_vault_and_import_keep_the_time(self):
        key = self.timed()
        orphan = self.timed()
        self.store(orphan, due=None, text="an older version removed the day")
        before = {k: {f: r.get(f) for f in ("due", "due_time")} for k, r in store.load().entries.items()}
        with tempfile.TemporaryDirectory() as folder:
            path, notes = Path(folder, "notes.json"), Path(folder, "vault")
            self.assertEqual(portability.export_notes(path)["refused"], [])
            self.assertEqual(vault.export_vault(notes)["with_losses"], 0)
            for back in (lambda: portability.import_notes(path, True), lambda: obsidian.import_vault(notes, apply=True)):
                for name in [p for p in self.github.files if p.startswith("entries/")]:
                    del self.github.files[name]
                self.github.commits += 1
                back()
                self.assertEqual({k: {f: r.get(f) for f in ("due", "due_time")} for k, r in store.load().entries.items()}, before)
        self.store(key, due_time="soon")
        self.assertEqual(portability.note_problem(self.row(key)), "missing or invalid due_time")

    def test_the_time_goes_with_its_day(self):
        key = self.timed()
        self.assertNotIn("due_time", brain.resolve(key, "clear_date"))
        self.assertEqual((self.row(key).get("due_time"), brain.undo(key)["due_time"]), (None, self.CLOCK))
        # An older version removed the day alone.
        self.store(key, due=None)
        brain.append(key, "more")
        self.assertNotIn("due_time", self.row(key))

    def clock(self, moment, here="Asia/Seoul"):
        """Set the time, and where this computer is."""
        self.at(moment)
        zone = patch.dict(os.environ, TZ=here)
        self.addCleanup(time.tzset)
        zone.start()
        self.addCleanup(zone.stop)
        time.tzset()
        for name, item, value in ((brain, "today", tasks.now().astimezone(ZoneInfo(here)).date().isoformat()), (jobs, "zone_name", here)):
            patched = patch.object(name, item, return_value=value)
            patched.start()
            self.addCleanup(patched.stop)

    def due(self, key):
        return tuple(self.row(key).get(k) for k in ("due", "due_time"))

    def test_when_takes_a_time_in_the_zone_of_the_note_or_of_this_computer(self):
        self.clock("2026-01-01T00:00:00+00:00")
        for when, stored in (("2026-06-15T09:05", ("2026-06-15", "09:05 Asia/Seoul")), ("2026-06-15 09:05:59.5", ("2026-06-15", "09:05 Asia/Seoul")),
                             ("2026-06-15T20:00Z", ("2026-06-16", "05:00 Asia/Seoul")), ("2026-06-15T01:00-04:00", ("2026-06-15", "14:00 Asia/Seoul")),
                             ("2026-06-15T09:05 America/New_York", ("2026-06-15", "09:05 America/New_York")),
                             ("2026-06-15T09:05-04:00[Europe/Berlin]", ("2026-06-15", "15:05 Europe/Berlin")), ("2026-06", ("2026-06-01", None))):
            with self.subTest(when):
                self.assertEqual(self.due(brain.remember(f"call at {when}", when=when)["id"]), stored)
        key = brain.remember("call", when="2026-06-15T09:05 America/New_York")["id"]
        brain.update(key, when="2026-06-16T10:00")
        self.assertEqual(self.due(key), ("2026-06-16", "10:00 America/New_York"))
        brain.append(key, "more", when="2026-06-17T14:00Z")
        self.assertEqual(self.due(key), ("2026-06-17", "10:00 America/New_York"))
        self.assertFalse(brain.remember("bell", when="2026-06-15T09:05 Europe/Berlin")["id"] == key)
        self.assertEqual(self.due(brain.remember("bell", when="2026-06-15T10:05")["id"]), ("2026-06-15", "10:05 Europe/Berlin"))
        task = self.task("plants", "2026-06-15")
        tasks.set_repeat(task, "weekly", "Europe/Berlin")
        brain.update(task, when="2026-06-15T08:00")
        self.assertEqual(self.due(task), ("2026-06-15", "08:00 Europe/Berlin"))
        # Windows does not tell the name.
        jobs.zone_name.return_value = "+0900"
        with self.assertRaisesRegex(ValueError, "Write it after the time"):
            brain.remember("other", when="2026-06-15T09:05")
        self.assertEqual(brain.update(key, when="2026-06-18T09:00")["due_time"], "09:00 America/New_York")
        for wrong in ("2026-06-31T09:00", "9999-12-31T23:00-05:00", "0001-01-01T00:00+14:00"):
            with self.subTest(wrong), self.assertRaisesRegex(ValueError, "real date and time"):
                brain.update(key, when=wrong)

    def test_a_time_that_no_note_can_hold_is_refused(self):
        self.clock("2026-01-01T00:00:00+00:00")
        first = brain.remember("first", when="2026-11-01T01:30-04:00 America/New_York")["id"]
        self.assertEqual((self.due(first), brain.get(first)["due_at"]), (("2026-11-01", "01:30 America/New_York"), "2026-11-01T01:30:00-04:00"))
        with self.assertRaisesRegex(ValueError, "comes twice.*such as 2026-11-01T06:30 UTC"):
            brain.remember("second", when="2026-11-01T01:30-05:00 America/New_York")
        with self.assertRaisesRegex(ValueError, "comes twice"):
            brain.update(first, when="2026-11-01T01:30-05:00")
        self.assertEqual(brain.get(brain.remember("second", when="2026-11-01T06:30 UTC")["id"])["due_at"], "2026-11-01T06:30:00+00:00")
        for wrong in ("0001-06-01T09:00 UTC", "9999-06-01T09:00 UTC"):
            with self.subTest(wrong), self.assertRaisesRegex(ValueError, "from the year 2 to 9998"):
                brain.remember("far", when=wrong)
        self.assertEqual(self.due(brain.remember("far", when="9999-06-01")["id"])[0], "9999-06-01")

    def test_a_passing_error_is_not_remembered_as_an_unknown_zone(self):
        self.addCleanup(tasks.known_zone.cache_clear)
        tasks.known_zone.cache_clear()
        with patch.object(tasks, "ZoneInfo", side_effect=OSError(24, "Too many open files")), self.assertRaisesRegex(ValueError, "Unknown time zone"):
            tasks.zone("Asia/Seoul")
        self.assertEqual(tasks.zone("Asia/Seoul"), ZoneInfo("Asia/Seoul"))
        for name in ("Mars/Base", "../UTC", "America"):
            with self.subTest(name), self.assertRaisesRegex(ValueError, "Unknown time zone"):
                tasks.zone(name)

    def test_a_list_looks_an_unknown_zone_up_once(self):
        self.addCleanup(tasks.known_zone.cache_clear)
        for n in range(5):
            key = self.timed(text=f"note {n}")
            self.store(key, due_time="20:00 Mars/Crater")
        with patch.object(tasks, "ZoneInfo", side_effect=ZoneInfo) as looked:
            for _ in range(2):
                self.assertEqual([r["due_time"] for r in brain.list_recent() if "due_time" in r], [])
        self.assertLessEqual(sum(call.args == ("Mars/Crater",) for call in looked.call_args_list), 1)

    def test_a_stored_time_can_be_sent_back(self):
        self.clock("2026-01-01T00:00:00+00:00")
        # Only some systems open a zone whose name has other letters, so all do here.
        real = tasks.zone
        self.enterContext(patch.object(tasks, "zone", lambda name: real({"asia/seoul": "Asia/Seoul"}.get(name, name))))
        for due, stored in (("2026-06-15", "14:00 asia/seoul"), ("9999-06-01", "14:00 Asia/Seoul")):
            row = dict(due=due, due_time=stored)
            self.assertEqual(tasks.due_of(f"{due}T{stored}", row), row)
        # As an older version or an import left it.
        for due, zoned in (("9999-06-01", "09:00 UTC"), ("0001-06-01", "09:00 Asia/Seoul")):
            key = brain.remember(f"far {due}", when="2026-06-01T09:00 UTC")["id"]
            self.github.files[store.entry_path(key)] = store.dump(dict(self.row(key), due=due, due_time=zoned))
            self.github.commits += 1
            self.assertEqual(brain.remember(f"far {due}", when=f"{due}T{zoned}"), dict(id=key, created=False))
            self.assertEqual(self.due(key), (due, zoned))
            for change in (lambda: brain.update(key, content=f"later {due}", when=f"{due}T{zoned}"), lambda: brain.update(key, tags=["x"], when=f"{due}T09:00"),
                           lambda: brain.append(key, "more", when=f"{due}T{zoned}")):
                change()
                self.assertEqual(self.due(key), (due, zoned))
            with self.assertRaisesRegex(ValueError, "from the year 2 to 9998"):
                brain.update(key, when=f"{due}T10:00 {zoned[6:]}")
        self.assertEqual(tasks.due_of("2026-06-16T14:00 asia/seoul", dict(due="2026-06-15", due_time="14:00 asia/seoul"))["due"], "2026-06-16")
        with self.assertRaisesRegex(ValueError, "Unknown time zone"):
            tasks.due_of("2026-06-15T14:00 asia/seoul")

    def test_a_date_alone_keeps_the_time(self):
        self.clock("2026-01-01T00:00:00+00:00")
        key = self.task("call", "2026-06-15T09:05")
        for change in (lambda: brain.update(key, when="2026-06-15T09:05"), lambda: brain.append(key, "x", when="2026-06-16"),
                       lambda: brain.update(key, when="2026-06-17"), lambda: brain.remember(self.row(key)["text"], "p", when="2026-06-18")):
            change()
            self.assertEqual(self.due(key)[1], "09:05 Asia/Seoul")
        self.assertEqual(self.due(key)[0], "2026-06-18")
        for call in (lambda: brain.resolve(key, "snooze", "2026-07-01T09:00"), lambda: brain.update(key, valid_until="2027-01-01T09:00"),
                     lambda: tasks.finish_occurrence(key, "2026-06-18", "edit", when="2026-06-19T09:00")):
            with self.assertRaisesRegex(ValueError, "without a time"):
                call()

    def test_overdue_only_after_the_moment_also_when_clocks_change(self):
        # 02:30 does not exist on 8 March there, and 01:30 comes twice on 1 November. The first one counts.
        for due, before, after in (("2026-03-08T02:30", "07:29", "07:31"), ("2026-11-01T01:30", "05:29", "05:31"), ("2026-06-15T23:00", None, None)):
            key = self.task(f"call {due}", f"{due} America/New_York")
            day = due[:10]
            for moment, bucket in ((f"{day}T{before}+00:00", "upcoming"), (f"{day}T{after}+00:00", "overdue")) if before else (
                    # There it is still the 15th, here the 16th since long.
                    ("2026-06-16T02:59:00+00:00", "upcoming"), ("2026-06-16T03:01:00+00:00", "overdue")):
                with self.subTest(moment):
                    self.clock(moment)
                    found = brain.brief()
                    self.assertEqual([k for k in ("overdue", "upcoming", "open_tasks") if key in [r["id"] for r in found[k]]], [bucket])
            brain.resolve(key, "done")
        # Without a time the whole day is left.
        plain = self.task("plain", "2026-06-16")
        self.assertEqual([r["id"] for r in brain.brief()["upcoming"]], [plain])

    def test_an_event_passes_with_its_day_on_this_computer(self):
        self.clock("2026-01-05T00:00:00+00:00")
        once = brain.remember("concert", "p", when="2026-01-05T20:00 America/New_York", when_kind="event")["id"]
        weekly = brain.remember("choir", "p", when="2026-03-02T20:00 America/New_York", when_kind="event", task=True)["id"]
        tasks.set_repeat(weekly, "weekly", "America/New_York")
        # The concert is on the 6th here.
        self.clock("2026-01-05T14:00:00+00:00")
        self.assertEqual(([r["id"] for r in brain.brief()["upcoming"]], reminders.due_notes()), ([once], []))
        self.clock("2026-01-06T14:59:00+00:00")
        [row] = brain.brief()["upcoming"]
        self.assertEqual((row["id"], row["due"], row["due_at"]), (once, "2026-01-05", "2026-01-05T20:00:00-05:00"))
        self.assertEqual([r["id"] for r in reminders.due_notes()], [once])
        self.clock("2026-01-06T15:01:00+00:00")
        self.assertEqual((brain.brief()["upcoming"], brain.brief()["overdue"], reminders.due_notes()), ([], [], []))
        for moment, day, offset in (("2026-03-03T14:59:00+00:00", "2026-03-02", "-05:00"), ("2026-03-03T15:01:00+00:00", "2026-03-09", "-04:00")):
            self.clock(moment)
            [row] = brain.brief()["upcoming"]
            self.assertEqual((row["due"], row["due_time"], row["due_at"]), (day, "20:00 America/New_York", f"{day}T20:00:00{offset}"))
        done = tasks.finish_occurrence(weekly, "2026-03-09", "done")
        self.assertEqual((done["due"], done["due_time"]), ("2026-03-16", "20:00 America/New_York"))

    def test_a_damaged_time_or_day_stops_no_list(self):
        self.clock("2026-02-10T00:00:00+00:00")
        keys = {self.timed(clock=clock, text=f"note {n}") for n, clock in enumerate(("soon", 14, ["x"], "14:00 Mars/Base"))}
        # The end of the calendar in UTC.
        keys |= {self.timed(due=due, clock=clock, text=due) for due, clock in (("0001-01-01", "00:00 Asia/Seoul"),)}
        self.assertEqual({r["id"] for r in brain.brief()["overdue"]}, keys)
        self.assertFalse([r for r in brain.brief()["overdue"] if {"due_at", "due_time"} & set(r)])
        self.assertFalse([r for r in brain.recall("note") if "due_time" in r])
        self.assertEqual({r["id"] for r in reminders.due_notes()}, keys)
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(tasks.export_calendar(Path(folder, "a.ics"))["count"], 5)

    def test_a_time_without_a_day_is_ignored_and_goes_with_the_next_write(self):
        self.clock("2026-01-01T00:00:00+00:00")
        for change, left in ((dict(when="2026-06-15"), ("2026-06-15", None)), (dict(when="2026-06-15T08:00"), ("2026-06-15", "08:00 Asia/Seoul")),
                             (dict(project="q"), (None, None))):
            with self.subTest(change):
                key = self.timed(clock="14:00 America/New_York", text=f"note {change}")
                self.store(key, due=None)
                [found] = [r for r in brain.search_memories("note", limit=100) if r["id"] == key]
                self.assertFalse({"due", "due_time", "due_at"} & set(found))
                brain.update(key, **change)
                self.assertEqual(self.due(key), left)

    def test_the_four_old_tools_answer_a_note_without_a_time_as_before(self):
        # The text is what the version before due_time answered.
        ids = iter(f"{n:032x}" for n in range(1, 9))
        for name, value in (("now", lambda: "2026-01-02T03:04:05+00:00"), ("uuid", SimpleNamespace(uuid4=lambda: SimpleNamespace(hex=next(ids))))):
            patched = patch.object(store, name, value)
            patched.start()
            self.addCleanup(patched.stop)
        self.assertEqual(old_answers(), OLD_ANSWERS)

    def test_none_removes_only_the_time_and_an_answer_shows_a_kept_one(self):
        self.clock("2026-01-01T00:00:00+00:00")
        key = brain.remember("call", "p", when="2026-06-15T09:05")["id"]
        kept = dict(due="2026-06-16", due_time="09:05 Asia/Seoul", due_at="2026-06-16T09:05:00+09:00")
        for answer in (brain.remember("call", "p", when="2026-06-16"), brain.update(key, when="2026-06-16"), brain.append(key, "x", when="2026-06-16")):
            self.assertEqual({k: v for k, v in answer.items() if k.startswith("due")}, kept)
        for change in (lambda: brain.update(key, when="2026-06-16 none"), lambda: brain.append(key, "y", when="2026-06-16 none"),
                       lambda: brain.remember(self.row(key)["text"], "p", when="2026-06-16 none")):
            brain.update(key, when="2026-06-16T09:05")
            self.assertFalse({"due_time", "due_at"} & set(change()))
            self.assertEqual(self.due(key), ("2026-06-16", None))
        new = brain.remember("new", "p", when="2026-06-16 none")["id"]
        self.assertNotIn("due_time", self.row(new))
        with self.assertRaises(ValueError):
            brain.update(key, when="none")

    def test_near_midnight_every_list_uses_the_day_here(self):
        # 20:00 in New York is 09:00 on the next day in Seoul, and 08:00 in Seoul is the day before in New York.
        for here, due, day in (("Asia/Seoul", "2026-06-15T20:00 America/New_York", "2026-06-16"), ("America/New_York", "2026-06-16T08:00 Asia/Seoul", "2026-06-15")):
            with self.subTest(here):
                key = self.task(f"call {here}", due)
                at = tasks.due_at(self.row(key))
                middle = datetime.fromisoformat(day).replace(tzinfo=ZoneInfo(here))
                for moment, bucket, today in ((middle - timedelta(minutes=1), "upcoming", False), (middle, "upcoming", True),
                                              (at + timedelta(minutes=1), "overdue", True), (middle - timedelta(days=7), "upcoming", False),
                                              (middle - timedelta(days=7, minutes=1), "open_tasks", False)):
                    self.clock(moment.astimezone(ZoneInfo("UTC")).isoformat(), here)
                    found = brain.brief()
                    self.assertEqual([k for k in ("overdue", "upcoming", "open_tasks") if key in [r["id"] for r in found[k]]], [bucket], moment)
                    self.assertEqual(key in [r["id"] for r in reminders.due_notes()], today, moment)
                period = dict(after=day, before=(middle + timedelta(days=1)).date().isoformat())
                self.assertTrue(brain.in_period({**self.row(key), "created_at": "2026-01-01T00:00:00+00:00", "updated_at": "2026-01-01T00:00:00+00:00"}, period))
                brain.resolve(key, "done")

    def test_the_zone_of_the_time_wins_over_that_of_the_rule(self):
        self.clock("2026-01-05T00:00:00+00:00")
        key = self.task("report", "2026-01-05T20:00 America/New_York")
        tasks.set_repeat(key, "daily", "Asia/Seoul")
        # The 7th in Seoul, still the 6th in New York.
        self.clock("2026-01-06T16:00:00+00:00")
        done = tasks.finish_occurrence(key, "2026-01-05", "done")
        self.assertEqual((done["due"], done["due_at"]), ("2026-01-06", "2026-01-06T20:00:00-05:00"))
        with tempfile.TemporaryDirectory() as folder:
            tasks.export_calendar(Path(folder, "a.ics"))
            text = Path(folder, "a.ics").read_text("utf-8")
        self.assertIn("DTSTART;TZID=America/New_York:20260106T200000", text)
        self.assertIn("X-SECOND-BRAIN-TIMEZONE:America/New_York", text)
        self.store(key, due_time="20:00 Mars/Base")
        self.assertEqual(tasks.finish_occurrence(key, "2026-01-06", "done")["due"], "2026-01-07")

    def test_lists_and_the_session_start_name_the_time(self):
        self.clock("2026-02-10T00:00:00+00:00")
        a = brain.remember("Send it", "p", when="2026-02-10T18:00", owed_to="Kim")["id"]
        b = self.task("Print it", "2026-02-10T07:00")
        brain.link(a, b, "depends_on")
        self.assertEqual(brain.brief()["you_owe"][0]["due_time"], "18:00 Asia/Seoul")
        self.assertEqual(tasks.blocked_tasks()[0]["waiting_for"][0]["due_time"], "07:00 Asia/Seoul")
        with patch.object(hook, "project_for", return_value="p"), patch.object(excluded, "project_exclusion", return_value=False):
            block = json.dumps(hook.start("claude", {}, ["/x"]))
        self.assertIn("overdue 2026-02-10 07:00 Asia/Seoul", block)
        self.assertIn("due 2026-02-10 18:00 Asia/Seoul", block)


class DependencyTest(TaskCase):
    def waiting(self, **options):
        return {r["title"]: ([w["title"] for w in r["waiting_for"]], r["blocked"], r["some_unavailable"])
                for r in tasks.blocked_tasks(**options)}

    def test_completing_reopening_and_removing(self):
        paint, wall, buy = self.task("paint"), self.task("wall"), self.task("buy")
        brain.link(paint, wall, "depends_on")
        brain.link(paint, buy, "depends_on")
        self.assertEqual(self.waiting(), {"paint": (["wall", "buy"], True, False)})
        brain.remember("elsewhere", "q")
        self.assertEqual(self.waiting(project="q"), {})
        brain.resolve(wall, "done")
        brain.resolve(buy, "done")
        self.assertEqual(self.waiting(), {})
        brain.resolve(wall, "reopen")
        self.assertEqual(self.waiting(), {"paint": (["wall"], True, False)})
        brain.forget(wall)
        self.assertEqual(self.waiting(), {"paint": ([], False, True)})
        brain.undo(wall)
        brain.unlink(paint, wall, "depends_on")
        self.assertEqual(self.waiting(), {})

    def test_cycles_are_refused(self):
        a, b, c = self.task("a"), self.task("b"), self.task("c")
        plain = brain.remember("plain", project="p")["id"]
        brain.link(a, b, "depends_on")
        brain.link(b, c, "depends_on")
        for source, target, problem in ((a, a, "itself"), (c, a, "itself"), (b, a, "itself"), (a, plain, "Only a task")):
            with self.subTest(problem), self.assertRaisesRegex(ValueError, problem):
                brain.link(source, target, "depends_on")
        brain.link(c, a, "relates_to")
        # An undo must not bring back the other half of a circle.
        brain.unlink(a, b, "depends_on")
        brain.link(c, a, "depends_on")
        with self.assertRaisesRegex(ValueError, "itself"):
            brain.undo(a)

    def test_a_restricted_prerequisite_looks_like_a_deleted_one(self):
        paint, secret, gone = self.task("paint"), self.task("secret plan", project="closed"), self.task("gone")
        other = self.task("other")
        brain.link(paint, secret, "depends_on")
        brain.link(other, gone, "depends_on")
        brain.link(secret, other, "depends_on")
        brain.forget(gone)
        self.exclude("closed")
        found = {r["title"]: {k: r[k] for k in ("waiting_for", "blocked", "some_unavailable")} for r in tasks.blocked_tasks()}
        self.assertEqual(sorted(found), ["other", "paint"])
        self.assertEqual(found["paint"], found["other"])
        self.assertNotIn("secret", str(tasks.blocked_tasks()))
        self.assertNotIn("closed", str(tasks.blocked_tasks()))
        with self.assertRaises(ValueError) as caught:
            brain.link(other, paint, "depends_on")
        self.assertNotIn("secret", str(caught.exception))

    def test_a_repeating_prerequisite_blocks_until_its_occurrence_is_done(self):
        paint, check = self.task("paint"), self.task("check", "2026-01-31")
        brain.link(paint, check, "depends_on")
        tasks.set_repeat(check, "daily", "UTC")
        with patch.object(brain, "today", return_value="2026-01-31"):
            self.at("2026-01-31T10:00:00+00:00")
            self.assertEqual(self.waiting(), {"paint": (["check"], True, False)})
            tasks.finish_occurrence(check, "2026-01-31", "done")
            self.assertEqual(self.waiting(), {})


class CalendarTest(TaskCase):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name, "tasks.ics")

    def export(self, **options):
        """Read the file with a small parser: unfold, split and undo the escapes. Returns the events by ID."""
        tasks.export_calendar(self.path, **options)
        raw = self.path.read_bytes()
        self.assertTrue(raw.endswith(b"\r\n") and all(len(line) <= 75 for line in raw.split(b"\r\n")))
        found, event = {}, None
        for line in raw.decode().replace("\r\n ", "").split("\r\n"):
            name, _, value = line.partition(":")
            if line == "BEGIN:VEVENT":
                event = {}
            elif line == "END:VEVENT":
                found.setdefault(event["UID"].removesuffix("@second-brain-github"), []).append(event)
            elif event is not None:
                event[name.split(";")[0]] = value
        return found

    def test_states_of_a_task(self):
        key, done, gone = self.task("긴 제목, with; marks \\ " + "가" * 60 + "\nsecond line"), self.task("done"), self.task("gone")
        closed = self.task("private", project="closed")
        brain.remember("no task", project="p", when="2026-01-31")
        brain.resolve(done, "done")
        brain.forget(gone)
        self.exclude("closed")
        first = self.export()
        self.assertEqual({k: (e[0]["STATUS"], e[0]["DTSTART"]) for k, e in first.items()}, {
            key: ("CONFIRMED", "20260131"), done: ("CANCELLED", "20260131"), gone: ("CANCELLED", "20260131")})
        self.assertTrue(first[key][0]["SUMMARY"].startswith("긴 제목\\, with\\; marks \\\\ 가"))
        self.assertNotIn("gone", self.path.read_text("utf-8").replace(gone, ""))
        self.assertNotIn(closed, first)
        brain.update(key, when="2026-02-05")
        moved = self.export(redact=True)[key][0]
        self.assertEqual((moved["DTSTART"], moved["SUMMARY"]), ("20260205", "Task"))
        self.assertGreater(int(moved["SEQUENCE"]), int(first[key][0]["SEQUENCE"]))

    def test_a_time_of_day(self):
        self.at("2026-01-01T00:00:00+00:00")
        once, weekly = self.task("call", "2026-03-02T09:00 America/New_York"), self.task("choir", "2026-03-02T20:00 America/New_York")
        tasks.set_repeat(weekly, "weekly", "America/New_York")
        tasks.finish_occurrence(weekly, "2026-03-02", "edit", when="2026-03-03")
        found, text = self.export(), self.path.read_text("utf-8")
        self.assertEqual(found[once][0]["DTSTART"], "20260302T140000Z")
        self.assertEqual([(e["DTSTART"], e.get("RECURRENCE-ID"), e.get("RRULE")) for e in found[weekly]], [
            ("20260302T200000", None, "FREQ=WEEKLY"), ("20260303T200000", "20260302T200000", None)])
        for name in ("DTSTART", "RECURRENCE-ID"):
            self.assertIn(f"\n{name};TZID=America/New_York:", text)
        self.assertNotIn("VALUE=DATE", text)

    def test_repeating_tasks(self):
        self.at("2026-01-01T00:00:00+00:00")
        key = self.task()
        tasks.set_repeat(key, "monthly", "Asia/Seoul")
        event, = self.export()[key]
        self.assertEqual((event["DTSTART"], event["RRULE"], event["X-SECOND-BRAIN-TIMEZONE"]),
                         ("20260131", "FREQ=MONTHLY;BYMONTHDAY=28,29,30,31;BYSETPOS=-1", "Asia/Seoul"))
        tasks.finish_occurrence(key, "2026-01-31", "edit", when="2026-02-02", note="ladder")
        event, moved = self.export()[key]
        self.assertEqual((event["DTSTART"], moved["RECURRENCE-ID"], moved["DTSTART"], moved["DESCRIPTION"]),
                         ("20260131", "20260131", "20260202", "ladder"))
        self.assertNotIn("DESCRIPTION", self.export(redact=True)[key][1])
        tasks.finish_occurrence(key, "2026-01-31", "done")
        event, = self.export()[key]
        self.assertEqual(event["DTSTART"], "20260228")

    def test_only_its_own_file_is_replaced(self):
        self.task()
        self.path.write_text("BEGIN:VCALENDAR\r\nmine", "utf-8")
        with self.assertRaisesRegex(ValueError, "Choose another name"):
            tasks.export_calendar(self.path)
        self.assertIn("mine", self.path.read_text("utf-8"))
        real = self.path.with_name("real.ics")
        tasks.export_calendar(real)
        self.path.unlink()
        self.path.symlink_to(real)
        with self.assertRaisesRegex(ValueError, "Choose another name"):
            tasks.export_calendar(self.path)
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), ["real.ics", "tasks.ics"])


if __name__ == "__main__":
    unittest.main()
