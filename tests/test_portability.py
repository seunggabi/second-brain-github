import contextlib
import copy
import hashlib
import io
import json
import os
import subprocess
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import brain
import cli
import portability
import store
from tests.test_brain import REAL_API, FakeGitHub, RepositoryTest

SECRET = "DB_PASSWORD=hunter"
# The layout format 1 was released with. It must stay importable, so do not regenerate it with newer code.
RELEASED = '''
{
  "format": "second-brain-github-export",
  "version": 1,
  "count": 1,
  "sha256": "388a4ff12d9b43cfd5d22ba92aa4cf5f7297b8c9ded312aa1f1864fc4ffb98b8",
  "notes": [
    {
      "id": "11111111111111111111111111111111",
      "revision": 2,
      "project": "home",
      "text": "second\u2028둘째",
      "tags": [
        "x"
      ],
      "status": "active",
      "links": [],
      "history": [
        {
          "action": "update",
          "at": "2026-01-02T00:00:00+00:00",
          "before": {
            "revision": 1,
            "project": "home",
            "text": "first",
            "tags": [],
            "status": "active",
            "links": [],
            "created_at": "2026-01-01T00:00:00+00:00"
          }
        }
      ],
      "created_at": "2026-01-01T00:00:00+00:00",
      "updated_at": "2026-01-02T00:00:00+00:00",
      "source": "chat"
    }
  ]
}
'''.strip()


class PortabilityTest(RepositoryTest):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.file = self.folder / "notes.json"

    def use(self, github, name):
        """Switch to another repository. The name keeps their caches apart."""
        self.github = github
        for item in (patch.object(store, "api", github.api), patch.dict(os.environ, BRAIN_REPO=f"user/{name}")):
            item.start()
            self.addCleanup(item.stop)

    def seed(self):
        a, b, c = (brain.remember(t, project="집", tags=["x"])["id"] for t in ("하나", "two", "three"))
        brain.link(a, b)
        brain.link(b, a, "follows")
        brain.link(a, c)
        brain.update(a, "하나 v2", when="2026-06")
        brain.forget(c)
        return a, b, c

    def export(self, name="notes.json"):
        portability.export_notes(self.folder / name, overwrite=True)
        return json.loads((self.folder / name).read_text("utf-8"))

    def write(self, document, seal=True):
        if seal:
            document["count"] = len(document["notes"])
            document["sha256"] = hashlib.sha256(portability.canonical(document["notes"])).hexdigest()
        self.file.write_text(json.dumps(document), "utf-8")

    def load(self, apply=True):
        return portability.import_notes(self.file, apply)

    def test_a_decomposed_project_name_is_imported_composed(self):
        name = unicodedata.normalize("NFD", "집")
        note = dict(store.new_entry("x", "a"), project=name)
        document = dict(format=portability.KIND, version=portability.VERSION, notes=[note])
        self.write(document)
        self.assertEqual(self.counts(self.load()), [1, 0, 0, 0])
        self.assertEqual(json.loads(self.github.files[store.entry_path(note["id"])])["project"], "집")
        self.assertEqual(self.counts(self.load()), [0, 1, 0, 0])
        self.assertEqual(len(portability.rollback_import(self.file, True)["remove"]), 1)

    def counts(self, report):
        return [len(report[k]) for k in ("new", "identical", "conflicting", "refused")]


class ExportTest(PortabilityTest):
    def test_file_is_private_and_never_overwritten(self):
        self.seed()
        result = portability.export_notes(self.file)
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
        document = json.loads(self.file.read_text("utf-8"))
        self.assertEqual((document["version"], document["count"], len(document["notes"])), (1, 3, 3))
        self.assertEqual(document["sha256"], result["sha256"])
        self.file.write_text("mine")
        self.file.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "already exists"):
            portability.export_notes(self.file)
        self.assertEqual(self.file.read_text(), "mine")
        portability.export_notes(self.file, overwrite=True)
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
        self.assertEqual([p.name for p in self.folder.iterdir()], ["notes.json"])

    def test_original_format(self):
        rows = self.legacy("하나", "two")
        self.assertEqual(self.export()["count"], 2)
        for apply in (False, True):
            with self.assertRaisesRegex(ValueError, "migrate"):
                self.load(apply)
        self.use(FakeGitHub(), "target")
        self.load()
        self.assertEqual({r["id"]: r["created_at"] for r in brain.list_recent()},
                         {r["id"]: r["created_at"] for r in rows})


