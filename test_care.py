import contextlib
import hashlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import brain
import care
import cli
import portability
import store
from test_organize import BulkCase


class CacheTest(BulkCase):
    def change(self, edit):
        path = store.cache_path(store.repository())
        cached = json.loads(path.read_text("utf-8"))
        edit(cached["blobs"])
        path.write_text(json.dumps(cached), "utf-8")

    def test_drift_is_reported_and_only_that_is_repaired(self):
        a, b, c = (store.entry_path(brain.remember(t, project="p")["id"]) for t in "abc")
        self.assertEqual(care.check_cache()["status"], "intact")
        extra = store.entry_path("f" * 32)

        def edit(blobs):
            blobs[extra] = blobs.pop(a)
            blobs[b][1] = blobs[b][1].replace('"b"', '"wrong"')
        self.change(edit)
        self.assertIn("wrong", {r["text"] for r in store.load().entries.values()})
        files, commits, reads = dict(self.github.files), self.github.commits, self.github.blob_reads
        before = store.cache_path(store.repository()).read_bytes()
        report = care.check_cache()
        self.assertEqual({k: report[k] for k in ("status", "missing", "extra", "damaged", "behind")},
                         dict(status="differs", missing=[a], extra=[extra], damaged=[b], behind=False))
        self.assertEqual(store.cache_path(store.repository()).read_bytes(), before)
        untouched = json.loads(before)["blobs"][c]
        self.assertEqual(care.check_cache(repair=True)["status"], "repaired")
        self.assertEqual(self.github.blob_reads - reads, 2)
        self.assertEqual(json.loads(store.cache_path(store.repository()).read_text("utf-8"))["blobs"][c], untouched)
        self.assertEqual({r["text"] for r in store.load().entries.values()}, set("abc"))
        self.assertEqual((care.check_cache()["status"], self.github.files, self.github.commits), ("intact", files, commits))

    def test_an_unreadable_copy(self):
        brain.remember("a", project="p")
        store.cache_path(store.repository()).write_text("{", "utf-8")
        self.assertEqual(care.check_cache(repair=True)["status"], "no usable copy")
        self.github.visibility = "PUBLIC"
        with self.assertRaisesRegex(ValueError, "private"):
            care.check_cache()


class DiskTest(BulkCase):
    def test_only_copies_that_can_be_made_again_are_cleared(self):
        brain.remember("a", project="p")
        copy = store.cache_path(store.repository())
        root, old = copy.parent, 1
        half = json.dumps(dict(version=1, repo="user/notes"))
        others = {name: root / name for name in ("other__notes.json", "tmpaaaaaaaa", "tmpbbbbbbbb", "mine.txt",
                                                  "user__notes.reminded", "tmpcccccccc")}
        for name, path in others.items():
            path.write_text("not ours" if name == "tmpbbbbbbbb" else half, "utf-8")
            if name != "tmpcccccccc":
                os.utime(path, (old, old))
        (root / "obsidian").mkdir()
        (root / "obsidian" / "undo.json").write_text("undo", "utf-8")
        drafts = self.settings.parent / "hooks"
        drafts.mkdir()
        (drafts / "job.json").write_text("draft", "utf-8")
        (root / "obsidian" / "out").symlink_to("/")
        kept = {p for p in [*root.rglob("*"), drafts / "job.json"]} - {copy, others["tmpaaaaaaaa"]}
        report = care.disk_use()
        self.assertEqual((report["note_copies"]["user/notes"], report["pending_captures"], report["import_undo_files"]),
                         (copy.stat().st_size, 5, 4))
        size = copy.stat().st_size + len(half)
        shown = care.disk_use(clear=True)
        self.assertEqual((sorted(shown["cleared"]), shown["bytes"]), (["tmpaaaaaaaa", "user__notes.json"], size))
        self.assertTrue(copy.exists() and others["tmpaaaaaaaa"].exists())
        self.assertEqual(care.disk_use(clear=True, apply=True)["bytes"], size)
        self.assertEqual({p for p in [*root.rglob("*"), drafts / "job.json"] if p.exists()}, kept)
        self.assertEqual([r["text"] for r in store.load().entries.values()], ["a"])
        self.assertTrue(copy.exists())

    def test_links_and_a_lost_repository_stop_it(self):
        brain.remember("a", project="p")
        copy = store.cache_path(store.repository())
        with patch.object(store, "repository_info", side_effect=store.NotFound("gone")), self.assertRaises(ValueError):
            care.disk_use(clear=True, apply=True)
        real = copy.with_name("real")
        copy.rename(real)
        copy.symlink_to(real)
        with self.assertRaisesRegex(ValueError, "link"):
            care.disk_use(clear=True, apply=True)
        link = Path(os.environ["HOME"], "cache")
        link.symlink_to(copy.parent)
        with patch.dict(os.environ, BRAIN_CACHE_DIR=str(link)), self.assertRaisesRegex(ValueError, "folder is a link"):
            care.disk_use(clear=True, apply=True)
        self.assertTrue(real.exists())


class DrillTest(BulkCase):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.backup = self.root / "backup.json"
        brain.append(brain.remember("a\r\nb", project="여행", tags=["t"])["id"], "more")
        brain.forget(brain.remember("gone", project="p")["id"])
        self.sum = portability.export_notes(self.backup)["sha256"]

    def test_a_drill_touches_only_its_folder(self):
        files, copy = dict(self.github.files), store.cache_path(store.repository()).read_bytes()
        with patch.object(store, "api", side_effect=AssertionError):
            report = care.restore_drill(self.backup, self.root / "drill")
        self.assertEqual([report[k] for k in ("status", "notes_in_backup", "notes_restored", "in_trash", "sha256",
                                              "restored_sha256")], ["passed", 2, 2, 1, self.sum, self.sum])
        self.assertEqual((self.github.files, store.cache_path(store.repository()).read_bytes()), (files, copy))
        before = {p: p.stat().st_mtime_ns for p in (self.root / "drill").rglob("*")}
        with self.assertRaisesRegex(ValueError, "new or empty"):
            care.restore_drill(self.backup, self.root / "drill")
        self.assertEqual({p: p.stat().st_mtime_ns for p in (self.root / "drill").rglob("*")}, before)

    def test_damage_and_low_space(self):
        text = self.backup.read_text("utf-8")
        for damaged in (text.replace("gone", "gome"), text[:-20]):
            self.backup.write_text(damaged, "utf-8")
            with self.assertRaises(ValueError):
                care.restore_drill(self.backup, self.root / "drill")
        self.backup.write_text(text, "utf-8")
        with patch.object(care.shutil, "disk_usage") as usage, self.assertRaisesRegex(ValueError, "free space"):
            usage.return_value.free = 5000
            care.restore_drill(self.backup, self.root / "drill")
        self.assertFalse((self.root / "drill").exists())
        with patch.object(care.os, "fdopen", side_effect=OSError(28, "No space left on device")), \
                self.assertRaisesRegex(RuntimeError, "No space left.*incomplete"):
            care.restore_drill(self.backup, self.root / "drill")

    def test_the_command_fails_when_a_note_is_refused(self):
        document = json.loads(self.backup.read_text("utf-8"))
        document["notes"][0]["status"] = "odd"
        document["sha256"] = hashlib.sha256(portability.canonical(document["notes"])).hexdigest()
        self.backup.write_text(json.dumps(document), "utf-8")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["drill", str(self.backup), str(self.root / "drill"), "--json"]), 3)
        self.assertEqual(json.loads(out.getvalue())["status"], "failed")


if __name__ == "__main__":
    unittest.main()
