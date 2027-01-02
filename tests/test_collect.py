"""Notes of one or several chosen projects, put together for a person."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import brain
import cli
import excluded
from tests.test_brain import RepositoryTest


class Case(RepositoryTest):
    def report(self, *argv, code=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(["report", *argv, "--json"]), code, err.getvalue())
        return json.loads(out.getvalue()) if not code else err.getvalue()

    def note(self, text, project="PLANTproject", *tags):
        return brain.remember(text, project, list(tags))["id"]

    def leave_out(self, *names):
        return patch.object(excluded, "hidden_projects", lambda snapshot, found: set(names) & set(found))


class GuideTest(Case):
    def test_an_empty_project_marks_every_section_as_missing(self):
        found = self.report("guide", "--project", "nothing")
        self.assertEqual(found["missing"], ["setup", "verification", "decisions", "open", "instructions", "notes"])
        self.assertEqual(found["guide"].count("Missing: no confirmed note."), 6)

    def test_two_setup_notes_are_both_quoted_as_they_are_and_repeat(self):
        one = self.note("Run `npm ci`\n```\nnpm run build\n```", "PLANTproject", "setup")
        self.note("Run `yarn install`", "PLANTproject", "setup")
        self.note("another project PLANTother", "other", "setup")
        first = self.report("guide", "--project", "PLANTproject", "--section", "setup")
        self.assertIn("````text\nRun `npm ci`\n```\nnpm run build\n```\n````", first["guide"])
        self.assertIn("Run `yarn install`", first["guide"])
        self.assertIn("2 notes. They can disagree", first["guide"])
        self.assertIn(f"note {one}", first["guide"])
        self.assertNotIn("PLANTother", json.dumps(first))
        self.assertEqual(first, self.report("guide", "--project", "PLANTproject", "--section", "setup"))

    def test_a_left_out_project_looks_empty(self):
        self.note("PLANTsecretive setup", "PLANTproject", "setup")
        with self.leave_out("PLANTproject"):
            found = self.report("guide", "--project", "PLANTproject")
        self.assertNotIn("PLANTsecretive", json.dumps(found))
        self.assertEqual(len(found["missing"]), 6)

    def test_the_file_is_the_preview_and_replaces_none(self):
        self.note("setup one", "PLANTproject", "setup")
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "guide.md"
            seen = self.report("guide", "--project", "PLANTproject")["seen"]
            self.assertFalse(out.exists())
            self.report("guide", "--project", "PLANTproject", "--out", str(out), "--apply", code=1)
            self.assertFalse(out.exists())
            self.assertTrue(self.report("guide", "--project", "PLANTproject", "--out", str(out), "--apply", "--seen", seen)["written"])
            self.assertIn("setup one", out.read_text())
            self.assertIn("exists", self.report("guide", "--project", "PLANTproject", "--out", str(out), "--apply", "--seen", seen, code=1))
            self.note("setup two", "PLANTproject", "setup")
            other = Path(folder) / "two.md"
            self.report("guide", "--project", "PLANTproject", "--out", str(other), "--apply", "--seen", seen, code=1)
            self.assertFalse(other.exists())


if __name__ == "__main__":
    unittest.main()
