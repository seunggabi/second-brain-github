import contextlib
import hashlib
import io
import json
import os
import shutil
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import brain
import care
import cli
import memo
import operations
import portability
import store
from tests.test_organize import BulkCase

REAL = shutil.which("restic")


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
        vectors = memo.file("one")[1]
        vectors.write_text("of the same notes", "utf-8")
        half_vectors = root / "tmpdddddddd"
        half_vectors.write_text('{"vectors": 1, "repo": "user/notes"', "utf-8")
        os.utime(half_vectors, (old, old))
        drafts = self.settings.parent / "hooks"
        drafts.mkdir()
        (drafts / "job.json").write_text("draft", "utf-8")
        (root / "obsidian" / "out").symlink_to("/")
        kept = {p for p in [*root.rglob("*"), drafts / "job.json"]} - {copy, others["tmpaaaaaaaa"], vectors, half_vectors}
        with patch.object(care.outbox, "path", return_value=drafts / "job.json"):
            self.assertEqual(care.disk_use()["unsent_notes"], 5)
        report = care.disk_use()
        self.assertEqual((report["note_copies"]["user/notes"], report["pending_captures"], report["import_undo_files"]),
                         (copy.stat().st_size, 5, 4))
        size = sum(p.stat().st_size for p in (copy, others["tmpaaaaaaaa"], vectors, half_vectors))
        self.assertEqual(report["vectors"], vectors.stat().st_size)
        shown = care.disk_use(clear=True)
        self.assertEqual((sorted(shown["cleared"]), shown["bytes"]), ([
            "tmpaaaaaaaa", "tmpdddddddd", vectors.name, "user__notes.json"], size))
        self.assertTrue(copy.exists() and others["tmpaaaaaaaa"].exists())
        self.assertEqual(care.disk_use(clear=True, apply=True)["bytes"], size)
        self.assertEqual({p for p in [*root.rglob("*"), drafts / "job.json"] if p.exists()}, kept)
        self.assertEqual([r["text"] for r in store.load().entries.values()], ["a"])
        self.assertTrue(copy.exists())

    def test_the_report_names_what_only_the_browser_keeps(self):
        brain.remember("a", project="p")
        report = care.disk_use()
        self.assertIn("cannot be measured", report["browser"])
        self.assertEqual(report["vectors"], 0)

    @unittest.skipIf(os.geteuid() == 0, "root can write in every folder")
    def test_the_spare_records_go_without_a_copy_and_from_beside_a_cache_that_cannot_be_written(self):
        spare, copy = operations.spare(), store.cache_path(store.repository())
        spare.parent.mkdir(parents=True)
        for there in (False, True):
            spare.write_text("{}", "utf-8")
            if there:
                brain.remember("a", project="p")
            self.assertEqual(copy.exists(), there)
            self.assertEqual(care.disk_use(clear=True)["cleared"], [copy.name] * there + [str(spare)])
            if there:
                self.addCleanup(copy.parent.chmod, 0o700)
                copy.parent.chmod(0o500)
            with contextlib.redirect_stdout(io.StringIO()) as said:
                code = cli.main(["disk", "--clear", "--apply", "--json"])
            out = json.loads(said.getvalue())
            self.assertEqual((spare.exists(), copy.exists(), code), (False, there, 3 if there else 0))
            self.assertEqual(out["cleared"], [str(spare)])
            self.assertEqual(out.get("refused"), [dict(file=str(copy), reason="Permission denied")] if there else None)

    def test_a_linked_folder_of_spare_records_stops_the_clearing(self):
        spare, other = operations.spare(), Path(os.environ["HOME"], "other")
        other.mkdir()
        spare.parent.parent.mkdir(parents=True, exist_ok=True)
        spare.parent.symlink_to(other)
        brain.remember("a", project="p")
        spare.write_text("{}", "utf-8")
        with self.assertRaisesRegex(ValueError, "spare records is a link"):
            care.disk_use(clear=True, apply=True)
        self.assertTrue((other / spare.name).exists() and store.cache_path(store.repository()).exists())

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


class DrillCase(BulkCase):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.backup = self.root / "backup.json"
        brain.append(brain.remember("a\r\nb", project="여행", tags=["t"])["id"], "more")
        brain.forget(brain.remember("gone", project="p")["id"])
        self.sum = portability.export_notes(self.backup)["sha256"]


