import json
import os
import re
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import activity
import brain
import cli
import organize
import store
from tests.test_brain import RepositoryTest

PLANTED = ("PLANTnote text", "PLANTproject", "ghp_" + "PLANT" * 8, "PLANT-query")


class ActivityTest(RepositoryTest):
    def rows(self, **filters):
        return cli.show_activity(**dict(since="", operation="", result="", redact=False, keep_days=None) | filters)

    def log(self):
        return store.activity_path().read_text("utf-8")

    def test_writes_and_failures_without_any_content(self):
        key = brain.remember(PLANTED[0], PLANTED[1], tags=["PLANTtag"])["id"]
        brain.recall(PLANTED[3])
        with self.assertRaises(ValueError):
            brain.remember(PLANTED[2])
        brain.forget(key)
        with self.assertRaises(ValueError):
            brain.forget(key)
        self.github.visibility = "PUBLIC"
        with self.assertRaises(ValueError):
            brain.remember(PLANTED[0])
        self.github.visibility = "PRIVATE"
        with patch.object(store, "repository_info", side_effect=store.NotFound("PLANT user/notes")), \
                self.assertRaises(ValueError):
            brain.remember(PLANTED[0])
        self.assertEqual([(r["operation"], r["result"]) for r in self.rows()], [
            ("Save memory", "ok"), ("Save memory", "refused"), ("Move memory to trash", "ok"),
            ("Move memory to trash", "refused"),
            ("Save memory", "refused"), ("Save memory", "denied")])
        self.assertEqual(self.rows()[0]["ids"], [key])
        for bad in ("PLANT", "user/notes"):
            self.assertNotIn(bad, self.log())
        self.assertEqual(len(self.rows(result="denied")), 1)
        self.assertEqual(len(self.rows(operation="Save memory", since="2000-01-01")), 4)
        self.assertEqual(self.rows(since="9999"), [])
        self.assertEqual(self.rows(redact=True)[0]["ids"], 1)

    def test_old_rows_expire_and_can_be_deleted(self):
        brain.remember("one")
        path, old = store.activity_path(), self.rows()[0]
        old["at"] = (datetime.now(timezone.utc) - timedelta(days=activity.KEEP_DAYS + 1)).isoformat()
        activity.replace(path, [old])
        brain.remember("two")
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.rows(keep_days=0), [])

    def test_a_log_that_cannot_be_written_does_not_fail_the_write(self):
        store.activity_path().mkdir(parents=True)
        self.assertTrue(brain.remember("one")["id"])
        with self.assertRaises(OSError):
            activity.replace(store.activity_path(), [])
        self.assertEqual(list(store.activity_path().parent.glob("tmp*")), [])

    def test_a_damaged_full_log_does_not_make_a_write_look_failed(self):
        store.activity_path().parent.mkdir(parents=True, exist_ok=True)
        store.activity_path().write_text("[" * 200_000 + "\n" + "x" * activity.SIZE_LIMIT + "\n")
        self.assertTrue(brain.remember("one")["id"])
        self.assertEqual(len(self.rows()), 1)

    def test_the_file_is_private_and_wrong_rows_and_dates_are_refused(self):
        brain.remember("one")
        path = store.activity_path()
        path.chmod(0o644)
        brain.remember("two")
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        with open(path, "a") as file:
            for row in (dict(at=1, actor="cli", operation="x", result="ok", ids=[]),
                        dict(at="9", actor="cli", operation="x", result="ok", ids="all")):
                file.write(json.dumps(row) + "\n")
        self.assertEqual(len(self.rows(redact=True)), 2)
        for since in ("yesterday", "2026-13-01"):
            with self.subTest(since), self.assertRaisesRegex(ValueError, "since must be a real date"):
                self.rows(since=since)

    def test_every_operation_of_the_code_has_a_name_in_the_log(self):
        source = "".join(p.read_text("utf-8") for p in Path(activity.__file__).parent.glob("*.py"))
        used = re.findall(r'(?:mutate\(\w+, |bulk\(\w+, \w+, |edit\(\w+, [\w"]+, )"([^"]+)"', source)
        self.assertGreater(len(used), 12)
        self.assertEqual(set(used) - set(activity.OPERATIONS), set())


if __name__ == "__main__":
    unittest.main()


