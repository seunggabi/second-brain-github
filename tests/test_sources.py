import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import brain
import hook
import obsidian
import organize
import portability
import sources
import store
from tests.test_hook import HookTest
from tests.test_organize import BulkCase


class SourceTest(BulkCase):
    def setUp(self):
        super().setUp()
        self.file = self.settings.with_name("sources.json")

    def test_a_project_that_an_earlier_name_leaves_out_is_not_named(self):
        for project in ("a", "renamed"):
            brain.remember("note", project=project)
        organize.set_project("renamed", "It was called closed.", aliases=["closed"], apply=True)
        self.exclude("closed")
        shown = json.dumps(sources.show(["claude:a", "claude:renamed"]))
        self.assertIn('"a"', shown)
        self.assertNotIn("renamed", shown)

    def test_a_preview_names_the_flows_that_change(self):
        for project in ("a", "b", "closed"):
            brain.remember("note", project=project)
        self.exclude("closed")
        self.assertEqual(sources.show()["flows"], [])
        shown = sources.show(["claude:A", "import:*", "claude:closed"])
        self.assertFalse(self.file.exists())
        self.assertNotIn("closed", json.dumps(shown))
        self.assertEqual({(f["source"], f["project"]) for f in shown["flows"]},
                         {("claude", "b"), *((s, p) for s in ("codex", "cursor", "devin", "opencode", "obsidian") for p in "ab")})
        sources.show(["claude:A", "import:*"], apply=True)
        self.assertEqual(sources.rules(), [("claude", "A"), ("import", "*")])
        change, = sources.show(["claude:a", "claude:b", "import:*"])["flows"]
        self.assertEqual(change, dict(source="claude", project="b", now=False, then=True))

    def test_an_excluded_name_in_the_rules_is_never_shown(self):
        brain.remember("note", project="a")
        self.exclude("closed")
        # No note is in this project, and the rule spells it in another way.
        sources.write([("claude", "CLOSED"), ("claude", "a")])
        self.assertNotIn("closed", json.dumps(sources.show(["import:Closed", "import:a"])).lower())
        self.assertEqual(sources.show()["rules"], ["claude:a"])

    def test_every_project_of_an_imported_note_must_be_allowed(self):
        now, before, fine = (dict(store.new_entry(t, "a")) for t in ("now", "before", "fine"))
        now["tags"] = ["in-project:b"]
        before = store.revise(dict(before, tags=["in-project:b"]), "update", tags=[])
        store.mutate(lambda s: (None, {r["id"]: r for r in (now, before, fine)}))
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder, "notes.json")
            portability.export_notes(file)
            for provider in ("import", "obsidian"):
                self.github.files, self.github.commits = {"README.md": "x"}, self.github.commits + 1
                sources.write([(provider, "a")])
                report = portability.import_notes(file, apply=True, provider=provider)
                self.assertEqual({r["id"] for r in report["refused"]}, {now["id"], before["id"]})
                self.assertEqual(set(store.load().entries), {fine["id"]})

    def test_a_vault_file_cannot_join_a_project_that_is_not_allowed(self):
        sources.write([("obsidian", "a")])
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "in.md").write_text("---\ntags: [in-project:b]\n---\nplain", "utf-8")
            Path(folder, "ok.md").write_text("fine", "utf-8")
            obsidian.import_vault(folder, project="a", apply=True)
        self.assertEqual([r["text"] for r in store.load().entries.values()], ["fine"])

    def test_unknown_sources_and_damaged_files_allow_nothing(self):
        for rule in ("gmail:a", "claude", "claude:", "claude:x*", "*:a"):
            with self.subTest(rule), self.assertRaisesRegex(ValueError, "must look like"):
                sources.show([rule])
        self.assertFalse(sources.allowed("gmail", "a", [("claude", "*")]))
        for text in ("{", "[]", '{"allow": "claude:a"}', '{"allow": ["gmail:a"]}', '{"allow": [], "deny": []}', '{"allow": [1]}'):
            self.file.write_text(text, "utf-8")
            with self.subTest(text), self.assertRaisesRegex(RuntimeError, "nothing was captured or imported"):
                sources.rules()

    def test_an_import_follows_the_rules_and_stops_when_they_change(self):
        for project in ("a", "b"):
            for i in range(3):
                brain.remember(f"note {i}", project=project)
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder, "notes.json")
            portability.export_notes(file)
            self.github.files, self.github.commits = {"README.md": "x"}, self.github.commits + 1
            sources.write([("import", "a"), ("obsidian", "*")])
            preview = portability.import_notes(file)
            self.assertEqual((len(preview["new"]), {r["reason"] for r in preview["refused"]}), (3, {sources.NOT_ALLOWED}))
            self.assertEqual(portability.import_notes(file, apply=True)["imported"], 3)
            self.assertEqual({r["project"] for r in store.load().entries.values()}, {"a"})

            sources.write([("import", "*")])
            with patch.object(portability, "BATCH_NOTES", 1), self.assertRaisesRegex(RuntimeError, "rules.*stopped after 1 notes"):
                portability.import_notes(file, apply=True, progress=lambda *_: sources.write([("import", "a")]))
            self.assertEqual(len(store.load().entries), 4)
            sources.write([("import", "*")])
            self.assertEqual(portability.import_notes(file, apply=True)["imported"], 2)


class CaptureRuleTest(HookTest):
    def test_capture_follows_the_rules_and_an_exclusion_wins(self):
        def saved(key):
            (hook.home() / "hooks").mkdir(parents=True, exist_ok=True)
            hook.save("claude", dict(text=f"captured {key}", project="acme", key=key * 16, kept=dict(project="acme", folder="/", was={"/": [["/"], ["acme"]]})))
            return len(store.load().entries)
        self.assertEqual(saved("a"), 1)
        sources.write([("codex", "acme"), ("claude", "other")])
        # The session had ended before the rules changed.
        self.assertEqual(saved("b"), 1)
        sources.write([("claude", "ACME")])
        self.assertEqual(saved("c"), 2)
        self.config(json.dumps(dict(exclude=["acme"])))
        with patch.object(hook.subprocess, "Popen") as worker:
            self.end()
            self.assertFalse(worker.called)
            self.config("{}")
            self.end()
            self.assertTrue(worker.called)

    def test_a_session_that_is_not_allowed_starts_no_worker(self):
        with patch.object(hook.subprocess, "Popen") as worker:
            sources.write([("codex", "*")])
            self.end()
            self.assertFalse(worker.called)
            sources.write([("claude", "acme")])
            self.end()
            self.assertTrue(worker.called)

    def end(self):
        rows = [dict(type="user", cwd="PROJECT", message=dict(role="user", content="We chose the blue design. " * 8))]
        self.call("claude", "end", self.payload("claude", transcript_path=self.transcript("claude", *rows)))


if __name__ == "__main__":
    unittest.main()
