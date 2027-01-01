import asyncio
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import activity
import brain
import http_api
import organize
import overview
import portability
import store
import trash
from tests.test_history import HistoryCase


class TrashTest(HistoryCase):
    def trashed(self, *texts, days=0):
        keys = self.notes(*texts)
        for key in keys:
            brain.forget(key)
            if days:
                self.age(key, days)
        return keys

    def age(self, key, days, **fields):
        """Let a note look as if it went to the trash earlier."""
        then, row = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(), self.row(key)
        self.put(dict(row, deleted_at=then, updated_at=then) | fields)

    def put(self, row):
        self.github.files[store.entry_path(row["id"])] = store.dump(row)
        self.github.commits += 1

    def items(self, *keys):
        return [brain.Source(id=k, revision=self.row(k)["revision"]) for k in keys]

    def there(self, *keys):
        return [k in store.load().entries for k in keys]


class PurgeTest(TrashTest):
    def test_a_preview_deletes_nothing_and_says_what_stays(self):
        one, two = self.trashed("one", "two")
        keeper = self.notes("keeper")[0]
        row = self.row(keeper)
        self.put(dict(row, links=[dict(target=one, type="relates_to")]))
        before = dict(self.github.files)
        plan = trash.purge(self.items(one, two))
        self.assertEqual((plan["applied"], plan["count"], [n["linked_from"] for n in plan["notes"]]), (False, 2, [1, 0]))
        for words in ("Git history", "clones", "exports", "cannot"):
            self.assertIn(words, plan["stays"])
        self.assertEqual(self.github.files, before)
        commits = self.github.commits
        self.assertTrue(trash.purge(self.items(one, two), True)["applied"])
        self.assertEqual((self.there(one, two, keeper), self.github.commits), ([False, False, True], commits + 1))
        self.assertEqual(set(before) - set(self.github.files), {store.entry_path(k) for k in (one, two)})
        self.assertEqual(activity.read(store.activity_path())[-1]["operation"], "Delete permanently")
        # What pointed at it can still be read.
        self.assertEqual((brain.connections(keeper), brain.get(keeper)["text"]), ([], "keeper"))
        with self.assertRaisesRegex(ValueError, "not found"):
            brain.undo(one)

    def test_only_a_note_that_is_still_in_the_trash_as_it_was_shown_goes(self):
        live, gone = self.notes("live") + self.trashed("gone")
        shown, before = self.items(gone), dict(self.github.files)
        for items in ([brain.Source(id=live, revision=1)], [brain.Source(id=gone, revision=1)], [brain.Source(id="f" * 32, revision=1)],
                      [*shown, brain.Source(id=live, revision=1)]):
            for apply in (False, True):
                with self.assertRaisesRegex(ValueError, "Nothing was deleted"):
                    trash.purge(items, apply)
        self.assertEqual(self.github.files, before)
        brain.undo(gone)
        brain.append(gone, "in use again")
        brain.forget(gone)
        with self.assertRaisesRegex(ValueError, "Nothing was deleted"):
            trash.purge(shown, True)
        self.assertEqual(self.there(gone), [True])

    def test_a_note_restored_during_the_delete_stays(self):
        one, two = self.trashed("one", "two")
        self.github.before_commit = lambda: brain.undo(one)
        with self.assertRaisesRegex(ValueError, "Nothing was deleted"):
            trash.purge(self.items(one, two), True)
        self.assertEqual(self.there(one, two), [True, True])
        self.assertNotIn("deleted_at", self.row(one))

    def test_a_lost_answer_and_a_repeat_do_no_harm(self):
        one, two = self.trashed("one", "two")
        items, call = self.items(one), store.graphql

        def lost(query, **variables):
            found = call(query, **variables)
            if query == store.COMMIT:
                raise store.Unconfirmed("lost")
            return found
        with patch.object(store, "graphql", lost):
            self.assertEqual(trash.purge(items, True)["count"], 1)
        with self.assertRaisesRegex(ValueError, "Nothing was deleted"):
            trash.purge(items, True)
        self.assertEqual(self.there(one, two), [False, True])

        def unsent(query, **variables):
            if query == store.COMMIT:
                raise store.Unconfirmed("lost")
            return call(query, **variables)
        with patch.object(store, "graphql", unsent), self.assertRaisesRegex(RuntimeError, "may or may not"):
            trash.purge(self.items(two), True)
        self.assertEqual(self.there(two), [True])

    def test_no_ai_client_can_do_it(self):
        [key] = self.trashed("one", days=400)
        names = {t.name for t in asyncio.run(brain.server.list_tools())}
        self.assertFalse([n for n in names if "purge" in n or "retention" in n or "trash" in n])
        self.assertFalse([r for r in http_api.ROUTES if r[2] in ("purge", "retention")])
        token = store.WRITER.set(store.CLIENT)
        self.addCleanup(store.WRITER.reset, token)
        for call in (lambda: trash.purge(self.items(key), True), lambda: trash.retention(30, True), lambda: trash.retention(30)):
            with self.assertRaisesRegex(ValueError, "Only the user"):
                call()
        self.assertEqual((self.there(key), trash.days()), ([True], None))

    def test_a_group_undo_does_not_bring_it_back(self):
        keys = self.notes("one", "two")
        with self.named("Cursor"):
            group = self.tag(keys)["group"]
        brain.forget(keys[0])
        trash.purge(self.items(keys[0]), True)
        done = self.ai("undo", group=group, apply=True)
        self.assertEqual(([n["id"] for n in done["notes"]], self.there(*keys)), ([keys[1]], [False, True]))
        self.assertEqual(overview.undo_changes([dict(id=keys[0], revision=2, to=1)], True)["count"], 0)

    def test_notes_that_named_a_deleted_one_can_be_read_exported_and_imported(self):
        source, other = self.notes("source fact", "other fact")
        brain.link(other, source, "relates_to")
        project = self.row(source)["project"]
        found = brain.digest(project)
        made = brain.save_digest(project, "Both facts", found["start"], found["end"], [brain.Source(id=k, revision=self.row(k)["revision"]) for k in (source, other)])
        brain.forget(source)
        before = brain.list_recent()
        self.assertEqual(trash.purge(self.items(source), True)["digests_hidden"], 1)
        # A deleted source hides its digest, in the trash and after it.
        self.assertEqual(brain.list_recent(), before)
        self.assertEqual([b["reason"] for b in organize.check_links()["broken_links"]][:1], ["unavailable"])
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder, "notes.json")
            self.assertEqual(portability.export_notes(str(file))["refused"], [])
            self.assertNotIn("source fact", file.read_text())
            self.assertEqual(portability.import_notes(str(file))["summary"], "0 new, 2 identical, 0 conflicting, 0 refused")
            self.github.files = {"README.md": "x"}
            self.github.commits += 1
            found = portability.import_notes(str(file), apply=True)
            self.assertEqual((found["summary"], found["removed_links"]), ("2 new, 0 identical, 0 conflicting, 0 refused", 2))
        self.assertEqual(self.there(source, other, made["id"]), [False, True, True])
        # The digest of a deleted source stays out of recall there too.
        self.assertTrue(brain.digests.hidden_reason(store.load(), self.row(made["id"])))

    def test_undo_and_a_replaced_note_after_it(self):
        old, new, other, third = self.notes("old plan", "new plan", "other", "third")
        brain.link(new, old, "supersedes")
        brain.link(other, new, "relates_to")
        brain.unlink(other, new)
        brain.forget(new)
        # What it replaced does not come back by itself, so the result names it, unless another note replaces it too.
        brain.link(third, old, "supersedes")
        self.assertEqual(trash.purge(self.items(new))["still_deprecated"], [])
        brain.unlink(third, old, "supersedes")
        for apply in (False, True):
            self.assertEqual(trash.purge(self.items(new), apply)["still_deprecated"], [dict(id=old, title="old plan")])
        self.assertEqual((self.row(old)["status"], self.there(new)), ("deprecated", [False]))
        self.assertEqual(brain.set_status(old, "active")["status"], "active")
        # An earlier version can hold a link to it. It leads nowhere, and the note can be read.
        brain.undo(other)
        self.assertEqual(([e["target"] for e in self.row(other)["links"]], brain.connections(other)), ([new], []))
        self.assertEqual(brain.get(other)["text"], "other")

    def test_the_original_format_has_no_trash(self):
        self.legacy("one")
        with self.assertRaisesRegex(ValueError, "original format"):
            trash.purge([brain.Source(id=f"{0:032x}", revision=1)], True)