class ImportTest(PortabilityTest):
    def test_round_trip(self):
        a, _, c = self.seed()
        source = self.export()
        self.use(FakeGitHub(), "target")
        self.assertEqual(self.counts(self.load(apply=False)), [3, 0, 0, 0])
        self.assertEqual(self.github.commits, 0)
        self.assertEqual(self.load()["imported"], 3)
        self.assertEqual(self.export("again.json"), source)
        self.assertEqual([r["id"] for r in brain.list_recent(in_trash=True)], [c])
        self.assertEqual(brain.undo(a)["text"], "하나")

    def test_repeat_changes_nothing(self):
        self.seed()
        self.export()
        self.use(FakeGitHub(), "target")
        self.load()
        files, commits = dict(self.github.files), self.github.commits
        self.assertEqual(self.counts(self.load()), [0, 3, 0, 0])
        self.assertEqual((self.github.files, self.github.commits), (files, commits))

    def test_conflicting_ids(self):
        a, b, _ = self.seed()
        self.export()
        source = self.github
        self.use(FakeGitHub(), "target")
        self.load()
        # Same IDs, other content: b differs, and a is missing.
        self.use(FakeGitHub(), "third")
        row = dict(store.new_entry("someone else's", "p"), id=b)
        store.mutate(lambda _: (None, {b: row}))
        report = self.load()
        self.assertEqual(self.counts(report), [2, 0, 1, 0])
        new_id = report["conflicting"][0]["new_id"]
        found = store.load().entries
        self.assertEqual(found[b], row)
        self.assertEqual(found[new_id]["text"], "two")
        self.assertEqual(found[a]["links"][0]["target"], new_id)
        targets = {e["target"] for h in found[a]["history"] for e in h["before"]["links"]}
        self.assertIn(new_id, targets)
        self.assertNotIn(b, targets)
        commits = self.github.commits
        self.assertEqual(self.counts(self.load()), [0, 3, 0, 0])
        brain.update(new_id, "edited after the import")
        self.assertEqual(self.counts(self.load()), [0, 3, 0, 0])
        self.assertEqual(self.github.commits, commits + 1)
        self.assertNotEqual(source.files, self.github.files)

    def test_secrets_are_refused_without_their_text(self):
        a, b, c = self.seed()
        document = self.export()
        notes = {n["id"]: n for n in document["notes"]}
        notes[b]["text"] = SECRET
        notes[c]["history"][0]["before"]["text"] = SECRET
        self.write(document)
        self.use(FakeGitHub(), "target")
        for apply in (False, True):
            report = self.load(apply)
            self.assertEqual(self.counts(report), [1, 0, 0, 2])
            self.assertEqual({r["id"]: (r["project"], r["created_at"]) for r in report["refused"]},
                             {k: (notes[k]["project"], notes[k]["created_at"][:19] + "+00:00") for k in (b, c)})
            self.assertEqual(report["removed_links"], 2)
            self.assertNotIn("hunter", json.dumps(report))
        self.assertNotIn("hunter", json.dumps(self.github.files))
        self.assertEqual(store.load().entries[a]["links"], [])
        self.assertEqual(self.counts(self.load()), [0, 1, 0, 2])
        self.export("again.json")
        self.file = self.folder / "again.json"
        self.assertEqual(self.counts(self.load()), [0, 1, 0, 0])

    def test_a_link_to_a_note_that_is_nowhere_never_costs_the_note(self):
        """An older version exports such links after a note was deleted for good."""
        a, b, c = self.seed()
        document = self.export()
        document["notes"] = [n for n in document["notes"] if n["id"] != c]
        self.write(document)
        # Into the same repository, where the target still exists, nothing changes.
        self.assertEqual((self.counts(self.load()), self.load()["removed_links"]), ([0, 2, 0, 0], 0))
        self.use(FakeGitHub(), "target")
        for apply in (False, True):
            report = self.load(apply)
            self.assertEqual((self.counts(report), report["removed_links"]), ([2, 0, 0, 0], 1))
        row = store.load().entries[a]
        self.assertEqual([e["target"] for e in row["links"]], [b])
        self.assertNotIn(c, json.dumps(row))
        self.assertEqual((row["text"], len(row["history"])), ("하나 v2", 3))
        self.assertEqual(self.counts(self.load()), [0, 2, 0, 0])
        # With the target in the repository, the link stays, and it still counts as the same note after that one is gone.
        self.use(FakeGitHub(), "third")
        store.mutate(lambda _: (None, {c: dict(store.new_entry("three", "p"), id=c)}))
        self.assertEqual((self.counts(self.load(False)), self.load()["removed_links"]), ([2, 0, 0, 0], 0))
        self.assertEqual([e["target"] for e in store.load().entries[a]["links"]], [b, c])
        store.mutate(lambda _: (None, {c: None}))
        self.assertEqual(self.counts(self.load()), [0, 2, 0, 0])

    def test_one_bad_note_does_not_block_a_backup(self):
        a, b, _ = self.seed()
        for key, fields in ((a, dict(valid_from="2026-02-01", valid_until="2026-01-01")), (b, dict(source=" "))):
            row = dict(store.load().entries[key], **fields)
            store.mutate(lambda _: (None, {key: row}))
        report = portability.export_notes(self.file)
        self.assertEqual({r["id"]: r["reason"].split(",")[0] for r in report["refused"]},
                         {a: "invalid valid_until", b: "missing or invalid source"})
        self.assertEqual(report["count"], 3)
        self.use(FakeGitHub(), "target")
        self.assertEqual(self.counts(self.load()), [1, 0, 0, 2])

    def test_unreadable_export_is_not_saved(self):
        self.seed()
        with patch.object(portability, "read", side_effect=ValueError("bad")), self.assertRaises(ValueError):
            portability.export_notes(self.file)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_duplicate_original_ids_are_not_dropped(self):
        rows = self.legacy("A", "B")
        rows[1]["id"] = rows[0]["id"]
        self.github.files["memories.json"] = store.dump(rows)
        self.github.commits += 1
        with self.assertRaisesRegex(ValueError, "duplicate"):
            portability.export_notes(self.file)
        self.assertFalse(self.file.exists())

    def test_the_day_of_a_refused_note_holds_nothing_else(self):
        key, *_ = self.seed()
        document = self.export()
        [note] = [n for n in document["notes"] if n["id"] == key]
        note["text"] = SECRET
        self.use(FakeGitHub(), "target")
        for at, day in (("2026-01-02T03:04:05.4111111111111111+00:00", "2026-01-02T03:04:05+00:00"),
                        ("2026-01-02T12:04:05+09:00:00.411111", "2026-01-02T03:04:04+00:00"), ("0001-01-01T00:00:00+09:00", None)):
            with self.subTest(at):
                note["created_at"] = at
                self.write(document)
                [refused] = self.load(apply=False)["refused"]
                self.assertEqual(refused.get("created_at"), day)
                self.assertNotIn("4111", json.dumps(refused))

    def test_partly_refused_links_do_not_create_a_copy(self):
        a, b, c = self.seed()
        document = self.export()
        notes = {n["id"]: n for n in document["notes"]}
        notes[b]["text"] = notes[c]["text"] = SECRET
        self.write(document)
        self.use(FakeGitHub(), "target")
        self.github.files = {store.INDEX: store.dump(dict(format=2)), store.entry_path(b): store.dump(notes[b])}
        self.github.commits += 1
        self.assertEqual(self.counts(self.load()), [1, 1, 0, 1])
        self.assertEqual([e["target"] for e in store.load().entries[a]["links"]], [b])
        self.assertEqual(self.counts(self.load()), [0, 2, 0, 1])

    def test_secret_in_history_action(self):
        key = self.seed()[0]
        document = self.export()
        next(n for n in document["notes"] if n["id"] == key)["history"][0]["action"] = "ghp_" + "abcd" * 9
        self.write(document)
        self.assertRegex(self.load(apply=False)["refused"][0]["reason"], "provider token")

    def test_id_taken_between_batches(self):
        first, last = (dict(store.new_entry(t, "p"), id=i * 32) for t, i in (("first", "1"), ("last", "2")))
        first["links"] = [dict(target=last["id"], type="follows")]
        store.mutate(lambda _: (None, {n["id"]: n for n in (first, last)}))
        self.export()
        self.use(FakeGitHub(), "target")
        real, calls, other = store.mutate, [], dict(store.new_entry("theirs", "p"), id=last["id"])

        def mutate(change, message, **way):
            calls.append(message)
            if len(calls) == 2:
                real(lambda _: (None, {other["id"]: other}))
            return real(change, message, **way)
        with patch.object(portability, "BATCH_NOTES", 1), patch.object(store, "mutate", mutate):
            self.assertEqual(self.load()["imported"], 2)
        found = store.load().entries
        self.assertEqual(found[last["id"]], other)
        self.assertEqual(found[found[first["id"]]["links"][0]["target"]]["text"], "last")
        self.assertEqual(self.counts(self.load()), [0, 2, 0, 0])

    def test_too_large_notes_are_refused(self):
        brain.save_memory("ok")
        document = self.export()
        document["notes"].append(dict(store.new_entry("x" * 100_001, "p")))
        self.write(document)
        self.assertEqual(self.counts(self.load()), [0, 1, 0, 1])

    def test_unusable_files(self):
        a, *_ = self.seed()
        good = self.export()
        self.use(FakeGitHub(), "target")

        def note(**fields):
            return lambda d: next(n for n in d["notes"] if n["id"] == a).update(fields)

        def past(**fields):
            return lambda d: next(n for n in d["notes"] if n["id"] == a)["history"][0]["before"].update(fields)

        deep = json.loads("[" * 900 + "]" * 900)
        cases = [("unknown version", lambda d: d.update(version=2)), ("not a second", lambda d: d.update(format="x")),
                 ("repeated id", lambda d: d["notes"].append(d["notes"][0])),
                 ("itself", note(links=[dict(target=a, type="follows")])),
                 ("unknown field", note(extra=1)), ("unknown field", note(extra=deep[0][0])),
                 ("unknown field", past(history=[])), ("invalid text", past(text=None)),
                 ("invalid history", note(history=[dict(action="Bad 1", at="2026-01-01", before={})])),
                 ("invalid valid_until", note(valid_from="2026-01-02", valid_until="2026-01-01"))]
        cases += [("repeated id", note(id=v)) for v in ("../../x", "A" * 32, 5, None)]
        cases += [(f"invalid {k}", note(**{k: v})) for k, values in dict(
            text=(" ", 5, "\ud800"), project=("", None), revision=(0, True, "1", 1.5), tags=("x", ["#x"], [5], ["x"] * 2),
            status=("gone", None, []), created_at=("soon", None, 5), deleted_at=(None,), source=("",),
            due=("2026-06", "2026-02-30", 5), task=("later",), links=({}, [5], [dict(target=a)],
                                                                   [dict(target=[], type="follows")]),
            history=(None, [5])).items() for v in values]
        for message, change in cases:
            document = copy.deepcopy(good)
            change(document)
            with self.subTest(message):
                self.write(document)
                if message in ("unknown version", "not a second"):
                    with self.assertRaisesRegex(ValueError, message):
                        self.load(apply=False)
                    continue
                report = self.load(apply=False)
                self.assertRegex(report["refused"][0]["reason"], message)
                self.assertGreaterEqual(len(report["new"]), 1)
        for message, change in (("checksum", lambda d: d["notes"][0].update(text="changed")),
                                ("checksum", lambda d: d.update(sha256=None)),
                                ("count", lambda d: d["notes"].pop()), ("count", lambda d: d.update(notes={}))):
            document = copy.deepcopy(good)
            change(document)
            self.write(document, seal=False)
            with self.assertRaisesRegex(ValueError, message):
                self.load()
        for text in ("{", "[" * 100_000):
            self.file.write_text(text)
            with self.assertRaisesRegex(ValueError, "JSON"):
                self.load()
        self.assertEqual(self.github.commits, 0)

    def test_change_during_import(self):
        a, *_ = self.seed()
        self.export()
        self.use(FakeGitHub(), "target")
        row = dict(store.new_entry("theirs", "p"), id=a)
        self.github.before_commit = lambda: store.mutate(lambda _: (None, {a: row}))
        report = self.load()
        self.assertEqual(self.counts(report), [2, 0, 1, 0])
        self.assertEqual(store.load().entries[a], row)
        self.assertEqual(len(store.load().entries), 4)

    def test_edit_between_batches_is_kept(self):
        self.seed()
        self.export()
        self.use(FakeGitHub(), "target")
        first = json.loads(self.file.read_text("utf-8"))["notes"][0]["id"]
        real, calls = store.mutate, []

        def mutate(change, message, **way):
            calls.append(message)
            if len(calls) == 2:
                real(lambda s: (None, {first: store.revise(s.entries[first], "update", text="newer")}))
            return real(change, message, **way)
        with patch.object(portability, "BATCH_NOTES", 1), patch.object(store, "mutate", mutate):
            self.load()
        self.assertEqual(len(store.load().entries), 3)
        self.assertEqual(store.load().entries[first]["text"], "newer")

    def test_interrupted_large_import_can_be_finished(self):
        ids = [f"{i:032x}" for i in range(450)]
        rows = {k: dict(store.new_entry(f"note {k} " + "가" * 5_000, "p"), id=k,
                        links=[dict(target=ids[i - 1], type="follows")]) for i, k in enumerate(ids)}
        store.mutate(lambda _: (None, rows))
        source = self.export()
        self.use(FakeGitHub(), "target")
        real, sizes = self.github.api, []

        def api(path, payload=None):
            if payload and payload["query"].startswith("mutation"):
                sizes.append(len(json.dumps(payload)))
                if len(sizes) == 3:
                    raise RuntimeError("Connection lost.")
            return real(path, payload)
        with patch.object(store, "api", api):
            with self.assertRaisesRegex(RuntimeError, "again to finish"):
                self.load()
            partial = len(store.load().entries)
            self.assertTrue(0 < partial < 450)
            self.assertEqual(self.load()["imported"], 450 - partial)
        self.assertLess(max(sizes), portability.BATCH_BYTES * 1.4)
        self.assertEqual(self.export("again.json"), source)