class DrillTest(DrillCase):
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
                self.assertRaisesRegex(RuntimeError, "No space left.*were deleted"):
            care.restore_drill(self.backup, self.root / "drill")
        self.assertFalse((self.root / "drill").exists())
        with self.assertRaisesRegex(ValueError, "The folder .*missing does not exist"):
            care.restore_drill(self.backup, self.root / "missing" / "drill")

    def test_a_note_that_only_the_secret_filter_refuses_is_no_damage(self):
        """Such a note was saved by hand, or its name was edited away and is left in its history."""
        document = json.loads(self.backup.read_text("utf-8"))
        name, [first, second] = "Garden-Club-Spring-Meeting-2026-Final-Notes", document["notes"]
        first["text"], changed = name, next(n for n in document["notes"] if n["history"])
        changed["history"][0]["before"]["text"] = name
        second["project"] = "password: abcd1234"
        document["sha256"] = hashlib.sha256(portability.canonical(document["notes"])).hexdigest()
        self.backup.write_text(json.dumps(document), "utf-8")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["drill", str(self.backup), str(self.root / "drill"), "--json"]), 0)
        report = json.loads(out.getvalue())
        self.assertEqual([report[k] for k in ("status", "notes_in_backup", "notes_restored", "refused")], ["passed", 2, 2, []])
        self.assertEqual(report["sha256"], report["restored_sha256"])
        named = report["import_would_refuse"]
        self.assertEqual((named["count"], [(n["id"], n["project"], n["created_at"]) for n in named["notes"]]),
                         (2, [(first["id"], first["project"], first["created_at"][:19] + "+00:00"), (second["id"], "[withheld]", second["created_at"][:19] + "+00:00")]))
        self.assertNotIn(name, out.getvalue())
        self.assertNotIn("abcd1234", out.getvalue())

    def test_the_command_fails_when_a_note_is_refused(self):
        document = json.loads(self.backup.read_text("utf-8"))
        document["notes"][0]["status"] = "odd"
        document["sha256"] = hashlib.sha256(portability.canonical(document["notes"])).hexdigest()
        self.backup.write_text(json.dumps(document), "utf-8")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["drill", str(self.backup), str(self.root / "drill"), "--json"]), 3)
        self.assertEqual(json.loads(out.getvalue())["status"], "failed")


RESTIC = """#!/bin/sh
printf '%s\\n' "$*" >> "$FAKE/calls"
env >> "$FAKE/env"
case "$FAKE_MODE" in
nokey) echo 'Fatal: an empty password is not a password at https://me:hunter2@server' >&2; exit 1;;
nofile) echo 'Resolving password failed: Fatal: /keys/hunter2 does not exist' >&2; exit 1;;
norepo) echo 'Fatal: Please specify repository location (-r or --repository-file)' >&2; exit 1;;
wrong) echo 'Fatal: wrong password or no key found at https://me:hunter2@server' >&2; exit 12;;
esac
case "$3" in
ls) printf '{"struct_type":"snapshot"}\\n{"path":"/home/backup.json","type":"file","size":%s}\\n' "${FAKE_SIZE:-100}";;
dump) if [ "$FAKE_MODE" = stopped ]; then printf half; kill -TERM $PPID; exec sleep 5; fi
  if [ "$FAKE_MODE" = damaged ]; then head -c 50 "$FAKE/backup.json"; echo 'ciphertext verification failed' >&2; exit 1; fi
  if [ "$FAKE_MODE" = short ]; then head -c 50 "$FAKE/backup.json"; else cat "$FAKE/backup.json"; fi;;
esac
"""