class RecalledTest(RepositoryTest):
    def recall(self, query="tea", **more):
        return [r["id"] for r in brain.recall(query, **more)["results"]]

    def counts(self, **more):
        return {n["title"]: n["recalls"] for n in brain.most_recalled(**more)["notes"]}

    def test_counts_only_ids_of_what_recall_returned(self):
        green, black = (brain.remember(t, "PLANTproject")["id"] for t in ("green tea", "black tea"))
        brain.remember("coffee")
        self.assertEqual((self.counts(), len(self.recall()), self.recall("green")), ({}, 2, [green]))
        self.assertEqual(brain.most_recalled()["notes"][0], dict(id=green, title="green tea", project="PLANTproject", recalls=2))
        self.assertEqual((self.counts(limit=1), self.counts(project="default")), ({"green tea": 2}, {}))
        self.assertEqual(json.loads(store.recalls_path().read_text()), dict(counts={green: 2, black: 1}))
        self.assertEqual(store.recalls_path().stat().st_mode & 0o777, 0o600)
        brain.forget(green)
        self.assertEqual(self.counts(), {"black tea": 1})

    def test_equal_counts_keep_the_order_of_the_file(self):
        first, second, third = (brain.remember(f"tea {n}")["id"] for n in range(3))
        for order in ([first, second, third], [third, first, second]):
            store.recalls_path().write_text(json.dumps(dict(counts={key: 2 for key in order})))
            self.assertEqual([n["id"] for n in brain.most_recalled(2)["notes"]], order[:2])

    def test_can_be_turned_off(self):
        brain.remember("tea")
        self.recall()
        self.assertEqual(cli.run("recalled", dict(limit=5, project="", off=True, on=False), False), dict(counting=False, recalls=None, replaced=0, notes=[]))
        self.recall()
        self.assertEqual(json.loads(store.recalls_path().read_text()), dict(off=True))
        self.assertTrue(cli.run("recalled", dict(limit=5, project="", off=False, on=True), False)["counting"])
        self.recall()
        self.assertEqual(self.counts(), dict(tea=1))
        # Turning it on again keeps the counts.
        cli.run("recalled", dict(limit=5, project="", off=False, on=True), False)
        self.assertEqual(self.counts(), dict(tea=1))

    def test_excluded_and_archived_projects_are_left_out(self):
        for project in ("open", "secret", "shut"):
            brain.remember("tea " + project, project)
        organize.set_project("shut", archived=True, apply=True)
        with patch("excluded.project_exclusion", side_effect=lambda name: {name == "secret"}):
            self.recall()
            self.recall(project="shut")
            self.assertEqual(self.counts(), {"tea open": 1})
            self.assertEqual(self.counts(project="shut"), {"tea shut": 1})
        self.assertEqual(len(json.loads(store.recalls_path().read_text())["counts"]), 2)

    def test_figures_count_only_what_the_list_may_name(self):
        """Recalls and replaced notes are counted for every note that the list may name, also beyond its limit."""
        figures = lambda **more: [brain.most_recalled(1, **more)[k] for k in ("recalls", "replaced")]
        for project in ("open", "secret", "shut"):
            old, new = (brain.remember(f"tea {n} {project}", project)["id"] for n in ("old", "new"))
            brain.link(new, old, "supersedes")
        # Replaced by nothing, only out of use.
        brain.set_status(brain.remember("tea bags", "open")["id"], "deprecated")
        gone = brain.remember("tea gone", "open")["id"]
        store.recalls_path().write_text(json.dumps(dict(counts={k: 1 for k in store.load().entries})))
        brain.forget(gone)
        self.assertEqual((figures(), figures(project="open")), ([7, 3], [3, 1]))
        organize.set_project("shut", archived=True, apply=True)
        with patch("excluded.project_exclusion", side_effect=lambda name: {name == "secret"}):
            self.assertEqual((figures(), figures(project="secret")), ([3, 1], [0, 0]))
        held = next(r["id"] for r in store.load().entries.values() if r["text"] == "tea old open")
        with patch.object(brain.digests, "is_held", lambda row: row["id"] == held):
            self.assertEqual(figures(project="open"), [2, 0])

    def test_a_recall_never_fails_because_of_the_count(self):
        brain.remember("tea")
        path = store.recalls_path()
        for text in ("[" * 200_000, "[]", '{"counts": {"x": 1}}', '{"counts": 3}'):
            path.write_text(text)
            self.assertEqual((len(self.recall()), self.counts()), (1, dict(tea=1)))
        with patch("excluded.project_exclusion", side_effect=ValueError("hooks.json")):
            self.assertEqual(len(self.recall()), 1)
        path.unlink()
        path.mkdir()
        self.assertEqual(len(self.recall()), 1)

    @unittest.skipIf(os.name == "nt", "Windows has no fcntl")
    def test_a_recall_skips_the_count_instead_of_waiting(self):
        brain.remember("tea")
        self.recall()
        found = []
        reader = threading.Thread(target=lambda: found.extend(self.recall()), daemon=True)
        with store.locked(store.recalls_path()):
            reader.start()
            reader.join(20)
            self.assertFalse(reader.is_alive(), "recall waits for the lock")
        self.assertEqual((len(found), self.counts()), (1, dict(tea=1)))
        self.recall()
        self.assertEqual(self.counts(), dict(tea=2))

    @unittest.skipIf(os.name == "nt", "Windows has no fcntl")
    def test_turning_it_off_during_a_recall_is_kept(self):
        brain.remember("tea")
        self.recall()
        read, switch = activity.recalled, threading.Thread(
            target=lambda: cli.run("recalled", dict(limit=5, project="", off=True, on=False), False), daemon=True)

        def slow(path):
            counts = read(path)
            if not switch.ident:
                switch.start()
                # Long enough to write, unless the lock holds it back.
                switch.join(0.5)
            return counts
        with patch.object(activity, "recalled", side_effect=slow):
            self.recall()
            switch.join(20)
        self.assertFalse(switch.is_alive())
        self.assertEqual(json.loads(store.recalls_path().read_text()), dict(off=True))

    def test_a_folder_that_cannot_be_written_only_loses_the_count(self):
        brain.remember("tea")
        self.recall()
        with patch.object(activity.tempfile, "mkstemp", side_effect=PermissionError("read-only")):
            self.assertEqual(len(self.recall()), 1)
        with patch.object(activity.os, "replace", side_effect=PermissionError("open elsewhere")):
            self.assertEqual(len(self.recall()), 1)
        self.assertEqual(self.counts(), dict(tea=1))
        self.assertEqual(list(store.recalls_path().parent.glob("tmp*")), [])