class BackupTest(PortabilityTest):
    def test_released_file_still_imports(self):
        self.file.write_text(RELEASED, "utf-8")
        self.assertEqual(self.load()["imported"], 1)
        self.assertEqual(store.load().entries["1" * 32]["text"], "second\u2028둘째")

    def test_jsonl_round_trip(self):
        a, *_ = self.seed()
        brain.update(a, "line\u2028and\u0085more\r\nlast")
        source = self.export()
        result = portability.export_notes(self.folder / "notes.jsonl")
        lines = (self.folder / "notes.jsonl").read_text("utf-8").split("\n")
        self.assertEqual((len(lines), result["sha256"]), (5, source["sha256"]))
        self.use(FakeGitHub(), "target")
        self.file = (self.folder / "notes.jsonl").rename(self.folder / "renamed")
        self.assertEqual(self.load()["imported"], 3)
        self.assertEqual(self.export("again.json"), source)
        self.file.write_text("\ufeff" + self.file.read_text("utf-8") + "\n  \n", "utf-8")
        self.assertEqual(self.counts(self.load()), [0, 3, 0, 0])

    def test_timestamps_cannot_carry_other_digits(self):
        self.seed()
        document = self.export()
        note = next(n for n in document["notes"] if n["history"])
        note["history"][0]["at"] = "2026-01-01T00:00:00.4111111111111111+00:00"
        self.write(document)
        self.use(FakeGitHub(), "target")
        self.assertRegex(self.load(apply=False)["refused"][0]["reason"], "history")

    def test_damaged_jsonl_writes_nothing(self):
        self.seed()
        portability.export_notes(self.folder / "notes.jsonl")
        text = (self.folder / "notes.jsonl").read_text("utf-8")
        lines = text.splitlines(keepends=True)
        self.use(FakeGitHub(), "target")
        for message, damaged in (("JSON", text[:-20]), ("count", "".join(lines[:-1])), ("count", lines[0]),
                                 ("checksum", text.replace("two", "2wo"))):
            self.file.write_text(damaged, "utf-8")
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                self.load()
        self.assertEqual(self.github.commits, 0)

    def test_repository_that_is_not_private(self):
        self.seed()
        self.export()
        self.github.visibility = "PUBLIC"
        commits = self.github.commits
        for call in (lambda: portability.export_notes(self.folder / "public.json"), self.load,
                     lambda: portability.rollback_import(self.file, True)):
            with self.assertRaisesRegex(ValueError, "private"):
                call()
        self.assertEqual((self.github.commits, (self.folder / "public.json").exists()), (commits, False))

    def test_progress(self):
        self.seed()
        self.export()
        self.use(FakeGitHub(), "target")
        seen = []
        with patch.object(portability, "BATCH_NOTES", 2):
            portability.import_notes(self.file, True, lambda *step: seen.append(step))
        self.assertEqual(seen, [(2, 3), (3, 3)])


