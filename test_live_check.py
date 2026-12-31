import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import store
from test_brain import FakeGitHub

SCRIPT = Path(__file__).with_name("scripts") / "live_check.py"


class GuardTest(unittest.TestCase):
    """The live check must not write to a repository that holds notes someone may want."""

    def load(self, name="user/notes-test"):
        self.github = FakeGitHub()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        spec = importlib.util.spec_from_file_location("live_check", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        # The script replaces HOME, sys.path and store.commit when it is imported.
        for item in (patch.dict(os.environ, GH_TOKEN="fake", BRAIN_CACHE_DIR=folder.name),
                     patch.object(sys, "argv", [str(SCRIPT), name]), patch.object(sys, "path", list(sys.path)),
                     patch.object(store, "commit", store.commit), patch.object(store, "api", self.api)):
            item.start()
            self.addCleanup(item.stop)
        spec.loader.exec_module(module)
        return module

    def api(self, path, payload=None):
        if path == "rate_limit":
            return dict(resources={})
        if path.startswith("repos/") and "/git/" not in path:
            return dict(full_name=path[6:], private=self.github.visibility == "PRIVATE")
        return self.github.api(path, payload)

    def note(self, project, **extra):
        row = dict(id="a" * 32, project=project, text="Synthetic", created_at="2026-01-01T00:00:00+00:00",
                   revision=1, tags=[], links=[], history=[], status="active", **extra)
        self.github.files["memories.json"] = store.dump(dict(format=2))
        self.github.files[store.entry_path(row["id"])] = store.dump(row)

    def refused(self, call):
        with self.assertRaisesRegex(SystemExit, "Refused"):
            call()
        self.assertEqual(self.github.commits, 0)

    def test_public(self):
        script = self.load()
        self.github.visibility = "PUBLIC"
        self.refused(script.main)

    def test_test_inside_a_word(self):
        self.refused(self.load("user/latest-notes").main)

    def test_other_notes(self):
        script = self.load()
        self.note("home")
        self.refused(script.claim)

    def test_other_notes_in_format_1(self):
        script = self.load()
        self.github.files["memories.json"] = store.dump(
            [dict(id="b" * 32, project="home", text="Synthetic", created_at="2026-01-01T00:00:00+00:00")])
        self.refused(script.claim)

    def test_other_notes_only_in_trash(self):
        script = self.load()
        self.note("home", deleted_at="2026-01-02T00:00:00+00:00")
        self.refused(script.claim)

    def test_unreadable(self):
        script = self.load()
        self.github.files["memories.json"] = "not json"
        self.refused(script.claim)

    def test_code_repository_without_notes(self):
        script = self.load("user/unit-test")
        self.github.files["main.py"] = "print()"
        self.refused(script.claim)

    def test_leftover_note_files_under_an_empty_index(self):
        script = self.load()
        self.note("home")
        self.github.files["memories.json"] = "[]"
        self.refused(script.claim)

    def test_empty_gets_the_marker(self):
        script = self.load()
        script.claim()
        self.assertEqual(self.github.files[script.MARKER], script.MARKER_TEXT)

    def test_own_notes(self):
        script = self.load()
        self.note("live-12-big")
        script.claim()
        self.assertEqual(self.github.commits, 0)

    def test_marker(self):
        script = self.load()
        self.note("home")
        self.github.files[script.MARKER] = script.MARKER_TEXT
        script.claim()
        self.assertEqual(self.github.commits, 0)


if __name__ == "__main__":
    unittest.main()