class RetentionTest(TrashTest):
    def test_nothing_goes_until_the_user_turns_it_on(self):
        [old] = self.trashed("old", days=4000)
        self.assertIsNone(trash.days())
        for start in (trash.start, trash.quietly):
            start()
        self.assertEqual(self.there(old), [True])
        found = trash.retention(30)
        self.assertEqual((found["days"], found["applied"], found["count"], trash.days(), self.there(old)), (None, False, 1, None, [True]))

    def test_it_deletes_what_is_older_and_nothing_else(self):
        old, live = self.trashed("old", days=31)[0], self.notes("live")[0]
        young, restored = self.trashed("young", days=29)[0], self.trashed("restored", days=60)[0]
        self.age(live, 90)
        self.put({k: v for k, v in self.row(live).items() if k != "deleted_at"})
        # Back in the trash since today, with the time of the first delete.
        self.put(dict(self.row(restored), updated_at=store.now()))
        done = trash.retention(30, True)
        self.assertEqual((done["applied"], [n["id"] for n in done["notes"]], done["days"], trash.days()), (True, [old], 30, 30))
        self.assertEqual(self.there(old, live, young, restored), [False, True, True, True])
        self.age(young, 31)
        trash.quietly()
        self.assertEqual(self.there(live, young, restored), [True, False, True])
        self.assertEqual(trash.retention(0, True)["days"], None)
        self.age(restored, 99)
        trash.quietly()
        self.assertEqual((trash.days(), self.there(restored)), (None, [True]))

    def test_a_date_that_cannot_be_trusted_deletes_nothing(self):
        keys = self.trashed("damaged", "future", "no zone", "damaged edit", days=90)
        for key, fields in zip(keys, (dict(deleted_at="last spring"), dict(deleted_at="2999-01-01T00:00:00+00:00"),
                                      dict(deleted_at=store.now()[:19]), dict(updated_at="x"))):
            self.put(self.row(key) | fields)
        self.assertEqual(trash.retention(30, True)["count"], 0)
        self.assertEqual(self.there(*keys), [True] * 4)

    def test_a_date_that_is_no_text_does_not_stop_the_others(self):
        """Reading a repository skips such a note already. This is for one that gets here in another way."""
        damaged, old = self.trashed("damaged", "old", days=90)
        found = store.load()
        for value in (5, ["x"], dict(a=1)):
            snapshot = replace(found, entries={**found.entries, damaged: dict(found.entries[damaged], deleted_at=value)})
            with self.subTest(value), patch.object(store, "load", return_value=snapshot):
                self.assertEqual([n["id"] for n in trash.retention(30)["notes"]], [old])

    def test_a_restore_that_lands_during_the_run_wins(self):
        one, two = self.trashed("one", "two", days=90)
        self.github.before_commit = lambda: brain.undo(one)
        self.assertEqual([n["id"] for n in trash.retention(30, True)["notes"]], [two])
        self.assertEqual(self.there(one, two), [True, False])
        self.assertNotIn("deleted_at", self.row(one))

    def test_a_damaged_setting_means_off_and_a_wrong_one_is_refused(self):
        [old] = self.trashed("old", days=4000)
        for text in ("{", "[]", '{"days": "30"}', '{"days": true}', '{"days": 0}', '{"days": -1}'):
            trash.path().write_text(text)
            trash.quietly()
            self.assertEqual((trash.days(), self.there(old)), (None, [True]), text)
        for days in (-1, 99999, "30", True):
            with self.assertRaisesRegex(ValueError, "days"):
                trash.retention(days, True)

    def test_a_failed_delete_does_not_turn_it_on(self):
        self.trashed("old", days=90)
        with patch.object(store, "commit", side_effect=store.Conflict("busy")), self.assertRaises(store.Conflict):
            trash.retention(30, True)
        self.assertIsNone(trash.days())

    def test_a_clock_that_is_far_ahead_deletes_nothing(self):
        key = self.trashed("not old at all")[0]
        ahead = datetime.now(timezone.utc) + timedelta(days=90)
        with patch.object(trash, "datetime", wraps=datetime) as clock, patch.object(trash.time, "time", return_value=ahead.timestamp()), \
                patch.object(store, "api", lambda path, *a: dict(resources=dict(core=dict(reset=datetime.now().timestamp()))) if path == "rate_limit" else self.github.api(path, *a)):
            clock.now.return_value = ahead
            with self.assertRaisesRegex(ValueError, "clock of this computer.*Nothing was deleted"):
                trash.retention(30, True)
        self.assertEqual((self.there(key), trash.days()), ([True], None))

    def test_it_belongs_to_one_repository(self):
        trash.retention(30, True)
        with patch.dict("os.environ", BRAIN_REPO="user/other"):
            self.assertIsNone(trash.days())

    def test_many_notes_go_in_steps(self):
        self.trashed("a", "b", "c", days=90)
        with patch.object(store, "FILES_PER_COMMIT", 2):
            self.assertEqual([(d["count"], d["left"]) for d in (trash.retention(30, True), trash.retention(None, True))], [(2, 1), (1, 0)])

    def test_the_start_runs_it_in_the_background_and_never_fails(self):
        trash.retention(30, True)
        with patch.object(store, "mutate", side_effect=RuntimeError("PLANT")), patch("sys.stderr") as stderr:
            trash.quietly()
        self.assertIn("cli.py retention --apply", str(stderr.mock_calls))
        self.assertNotIn("PLANT", str(stderr.mock_calls))
        [old] = self.trashed("old", days=90)
        trash.start().join(5)
        self.assertEqual(self.there(old), [False])

    def test_the_command_line(self):
        [one, two] = self.trashed("one", "two", days=90)
        self.assertEqual(self.cli("purge", f"{one}:2")[1]["applied"], False)
        self.assertEqual(self.cli("purge", f"{one}:2", "--apply")[1]["count"], 1)
        self.assertEqual(self.cli("purge", one)[0], 1)
        self.assertEqual(self.cli("retention")[1]["days"], None)
        self.assertEqual(self.cli("retention", "30")[1]["count"], 1)
        self.assertEqual(self.cli("retention", "30", "--apply")[1]["days"], 30)
        self.assertEqual(self.there(one, two), [False, False])


if __name__ == "__main__":
    unittest.main()