class RollbackTest(PortabilityTest):
    def test_an_import_from_before_names_were_composed_can_be_rolled_back(self):
        # The code at d47b539 wrote this data for a project with a decomposed name.
        old = json.loads(Path(__file__).with_name("test_main_decomposed.json").read_text("utf-8"))
        self.file.write_text(json.dumps(old["export"]), "utf-8")
        for again in (False, True):
            with self.subTest(imported_again=again):
                self.github.files = dict(old["after_import"])
                self.github.commits += 1
                if again:
                    # A later import has a record of its own, which must not hide the first one.
                    record = portability.receipt_path(portability.read(self.file)[0])
                    self.github.files[record] = store.dump(dict(added={}))
                self.assertEqual(len(portability.rollback_import(self.file)["remove"]), 1)
                self.assertEqual(portability.rollback_import(self.file, True)["removed"], 1)
                self.assertEqual(brain.list_recent(), [])
                self.assertEqual(portability.rollback_import(self.file, True)["removed"], 0)
        self.github.files = dict(old["after_import"])
        self.github.commits += 1
        brain.append("1" * 32, "edited since")
        self.assertEqual(len(portability.rollback_import(self.file, True)["kept"]), 1)

    def prepare(self):
        """Export three notes into a repository that already has one of them."""
        a, b, c = self.seed()
        brain.unlink(a, b)
        brain.unlink(b, a)
        document = self.export()
        self.use(FakeGitHub(), "target")
        row = next(n for n in document["notes"] if n["id"] == c)
        store.mutate(lambda _: (None, {c: row}))
        # a links to c.
        return a, b, c

    def undo(self, apply=True):
        return portability.rollback_import(self.file, apply)

    def live(self):
        return {k for k, r in store.load().entries.items() if not r.get("deleted_at")}

    def test_only_added_notes_go_to_the_trash(self):
        a, b, c = self.prepare()
        self.load()
        mine = brain.remember("written after the import")["id"]
        commits = self.github.commits
        self.assertEqual({r["id"] for r in self.undo(apply=False)["remove"]}, {a, b})
        self.assertEqual(self.github.commits, commits)
        with patch.object(portability, "BATCH_NOTES", 1):
            self.assertEqual(self.undo()["removed"], 2)
        self.assertEqual(self.live(), {mine})
        self.assertEqual(set(store.load().entries), {a, b, c, mine})
        brain.undo(a)
        self.assertEqual(self.undo()["removed"], 0)
        self.assertEqual(self.live(), {mine, a})

    def test_only_the_recorded_import_can_be_rolled_back(self):
        mine = brain.remember("already there")["id"]
        document = self.export()
        self.use(FakeGitHub(), "target")
        row = document["notes"][0]
        store.mutate(lambda _: (None, {mine: row}))
        self.seed()
        document["notes"].append(dict(store.new_entry("imported", "p")))
        self.write(document)
        self.load()
        brain.remember("written later")
        commits = self.github.commits
        self.export("later.json")
        with self.assertRaisesRegex(ValueError, "no record"):
            portability.rollback_import(self.folder / "later.json", True)
        self.assertEqual(self.github.commits, commits)
        self.assertEqual(self.undo()["removed"], 1)
        self.assertEqual(store.load().entries[mine], row)

    def test_one_import_of_a_file_goes_back_alone(self):
        a, b, c = self.prepare()
        there = store.load().entries[c]
        with patch.object(portability, "BATCH_NOTES", 1):
            portability.import_notes(self.file, True, run="one")
        brain.forget(a)
        portability.import_notes(self.file, True, run="two")
        copy = next(iter(self.live() - {b}))
        back = lambda run, apply=True: portability.rollback_import(self.file, apply, run=run)
        self.assertEqual([r["id"] for r in back("one", False)["remove"]], [b])
        with patch.object(portability, "BATCH_NOTES", 1):
            self.assertEqual((back("two")["removed"], self.live()), (1, {b}))
        with self.assertRaisesRegex(ValueError, "taken back already"):
            back("two")
        self.assertEqual((back("one")["removed"], self.live(), store.load().entries[c]), (1, set(), there))
        self.assertIn(copy, store.load().entries)

    def test_what_somebody_used_since_the_import_stays(self):
        keys = [brain.remember(t, "p")["id"] for t in ("one", "two", "three", "four", "five")]
        self.export()
        self.use(FakeGitHub(), "target")
        portability.import_notes(self.file, True, run="one")
        brain.append(keys[0], "more")
        brain.link(brain.remember("mine", "p")["id"], keys[1], "relates_to")
        brain.set_status(keys[2], "canonical")
        found = brain.digest("p")
        brain.save_digest("p", "a summary", found["start"], found["end"], [brain.Source(id=keys[3], revision=1)])
        done = portability.rollback_import(self.file, True, run="one")
        self.assertEqual((done["removed"], {k["id"]: k["reason"] for k in done["kept"]}), (1, {
            keys[0]: "changed since the import", keys[1]: "another note links to it", keys[2]: "changed since the import", keys[3]: "another note links to it"}))
        self.assertEqual([k["id"] for k in done["kept"]][2:], sorted((keys[1], keys[3])))
        self.assertTrue(store.load().entries[keys[4]]["deleted_at"])

    def test_the_runs_in_a_record_are_few_and_never_guessed(self):
        self.prepare()
        portability.import_notes(self.file, True, run="one")
        record = next(p for p in self.github.files if p.startswith("imports/"))
        whole = json.loads(self.github.files[record])
        self.assertEqual({i for r in whole["runs"] for i in r["ids"]}, set(whole["added"]))
        text = None
        for n in range(portability.RUNS_KEPT + 5):
            text = portability.new_record(json.loads(text) if text else dict(added={}, runs=[]), {f"{n:032x}": "x"}, run=str(n))
        many = json.loads(text)
        self.assertEqual((len(many["added"]), [r["run"] for r in many["runs"]]), (portability.RUNS_KEPT + 5, [str(n) for n in range(5, portability.RUNS_KEPT + 5)]))
        # As a version that does not know the runs writes it, or damaged.
        live = self.live()
        for runs in ({}, dict(runs=None), dict(runs=[dict(run="one")]), dict(runs=[dict(run="one", ids=[1])])):
            self.github.files[record] = store.dump(dict(added=whole["added"], **runs))
            self.github.commits += 1
            with self.subTest(runs), self.assertRaisesRegex(ValueError, "no longer says which notes it added"):
                portability.rollback_import(self.file, True, run="one")
            self.assertEqual(self.live(), live)
        # An ID in the runs alone was never added by an import.
        mine = brain.remember("mine")["id"]
        self.github.files[record] = store.dump(dict(added=whole["added"], runs=[dict(run="one", ids=[mine])]))
        self.github.commits += 1
        self.assertEqual(portability.rollback_import(self.file, True, run="one")["removed"], 0)
        self.assertEqual(self.undo()["removed"], 2)

    def test_without_a_record_nothing_is_touched(self):
        self.seed()
        self.export()
        commits = self.github.commits
        # The file came from this repository, so every note matches but none was imported.
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, "no record"):
                self.undo()
            self.load()
        self.assertEqual(self.github.commits, commits)

    def test_edited_and_linked_notes_are_kept(self):
        a, b, c = self.prepare()
        self.load()
        mine = brain.remember("mine")["id"]
        brain.link(mine, b)
        brain.update(a, "edited")
        report = self.undo()
        self.assertEqual((report["removed"], {r["id"] for r in report["kept"]}), (0, {a, b}))
        self.assertEqual(self.live(), {a, b, mine})

    def test_interrupted_and_resumed_import(self):
        a, b, c = self.prepare()
        real, calls = store.mutate, []

        def mutate(change, message, **way):
            calls.append(message)
            if len(calls) == 2:
                raise RuntimeError("Connection lost.")
            return real(change, message, **way)
        with patch.object(portability, "BATCH_NOTES", 1), patch.object(store, "mutate", mutate), \
                self.assertRaisesRegex(RuntimeError, "roll it back"):
            self.load()
        self.assertEqual(len(self.undo(apply=False)["remove"]), 1)
        self.assertEqual(self.load()["imported"], 1)
        self.assertEqual(self.undo()["removed"], 2)
        self.assertEqual(self.live(), set())

    def stopped(self, apply=None, between=None):
        """Import one note for each commit, and lose the connection after the first. between: what another device does then."""
        real, calls = store.mutate, []

        def mutate(change, message, **way):
            calls.append(message)
            if len(calls) == 2:
                raise RuntimeError("Connection lost.")
            return real(change, message, **way)
        with patch.object(portability, "BATCH_NOTES", 1), patch.object(store, "mutate", mutate), self.assertRaisesRegex(RuntimeError, "again to finish"):
            (apply or self.load)()
        if between:
            store.mutate(lambda _: (None, {between["id"]: between}))

    def pair(self, **extra):
        """A file with two notes, of which the first points to the second, and a target repository."""
        first, last = (dict(store.new_entry(t, "p"), id=i * 32, **extra) for t, i in (("first", "1"), ("last", "2")))
        first["links"] = [dict(target="2" * 32, type="follows")]
        self.write(dict(format=portability.KIND, version=portability.VERSION, notes=[first, last]))
        self.use(FakeGitHub(), "target")
        return first, last, dict(store.new_entry("theirs", "p"), id="2" * 32)

    def links(self, key="1" * 32):
        rows = store.load().entries
        return [rows[e["target"]]["text"] if e["target"] in rows else None for e in rows[key]["links"]]

    def test_an_id_taken_after_a_stop_never_gets_a_link(self):
        for resumes in (1, 3):
            with self.subTest(resumes=resumes):
                first, last, other = self.pair()
                self.stopped(between=other)
                # Also if the import is never finished.
                self.assertEqual(self.links(), [])
                self.assertIn(portability.WAITING, self.github.files)
                preview = self.load(apply=False)
                copy = preview["conflicting"][0]["new_id"]
                self.assertEqual(preview["remapped_links"], [dict(id=first["id"], target=last["id"], new_target=copy)])
                for _ in range(resumes):
                    with patch.object(portability, "BATCH_NOTES", 1):
                        self.load()
                found = store.load().entries
                self.assertEqual((self.links(), len(found), found[last["id"]]), (["last"], 3, other))
                self.assertNotIn(portability.WAITING, self.github.files)
                commits = self.github.commits
                self.assertNotIn("remapped_links", self.load())
                self.assertEqual(self.github.commits, commits)
                self.assertEqual((self.undo()["removed"], self.live()), (2, {last["id"]}))

    def test_a_link_waits_through_a_second_stop_and_a_rollback(self):
        first, last, other = self.pair()
        self.stopped(between=other)
        self.stopped()
        self.assertEqual(self.links(), [])
        self.load()
        self.assertEqual(self.links(), ["last"])
        first, last, other = self.pair()
        self.stopped(between=other)
        self.assertEqual((self.undo()["removed"], self.live()), (1, {last["id"]}))
        self.load()
        self.load()
        live = {k: [store.load().entries[e["target"]]["text"] for e in store.load().entries[k]["links"]] for k in self.live()}
        self.assertEqual(sorted(live.values()), [[], [], ["last"]])
        self.assertEqual(live[last["id"]], [])

    def test_a_digest_never_comes_before_its_sources(self):
        first, last, _ = self.pair()
        first["links"][0]["type"] = "drawn_from"
        self.write(dict(format=portability.KIND, version=portability.VERSION, notes=[first, last]))
        self.stopped()
        self.assertEqual(list(store.load().entries), [last["id"]])
        self.load()
        self.assertEqual(self.links(), ["last"])

    def test_a_damaged_list_of_waiting_links_stops_the_import(self):
        self.pair()
        self.stopped()
        for text in ("[]", "{", '{"a": {}}', '{"a": {"record": "x", "revision": 1, "links": [{"target": "x", "type": "follows"}]}}'):
            self.github.files[portability.WAITING] = text
            self.github.commits += 1
            with self.subTest(text), self.assertRaisesRegex(ValueError, "waiting links"):
                self.load()
        self.assertEqual(len(self.live()), 1)
        # Deleted, as the message allows. The link is lost, but no note comes twice.
        del self.github.files[portability.WAITING]
        self.github.commits += 1
        self.load()
        self.load()
        self.assertEqual((len(self.live()), self.links()), (2, []))

    def test_an_edit_during_the_stop_stays(self):
        first, last, other = self.pair()
        self.stopped(between=other)
        brain.append(first["id"], "my words")
        # My own link to the note of the other device is no link of the import.
        brain.link(first["id"], last["id"], "relates_to")
        self.load()
        row = store.load().entries[first["id"]]
        self.assertIn("my words", row["text"])
        self.assertEqual({(e["type"], store.load().entries[e["target"]]["text"]) for e in row["links"]}, {("follows", "last"), ("relates_to", "theirs")})
        self.assertNotIn(first["id"], [r["id"] for r in self.undo(apply=False)["remove"]])

    def test_a_link_that_an_older_version_left_is_repaired(self):
        for edited in (False, True):
            with self.subTest(edited=edited):
                first, last, other = self.pair()
                receipt = portability.receipt_path(portability.read(self.file)[0])
                store.mutate(lambda _: (None, {first["id"]: first}, {receipt: portability.new_record(None, {first["id"]: portability.fingerprint(first)})}))
                store.mutate(lambda _: (None, {last["id"]: other}))
                if edited:
                    brain.append(first["id"], "my words")
                self.assertEqual(len(self.load(apply=False)["remapped_links"]), 1)
                self.load()
                self.assertEqual(self.links(), ["last"])
                self.assertNotIn(portability.WAITING, self.github.files)
                # What I link myself after that stays.
                brain.unlink(first["id"], portability.states(store.load().entries[first["id"]])[0]["links"][0]["target"])
                brain.link(first["id"], last["id"], "follows")
                self.load()
                self.assertEqual(self.links(), ["theirs"])

    def test_copies_and_refused_links(self):
        a, b, c = self.seed()
        document = self.export()
        next(n for n in document["notes"] if n["id"] == c)["text"] = SECRET
        self.write(document)
        self.use(FakeGitHub(), "target")
        mine = dict(store.new_entry("someone else's", "p"), id=b)
        store.mutate(lambda _: (None, {b: mine}))
        self.assertEqual(self.counts(self.load()), [1, 0, 1, 1])
        self.assertEqual(self.undo()["removed"], 2)
        self.assertEqual(self.live(), {b})
        self.assertEqual(store.load().entries[b], mine)


