import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import brain
import cli
import obsidian
import store
from test_brain import RepositoryTest

SECRET = "DB_PASSWORD=hunter"


class ObsidianTest(RepositoryTest):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.vault = self.root / "vault"
        self.put("Note.md", "---\ntags: [a, '#b']\naliases: x\n---\nsee [[Other]] ![[cat.png]]\n")
        self.put("Sub/Deep.md", "deep")

    def put(self, name, text, root=None):
        path = (root or self.vault) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, "utf-8")
        return path

    def run_import(self, *paths, apply=True, **options):
        return obsidian.import_vault(self.vault, list(paths), apply=apply, **options)

    def rows(self):
        return {r["source"]: r for r in store.load().entries.values()}

    def test_preview_then_import_then_nothing(self):
        report = self.run_import(apply=False)
        self.assertEqual((report["new"], self.github.commits), (["Note.md", "Sub/Deep.md"], 0))
        self.assertEqual(self.run_import()["imported"], 2)
        note = self.rows()["obsidian/Note.md"]
        self.assertEqual(note["tags"], ["a", "b"])
        self.assertIn("aliases: x\n---\nsee [[Other]] ![[cat.png]]", note["text"])
        files, commits = dict(self.github.files), self.github.commits
        os.utime(self.vault / "Note.md", (0, 0))
        report = self.run_import()
        self.assertEqual((report["imported"], report["unchanged"]), (0, ["Note.md", "Sub/Deep.md"]))
        self.assertEqual((self.github.files, self.github.commits), (files, commits))

    def test_same_text_and_long_path(self):
        self.put("Twin.md", "deep")
        long = "/".join(["folder name"] * 20) + "/x.md"
        self.put(long, "far away")
        report = self.run_import()
        self.assertEqual(report["skipped"], [dict(path="Sub/Deep.md", reason="same text as another file")])
        self.assertEqual(report["refused"], [dict(path=long, reason="path too long")])
        self.assertEqual(report["imported"], 2)

    def test_edits_renames_and_deletions_make_no_copies(self):
        self.run_import()
        note, deep = self.rows()["obsidian/Note.md"], self.rows()["obsidian/Sub/Deep.md"]
        brain.update(note["id"], "edited here")
        brain.forget(deep["id"])
        self.put("Sub/Deep.md", "edited in the vault")
        commits = self.github.commits
        report = self.run_import()
        self.assertEqual(report["changed"], ["Note.md", "Sub/Deep.md"])
        (self.vault / "Note.md").rename(self.vault / "Renamed.md")
        (self.vault / "Sub/Deep.md").unlink()
        self.assertEqual(self.run_import()["unchanged"], ["Renamed.md"])
        self.assertEqual((self.github.commits, len(store.load().entries)), (commits, 2))

    def test_never_leaves_the_chosen_folder(self):
        outside = self.root / "outside"
        self.put("private.md", "outside text", outside)
        (self.vault / "link.md").symlink_to(outside / "private.md")
        (self.vault / "linked").symlink_to(outside)
        (self.vault / "Sub/back.md").symlink_to(self.vault / "Note.md")
        self.put(".obsidian/hidden.md", "hidden")
        self.put(".trash/gone.md", "gone")
        self.put("cat.png", "png")
        report = self.run_import()
        self.assertEqual(report["new"], ["Note.md", "Sub/Deep.md"])
        self.assertEqual({r["path"] for r in report["skipped"]}, {"link.md", "linked", "Sub/back.md"})
        self.assertNotIn("outside text", json.dumps(self.github.files))
        for path in ("linked", "linked/private.md", "link.md"):
            self.assertEqual(self.run_import(path)["new"], [], path)
        for path in ("../outside", str(outside), "missing"):
            with self.assertRaises(ValueError):
                self.run_import(path)

    def test_selection_and_exclusion(self):
        self.put("Private/diary.md", "diary")
        self.assertEqual(self.run_import("Sub", "Note.md", apply=False)["new"], ["Sub/Deep.md", "Note.md"])
        report = self.run_import(apply=False, exclude=["private/", "sub/*"])
        self.assertEqual(report["new"], ["Note.md"])
        self.assertEqual(self.run_import("Private/diary.md", apply=False, exclude=["Private"])["new"], [])

    def test_secrets_and_bad_files_are_refused_without_their_text(self):
        self.put("secret.md", SECRET)
        self.put("front.md", f"---\n{SECRET}\n---\nbody")
        self.put("ghp_" + "abcd" * 9 + ".md", "named badly")
        self.put("empty.md", "\n")
        (self.vault / "latin.md").write_bytes(b"caf\xe9")
        for apply in (False, True):
            report = self.run_import(apply=apply)
            reasons = {r["path"]: r["reason"] for r in report["refused"]}
            self.assertEqual(set(reasons), {"secret.md", "front.md", "[file name withheld]", "empty.md", "latin.md"})
            self.assertEqual(report["new"] if not apply else report["imported"],
                             ["Note.md", "Sub/Deep.md"] if not apply else 2)
            self.assertNotIn("hunter", json.dumps(report))
            self.assertNotIn("ghp_", json.dumps(report))
        self.assertNotIn("hunter", json.dumps(self.github.files))

    def test_tags(self):
        for text, tags in (("---\ntags:\n  - a\n  - \"b c\"\nother:\n  - d\n---\n", ["a", "b c"]),
                           ("---\ntags: a, b # note\n---\n", ["a", "b"]), ("---\ntag: '#a'\n---", ["a"]),
                           ("---\ntags: []\n---\n", []), ("---\ntags: a\nno closing", []),
                           ("body\n---\ntags: a\n---\n", [])):
            with self.subTest(text):
                self.assertEqual(obsidian.front_tags(text), tags)

    def test_command_line(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["obsidian", str(self.vault), "Sub", "--project", "p", "--json"]), 0)
        self.assertEqual((json.loads(out.getvalue())["new"], self.github.commits), (["Sub/Deep.md"], 0))
        self.put("secret.md", SECRET)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["obsidian", str(self.vault), "--apply"]), 3)
        self.assertEqual(len(store.load().entries), 2)


if __name__ == "__main__":
    unittest.main()
