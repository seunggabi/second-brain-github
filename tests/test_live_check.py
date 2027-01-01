import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import brain
import store
from tests.test_brain import FakeGitHub

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/live_check.py"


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
                     patch.object(store, "commit", store.commit), patch.object(store, "api", self.api),
                     # Saving and searching would otherwise start the model download.
                     patch.object(brain, "model_state", return_value="missing"), patch.object(brain, "download_model")):
            item.start()
            self.addCleanup(item.stop)
        spec.loader.exec_module(module)
        # Left to the garbage collector, it warns on stderr during a later test.
        self.addCleanup(module.TEMPORARY.cleanup)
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

    def test_rollback_in_a_repository_without_a_readme(self):
        script = self.load()
        self.github.files = {}
        script.claim()
        a, b = script.multi_file("live-1")
        script.rollback_later("live-1", a, b)
        self.assertNotIn("FAIL", script.results)

    def test_first_read_fails(self):
        script = self.load()
        with patch.object(self.github, "api", side_effect=RuntimeError("GitHub request failed.")):
            self.refused(script.main)

    def test_failed_save_is_reported(self):
        script = self.load()
        key = brain.save_memory("Synthetic", "live-1")["id"]
        outcomes = [dict(ids=[key], error="GitHub did not respond", conflicts=1), dict(ids=[], error="", conflicts=0)]
        with patch.object(script, "race", return_value=outcomes), redirect_stdout(io.StringIO()) as out:
            script.concurrent_saves("two", "live-1")
        self.assertIn("FAIL [two] two writers, no lost notes 1 saves, 1 conflicts retried; GitHub did not respond", out.getvalue())

    def test_writer_counts_the_saves_before_a_failure(self):
        script = self.load()
        saves = [dict(id="a"), RuntimeError("GitHub did not respond")]
        with patch.object(brain, "save_memory", side_effect=saves), redirect_stdout(io.StringIO()) as out:
            script.writer("save", "live-1-a", "0", "live-1")
        self.assertEqual(json.loads(out.getvalue()), dict(ids=["a"], error="GitHub did not respond", conflicts=0))

if __name__ == "__main__":
    unittest.main()