class CircleTest(PortabilityTest):
    def tasks(self, *edges, here=(), **extra):
        """Write a file with tasks that wait for each other, such as "ab" for a that waits for b, into an empty repository. here: tasks that are there."""
        self.use(FakeGitHub(), "target")
        rows = {n: dict(store.new_entry(f"task {n}", "p"), id=f"{ord(n):032x}", task="todo", **extra.get(n, {})) for n in sorted({*"".join(edges)})}
        for a, b in edges:
            rows[a]["links"].append(dict(target=rows[b]["id"], type="depends_on"))
        if here:
            store.mutate(lambda _: (None, {rows[n]["id"]: rows[n] for n in here}))
        self.write(dict(format=portability.KIND, version=portability.VERSION, notes=[r for n, r in rows.items() if n not in here]))
        return {n: r["id"] for n, r in rows.items()}

    def bring(self, *left, apply=True):
        return portability.import_notes(self.file, apply, leave_out=left)

    def edges(self):
        return {(r["text"][-1], store.load().entries[e["target"]]["text"][-1]) for r in store.load().entries.values() for e in r["links"] if not r.get("deleted_at")}

    def test_a_loop_is_named_and_not_written_without_a_choice(self):
        for loop, rest in ((("ab", "ba"), "c"), (("ab", "bc", "ca"), "d")):
            with self.subTest(loop):
                keys = self.tasks(*loop, rest + "a")
                preview, commits = self.bring(apply=False), self.github.commits
                self.assertEqual({(r["id"], r["target"], r["can_leave_out"]) for r in preview["circular_links"]}, {(keys[a], keys[b], True) for a, b in loop})
                self.assertEqual(set(preview["dependency_cycles"]), {keys[a] for a, _ in loop})
                # Nobody said yes: nothing was written.
                self.assertEqual(self.github.commits, commits)
                for _ in range(2):
                    self.bring()
                    self.assertEqual({r["text"] for r in store.load().entries.values()}, {"task " + rest})
                left = f"{keys[loop[0][0]]}:{keys[loop[0][1]]}"
                self.assertEqual(self.bring(left, apply=False).get("circular_links"), None)
                self.bring(left)
                # The link of the task that was there before comes with the tasks.
                self.assertEqual(self.edges(), {tuple(e) for e in (*loop[1:], rest + "a")})
                commits = self.github.commits
                for again in ((), (left,)):
                    self.assertEqual(self.bring(*again)["new"] + self.bring(*again)["conflicting"], [])
                self.assertEqual(self.github.commits, commits)

    def test_a_task_that_waits_for_itself_is_refused(self):
        keys = self.tasks("aa", "ba")
        report = self.bring()
        self.assertEqual([(r["id"], r["reason"]) for r in report["refused"]], [(keys["a"], "invalid links, one points to itself")])
        self.assertEqual((list(store.load().entries), self.edges()), ([keys["b"]], set()))

    def test_a_circle_through_a_task_that_is_here(self):
        keys = self.tasks("ab", "bc", "ca", "cd", "dc", here="c")
        there = store.load().entries[keys["c"]]
        found = {(r["id"], r["target"]): r["can_leave_out"] for r in self.bring(apply=False)["circular_links"]}
        self.assertEqual(found[keys["c"], keys["a"]], False)
        with self.assertRaisesRegex(ValueError, "no such prerequisite"):
            self.bring(f"{keys['c']}:{keys['a']}")
        self.bring(f"{keys['b']}:{keys['c']}", f"{keys['d']}:{keys['c']}")
        self.assertEqual((self.edges(), store.load().entries[keys["c"]]), ({("a", "b"), ("c", "a"), ("c", "d")}, there))
        mine = brain.remember("mine", "p", task=True)["id"]
        brain.link(mine, keys["c"], "depends_on")
        portability.rollback_import(self.file, True)
        rows = store.load().entries
        self.assertEqual((rows[keys["c"]], [e["target"] for e in rows[mine]["links"]]), (there, [keys["c"]]))

    def test_a_restore_keeps_a_task_whose_circle_went_to_the_trash(self):
        keys = self.tasks("ab", "ba", b=dict(deleted_at=store.now()))
        report = self.bring()
        self.assertEqual((report["refused"], len(report["new"]), set(store.load().entries)), ([], 2, set(keys.values())))
        self.assertFalse({"circular_links", "dependency_cycles", "circle_kept"} & set(report))

    def test_a_circle_that_nobody_can_open_here_is_restored(self):
        keys = self.tasks("ab", "ba", "cd", "dc", a=dict(project="closed"), b=dict(project="closed"))
        with patch.object(portability.organize, "left_out", return_value={"closed"}), patch.object(portability, "BATCH_NOTES", 1):
            report = self.bring()
        self.assertEqual(self.edges(), {("a", "b"), ("b", "a")})
        self.assertEqual(report["circle_kept"], portability.CIRCLE_KEPT)
        # The other circle has links to choose from, so it waits for the person.
        self.assertEqual(set(report["dependency_cycles"]), {keys["c"], keys["d"]})
        self.assertNotIn(keys["a"], json.dumps(report["circular_links"]))

    def test_a_choice_ends_with_a_rollback(self):
        keys = self.tasks("ab", "ba")
        first, other = f"{keys['a']}:{keys['b']}", f"{keys['b']}:{keys['a']}"
        self.bring(first)
        self.assertEqual(self.edges(), {("b", "a")})
        portability.rollback_import(self.file, True)
        self.assertEqual(len(self.bring(apply=False)["circular_links"]), 2)
        self.bring(other)
        self.assertEqual(self.edges(), {("a", "b")})

    def test_edits_meanwhile_are_seen(self):
        keys = self.tasks("ab", "bc", here="c")
        real, calls = store.mutate, []

        def mutate(change, message, *reason, **way):
            calls.append(message)
            if len(calls) == 2:
                # a is there, b is not. This link closes a circle.
                brain.link(keys["c"], keys["a"], "depends_on")
            return real(change, message, *reason, **way)
        with patch.object(portability, "BATCH_NOTES", 1), patch.object(portability.store, "mutate", mutate):
            report = self.bring()
        self.assertEqual((self.edges(), report["dependency_cycles"]), ({("c", "a")}, [keys["b"]]))
        self.assertEqual([r["id"] for r in report["new"]], [keys["a"]])
        # The circle that the preview showed was opened by somebody else.
        keys = self.tasks("ab", "ba", here="b")
        left = f"{keys['a']}:{keys['b']}"
        self.assertNotIn("circular_links", self.bring(left, apply=False))
        store.mutate(lambda s: (None, {keys["b"]: store.revise(s.entries[keys["b"]], "unlink", links=[])}))
        with self.assertRaisesRegex(ValueError, "not in a circle any more"):
            self.bring(left)
        self.assertEqual(len(store.load().entries), 1)

    def test_a_hidden_task_in_a_circle_is_never_named(self):
        keys = self.tasks("ab", "bc", "ca", here="c", c=dict(project="closed"))
        with patch.object(portability.organize, "left_out", return_value={"closed"}):
            report = self.bring()
        self.assertEqual({(r["id"], r["target"]) for r in report["circular_links"]}, {(keys["a"], keys["b"])})
        self.assertTrue(report["some_unavailable"])
        self.assertNotIn(keys["c"], json.dumps(report))
        self.assertNotIn("task c", json.dumps(report))
        self.assertEqual(list(store.load().entries), [keys["c"]])


