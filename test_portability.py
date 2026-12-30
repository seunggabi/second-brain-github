import contextlib
import copy
import hashlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import brain
import cli
import portability
import store
from test_brain import FakeGitHub, RepositoryTest

SECRET = "DB_PASSWORD=hunter"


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
            self.assertEqual({r["id"] for r in report["refused"]}, {b, c})
            self.assertEqual(report["removed_links"], 2)
            self.assertNotIn("hunter", json.dumps(report))
        self.assertNotIn("hunter", json.dumps(self.github.files))
        self.assertEqual(store.load().entries[a]["links"], [])
        self.assertEqual(self.counts(self.load()), [0, 1, 0, 2])
        self.export("again.json")
        self.file = self.folder / "again.json"
        self.assertEqual(self.counts(self.load()), [0, 1, 0, 0])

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

        def mutate(change, message):
            calls.append(message)
            if len(calls) == 2:
                real(lambda _: (None, {other["id"]: other}))
            return real(change, message)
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
                 ("not in this file", note(links=[dict(target="0" * 32, type="follows")])),
                 ("not in this file", past(links=[dict(target="0" * 32, type="follows")])),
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

        def mutate(change, message):
            calls.append(message)
            if len(calls) == 2:
                real(lambda s: (None, {first: store.revise(s.entries[first], "update", text="newer")}))
            return real(change, message)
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

    def test_model_download_can_finish(self):
        thread = Mock()
        with patch.dict(brain._download, thread=thread):
            code, out, err = self.run_cli("recall", "x", "--json")
        self.assertEqual((code, json.loads(out)["results"]), (0, []))
        self.assertIn("Downloading", err)
        thread.join.assert_called_once()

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
