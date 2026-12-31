import json
import os
import tempfile
import unicodedata
import unittest
from pathlib import Path

import brain
import decisions
import obsidian
import store
import tasks
import vault
from test_organize import BulkCase


class VaultTest(BulkCase):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def note(self, text, project="p", **more):
        return brain.remember(text, project=project, **more)["id"]

    def export(self, name="vault"):
        vault.export_vault(self.root / name)
        return {f["id"]: f for f in json.loads((self.root / name / "export.json").read_text("utf-8"))["files"]}

    def empty(self):
        """Start over with a repository that holds no note."""
        for path in [p for p in self.github.files if p.startswith("entries/")]:
            del self.github.files[path]
        self.github.commits += 1

    def rows(self):
        return {k: {f: v for f, v in r.items() if f not in ("history", "revision", "updated_at")}
                for k, r in store.load().entries.items()}

    def test_round_trip(self):
        a = self.note("# Plan: \"A\"\n\ntags, and\n---\nmore [[Other]]", tags=["x, y", "여행", "- z"], source="mail: me")
        b = self.note("Pay the fee", "집/office", when="2026-01-31", task=True, valid_from="2026-01-01")
        tasks.set_repeat(b, "monthly", "Asia/Seoul")
        large = self.note("가" * (store.NOTE_LIMIT // 3))
        self.note(f"quotes the mark {vault.FOOTER} here", "2026")
        brain.link(a, b, "follows")
        brain.link(b, a)
        brain.set_status(large, "canonical")
        before, files = self.rows(), self.export()
        text = (self.root / "vault" / files[a]["path"]).read_text("utf-8")
        self.assertIn("(../%EC%A7%91%20office/Pay%20the%20fee.md)", text)
        for link in ("집 office/Pay the fee.md", "p/Plan A.md"):
            self.assertTrue((self.root / "vault" / link).is_file(), link)
        report = obsidian.import_vault(self.root / "vault", apply=True)
        self.assertEqual((report["imported"], len(report["unchanged"]), report["changed"]), (0, 4, []))
        self.empty()
        self.assertEqual(obsidian.import_vault(self.root / "vault", apply=True)["imported"], 4)
        self.assertEqual(self.rows(), before)
        self.assertEqual(obsidian.import_vault(self.root / "vault", apply=True)["imported"], 0)

    def test_an_edited_file_is_reported_and_other_editors_can_write_the_fields(self):
        key = self.note("text", tags=["a b", "c"], when="2026-01-31")
        path = self.root / "vault" / self.export()[key]["path"]
        original = path.read_text("utf-8")
        path.write_text(original.replace("text\n", "edited\n"), "utf-8")
        self.assertEqual(obsidian.import_vault(self.root / "vault")["changed"], ["p/text.md"])
        path.write_text(original.replace('["a b", "c"]', "\n  - a b\n  - 'c'").replace('"', ""), "utf-8")
        self.assertEqual(obsidian.import_vault(self.root / "vault")["unchanged"], ["p/text.md"])
        path.with_name("copy.md").write_text(original, "utf-8")
        report = obsidian.import_vault(self.root / "vault")
        self.assertEqual((report["new"], report["changed"]), ([], []))
        path.write_text(original.replace(key, "../../x"), "utf-8")
        self.assertIn("damaged", obsidian.import_vault(self.root / "vault")["refused"][0]["reason"])

    def test_names_that_systems_refuse_or_mix_up(self):
        nfd = unicodedata.normalize("NFD", "여행")
        texts = ["CON", "nul.txt", "com1", "Same", "same", "SAME?", "여행", f"{nfd}!", "../../up", ".hidden", "a/b\\c:d*",
                 "...", "x" * 300, "가" * 300, "end. ", "tab\there", "export.json"]
        for text in texts:
            self.note(text)
        self.note("one", "../out")
        self.note("two", ".. out")
        self.note("three", "export.json")
        self.note("four", "AUX")
        files = self.export()
        paths = [f["path"] for f in files.values()]
        self.assertEqual(len({unicodedata.normalize("NFKC", p).casefold() for p in paths}), len(texts) + 4)
        for path in paths:
            for part in path.removesuffix(".md").split("/"):
                self.assertNotRegex(part, r'[<>:"/\\|?*\[\]#^\x00-\x1f]|^[. ]|[. ]$|^$')
                self.assertNotRegex(part, r"(?i)^(con|nul|com1|aux)(\..*)?$")
                self.assertLess(len(part.encode()), 200)
            self.assertTrue((self.root / "vault" / path).resolve().is_relative_to(self.root / "vault"))
        self.assertEqual(sum(len(f) for _, _, f in os.walk(self.root)), len(paths) + 1)
        self.assertEqual(len(obsidian.import_vault(self.root / "vault")["unchanged"]), len(paths))

    def test_nothing_that_exists_is_changed(self):
        self.note("one")
        used = self.root / "used"
        used.mkdir()
        (used / "mine.md").write_text("mine", "utf-8")
        (self.root / "empty").mkdir()
        (self.root / "link").symlink_to(self.root / "empty")
        (self.root / "file").write_text("x", "utf-8")
        for name in ("used", "link", "file"):
            with self.subTest(name), self.assertRaisesRegex(ValueError, "new or empty"):
                vault.export_vault(self.root / name)
        self.assertEqual([p.name for p in used.iterdir()], ["mine.md"])
        self.assertEqual(vault.export_vault(self.root / "empty")["count"], 1)
        with self.assertRaisesRegex(ValueError, "new or empty"):
            vault.export_vault(self.root / "empty")

    def test_left_out_and_lost(self):
        kept, closed, trashed = self.note("kept"), self.note("private title", "closed"), self.note("trashed")
        rule = decisions.add_standing_instruction("Always use tabs", "p")["id"]
        brain.link(kept, closed)
        brain.forget(trashed)
        row = dict(store.load().entries[rule], text=" Always use tabs\r\n", later="x")
        self.github.files[store.entry_path(rule)] = store.dump(row)
        self.github.commits += 1
        self.exclude("closed")
        files = self.export()
        self.assertEqual(set(files), {kept, rule})
        self.assertEqual(files[kept]["lost"], ["earlier versions", "links to notes that are not in this export"])
        self.assertEqual(files[rule]["lost"], [
            "the approval of a standing instruction", "line ends other than a line feed", "space around the text",
            "fields that this version does not know"])
        everything = "".join(p.read_text("utf-8") for p in (self.root / "vault").rglob("*") if p.is_file())
        for hidden in ("private", "closed", closed, trashed):
            self.assertNotIn(hidden, everything)
        self.empty()
        obsidian.import_vault(self.root / "vault", apply=True)
        self.assertFalse(store.in_force(store.load().entries[rule]))


if __name__ == "__main__":
    unittest.main()