class CommandLineTest(PortabilityTest):
    def run_cli(self, *arguments, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                patch.object(cli.sys, "stdin", io.StringIO(stdin)):
            try:
                code = cli.main(arguments)
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    def ok(self, *arguments, **options):
        code, out, err = self.run_cli(*arguments, "--json", **options)
        self.assertEqual((code, err), (0, ""))
        return json.loads(out)

    def test_every_tool(self):
        a = self.ok("remember", "-", "--tags", "x", "--tags", "y", "--task", stdin="100% 하나\n")["id"]
        b = self.ok("save_memory", "[1]", "--project", "p")["id"]
        self.assertEqual(self.ok("get", a)["tags"], ["x", "y"])
        self.assertEqual(self.ok("get", b)["text"], "[1]")
        self.assertNotIn("tags", self.ok("update", b, "--tags", ""))
        calls = dict(search_memories=["--limit", "5"], update_memory=[b, "two", "p", "[1]", "p"],
                     append=[a, "more"], update=[a, "--content", "-"], set_status=[a, "canonical"],
                     recall=["100%", "--topK", "3"], list_recent=["--no-in_trash"], history=[a], list_projects=[],
                     link=[a, b, "--type", "follows"], unlink=[a, b, "--type", "follows"], connections=[a],
                     brief=[], resolve=[a, "done"], move_task=[a, "todo"], get_prompt_capsule=["core"],
                     undo=[a, "--to_revision", "1"], forget=[a], delete_memory=[b])
        for name, arguments in calls.items():
            with self.subTest(name):
                self.ok(name, *arguments, stdin="replaced")
        tools = {t.name for t in brain.server._tool_manager.list_tools()}
        self.assertLessEqual(set(calls) | {"remember", "save_memory", "get"}, tools)
        for name in tools:
            code, out, _ = self.run_cli(name, "--help")
            self.assertEqual((code, name in out), (0, True))

    def test_new_tools_appear(self):
        def shout(text: str, times: int = 1, options: dict | None = None) -> dict:
            """Repeat 100% of a text."""
            return dict(text=text * times, options=options)
        brain.server.add_tool(shout)
        self.addCleanup(brain.server._tool_manager._tools.pop, "shout")
        self.assertEqual(self.ok("shout", "a", "--times", "2", "--options", '{"b": 1}'),
                         dict(text="aa", options=dict(b=1)))
        self.assertIn("100% of a text", self.run_cli("--help")[1])

    def test_readable_output(self):
        key = brain.remember("first\nsecond \x1b[31mred", tags=["x"])["id"]
        code, out, _ = self.run_cli("list_recent")
        self.assertEqual(code, 0)
        self.assertIn("text: first\n  second [31mred\ntags: x\n", out)
        self.assertEqual(self.run_cli("delete_memory", key), (0, "yes\n", ""))
        self.assertEqual(self.run_cli("list_recent"), (0, "none\n", ""))

    def test_errors(self):
        for arguments, code in ((["get", "missing"], 1), (["save_memory", SECRET], 1), (["save_memory", "-"], 1),
                                (["export", "-"], 1), (["import", "-"], 1), (["save_memory", "x", SECRET], 2),
                                (["list_recent", "--n", SECRET], 2), (["get", "x", "--json=" + SECRET], 2),
                                ([SECRET], 2), (["set_status", "x", SECRET], 2),
                                (["link", "-", "-"], 1), (["import", str(self.folder / "none")], 1),
                                (["export", str(self.folder / "none" / "x")], 1), (["list_recent", "--n", "0"], 1),
                                (["list_recent", "--n", "x"], 2), (["set_status", "x", "bad"], 2), (["nope"], 2), ([], 2)):
            with self.subTest(arguments):
                found, out, err = self.run_cli(*arguments)
                self.assertEqual((found, out), (code, ""))
                self.assertIn("error: ", err)
                self.assertNotIn("hunter", err)
                self.assertNotIn("Traceback", err)

    def test_refused_notes_change_the_exit_code(self):
        self.seed()
        document = self.export()
        document["notes"][0]["text"] = SECRET
        self.write(document)
        self.use(FakeGitHub(), "target")
        for extra in ([], ["--apply"]):
            code, out, err = self.run_cli("import", str(self.file), "--json", *extra)
            self.assertEqual((code, len(json.loads(out)["refused"]), err), (3, 1, ""))
        self.assertEqual(len(store.load().entries), 2)

    def test_tasks_in_a_circle_change_the_exit_code(self):
        keys = CircleTest.tasks(self, "ab", "ba")
        code, out, _ = self.run_cli("import", str(self.file), "--apply", "--json")
        self.assertEqual((code, len(json.loads(out)["circular_links"]), store.load().entries), (3, 2, {}))
        self.assertIn("--leave-out ID:TARGET", json.loads(out)["how_to_import_the_circle"])
        code, _, _ = self.run_cli("import", str(self.file), "--leave-out", f"{keys['a']}:{keys['b']}", "--apply")
        self.assertEqual((code, len(store.load().entries)), (0, 2))
        code, _, err = self.run_cli("import", str(self.file), "--leave-out", "a")
        self.assertEqual(code, 1)
        self.assertIn("ID:TARGET", err)

    def test_model_download_can_finish(self):
        thread = Mock()
        thread.is_alive.side_effect = lambda: not thread.join.called
        with patch.dict(brain._download, thread=thread):
            code, out, err = self.run_cli("recall", "x", "--json")
        self.assertEqual((code, json.loads(out)["results"]), (0, []))
        self.assertIn("Downloading", err)
        thread.join.assert_called_once()

    def test_repository_without_access(self):
        self.seed()
        self.ok("export", str(self.file))
        cached = store.cache_path("user/notes").read_bytes()
        files, commits = dict(self.github.files), self.github.commits
        target = str(self.folder / "other.json")
        for kind, path, message in (("NOT_FOUND", ["repository"], "Repository not found"),
                                    ("FORBIDDEN", ["repository"], "GitHub request failed")):
            body = json.dumps(dict(data=dict(repository=None), errors=[dict(type=kind, path=path)])).encode()
            gh = subprocess.CompletedProcess([], 1, body, b"gh: refused")
            for arguments in (["export", target], ["import", str(self.file)], ["import", str(self.file), "--apply"],
                              ["rollback", str(self.file)], ["rollback", str(self.file), "--apply"]):
                with self.subTest(kind=kind, arguments=arguments), patch.object(store, "api", REAL_API), \
                        patch.object(store.subprocess, "run", return_value=gh) as run:
                    code, out, err = self.run_cli(*arguments)
                    self.assertEqual((code, out), (1, ""))
                    self.assertIn(f"error: {message}", err)
                    self.assertNotIn("Traceback", err)
                    self.assertNotIn("하나", err)
                    # The access check is the only request, so nothing is read or written after it.
                    self.assertEqual(run.call_count, 1)
        self.assertEqual((self.github.files, self.github.commits), (files, commits))
        self.assertEqual(store.cache_path("user/notes").read_bytes(), cached)
        self.assertEqual([p.name for p in self.folder.iterdir()], ["notes.json"])

    def test_export_and_import(self):
        self.seed()
        self.assertEqual(self.ok("export", str(self.file))["count"], 3)
        self.assertEqual(self.run_cli("export", str(self.file))[0], 1)
        self.ok("export", str(self.file), "--overwrite")
        self.use(FakeGitHub(), "target")
        code, out, _ = self.run_cli("import", str(self.file))
        self.assertEqual((code, self.github.commits), (0, 0))
        self.assertIn("3 new, 0 identical, 0 conflicting, 0 refused", out)
        self.assertEqual(self.ok("import", str(self.file), "--apply")["imported"], 3)


if __name__ == "__main__":
    unittest.main()