class ResticTest(DrillCase):
    def setUp(self):
        super().setUp()
        tools = self.root / "tools"
        tools.mkdir()
        (tools / "restic").write_text(RESTIC, "utf-8")
        (tools / "restic").chmod(0o700)
        env = patch.dict(os.environ, FAKE=str(self.root), PATH=f"{tools}{os.pathsep}/usr/bin{os.pathsep}/bin",
                         GH_TOKEN="github-secret", RESTIC_PASSWORD_FILE="/keys/restic")
        env.start()
        self.addCleanup(env.stop)

    def drill(self, folder="out", snapshot="latest", **env):
        with patch.dict(os.environ, env):
            return care.restic_drill(snapshot, "/home/backup.json", self.root / folder)

    def test_a_snapshot_is_restored_beside_everything_else(self):
        files = dict(self.github.files)
        with patch.object(store, "api", side_effect=AssertionError), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["drill", "/home/backup.json", str(self.root / "out"), "--restic", "ab12", "--json"]), 0)
        report = json.loads(out.getvalue())
        self.assertEqual([report[k] for k in ("status", "snapshot", "notes_restored", "restored_sha256")],
                         ["passed", "ab12", 2, self.sum])
        self.assertEqual(sorted(p.name for p in (self.root / "out").iterdir()), ["backup.json", "notes"])
        self.assertEqual(self.github.files, files)
        calls = (self.root / "calls").read_text("utf-8").splitlines()
        self.assertEqual(calls, ["--no-lock --quiet ls --json ab12 /home/backup.json",
                                 "--no-lock --quiet dump ab12 /home/backup.json"])
        given = (self.root / "env").read_text("utf-8")
        self.assertIn("RESTIC_PASSWORD_FILE=/keys/restic", given)
        self.assertNotIn("github-secret", given)

    def test_problems_leave_nothing_and_repeat_no_secret(self):
        for env, problem in ((dict(FAKE_MODE="nokey"), "has no key"), (dict(FAKE_MODE="nofile"), "read its key"),
                             (dict(FAKE_MODE="norepo"), "Set RESTIC_REPOSITORY"),
                             (dict(FAKE_MODE="wrong"), "key.*is wrong"),
                             (dict(FAKE_MODE="damaged"), "may be damaged"), (dict(FAKE_MODE="short"), "not valid JSON"),
                             (dict(FAKE_SIZE=str(10 ** 18)), "free space"), (dict(PATH="/nowhere"), "not installed")):
            with self.subTest(problem), self.assertRaisesRegex((RuntimeError, ValueError), problem) as caught:
                self.drill(**env)
            self.assertNotIn("hunter2", str(caught.exception))
            self.assertFalse((self.root / "out").exists())
        with self.assertRaisesRegex(ValueError, "The folder .*missing does not exist"):
            self.drill("missing/out")
        (self.root / "used").mkdir()
        (self.root / "used" / "mine").write_text("mine", "utf-8")
        with self.assertRaisesRegex(ValueError, "new or empty"):
            self.drill("used")
        for snapshot in ("--help", "", "latest;x"):
            with self.assertRaisesRegex(ValueError, "Name a snapshot"):
                self.drill(snapshot=snapshot)


    def test_a_stop_and_a_full_disk_leave_nothing(self):
        handler = signal.getsignal(signal.SIGTERM)
        with self.assertRaises(SystemExit) as stopped:
            self.drill(FAKE_MODE="stopped")
        self.assertEqual((stopped.exception.code, signal.getsignal(signal.SIGTERM)), (143, handler))
        self.assertFalse((self.root / "out").exists())
        real, calls = os.fdopen, []

        def full(number, *arguments, **options):
            calls.append(number)
            if len(calls) == 3:
                os.close(number)
                raise OSError(28, "No space left on device")
            return real(number, *arguments, **options)
        (self.root / "out").mkdir()
        with patch.object(care.os, "fdopen", full), self.assertRaisesRegex(RuntimeError, "No space left"):
            self.drill()
        self.assertEqual(list((self.root / "out").iterdir()), [])


@unittest.skipUnless(REAL, "restic is not installed")
class RealResticTest(DrillCase):
    def test_the_real_program(self):
        key = self.root / "key"
        key.write_text("synthetic", "utf-8")
        with patch.dict(os.environ, RESTIC_REPOSITORY=str(self.root / "repo"), RESTIC_PASSWORD_FILE=str(key)):
            for command in (["init"], ["backup", str(self.backup.resolve())]):
                subprocess.run([REAL, "--quiet", *command], check=True, capture_output=True)
            report = care.restic_drill("latest", str(self.backup.resolve()), self.root / "out")
            self.assertEqual((report["status"], report["sha256"]), ("passed", self.sum))
            key.write_text("another", "utf-8")
            with self.assertRaisesRegex(RuntimeError, "key.*is wrong"):
                care.restic_drill("latest", str(self.backup.resolve()), self.root / "again")


if __name__ == "__main__":
    unittest.main()
