import tempfile
from pathlib import Path
from unittest.mock import patch

import brain
import cli
import portability
import storage
import store
import trash
from tests.test_brain import RepositoryTest


class StorageTest(RepositoryTest):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        home = patch("storage.path", lambda: self.folder / "storage.json")
        home.start()
        self.addCleanup(home.stop)

    def total(self, project):
        return sum(storage.sizes(store.load().entries)[project].values())

    def test_sizes_are_the_bytes_of_the_files_by_part(self):
        key = brain.remember("한글 기억 é", "work")["id"]
        row = store.load()
        size = len(row.files[store.entry_path(key)].encode())
        now = storage.show()["projects"]
        self.assertEqual(now, [dict(project="work", now=dict(notes=size, history=0, trash=0))])
        brain.update(key, "한글 기억 둘")
        found = storage.show()["projects"][0]["now"]
        self.assertGreater(found["history"], 0)
        self.assertEqual(found["notes"] + found["history"], len(store.load().files[store.entry_path(key)].encode()))
        brain.forget(key)
        found = storage.show()["projects"][0]["now"]
        self.assertEqual((found["notes"], found["history"]), (0, 0))
        self.assertEqual(found["trash"], len(store.load().files[store.entry_path(key)].encode()))

    def test_a_held_note_and_an_excluded_project_are_not_counted(self):
        brain.remember("open", "work")
        before = self.total("work")
        brain.remember("waiting", "work", tags=["x"])
        snapshot = store.load()
        for row in snapshot.entries.values():
            if row["text"] == "waiting":
                row["tags"] = [storage.digest.HELD + "x"]
        self.assertEqual(sum(storage.sizes(snapshot.entries)["work"].values()), before)
        with patch("storage.organize.left_out", return_value={"work"}):
            self.assertEqual(storage.show()["projects"], [])
            self.assertEqual(storage.show("new", "work")["projects"], [])

    def test_the_limit_is_exact_and_cleaning_up_always_works(self):
        text = "가나다 é"
        row = store.new_entry(text, "work")
        exact = len(store.dump(row).encode())
        storage.show(most=exact - 1)
        self.assertIn("refused", storage.show(text, "work")["projects"][0])
        with self.assertRaisesRegex(ValueError, "Nothing was written"):
            brain.save_memory(text, "work")
        self.assertEqual(store.load().entries, {})
        storage.show(most=exact)
        key = brain.save_memory(text, "work")["id"]
        self.assertEqual(self.total("work"), exact)
        # Another project has its own room, and a move counts where the note arrives.
        other = brain.save_memory("zwei", "home")["id"]
        with self.assertRaisesRegex(ValueError, "Nothing was written"):
            brain.update(other, project="work")
        with self.assertRaisesRegex(ValueError, "Nothing was written"):
            brain.update(key, text + " longer")
        gone = brain.forget(key)
        brain.undo(key)
        gone = brain.forget(key)
        self.assertEqual(cli.run("purge", dict(items=[f"{key}:{gone['revision']}"], apply=True), False)["count"], 1)
        storage.show(most=0)
        brain.save_memory("no limit " * 500, "work")

    def test_a_note_that_another_computer_adds_meanwhile_counts(self):
        row = store.new_entry("one", "work")
        storage.show(most=len(store.dump(row).encode()) + 20)
        real, calls = store.commit, []

        def commit(snapshot, files, message):
            calls.append(message)
            if len(calls) == 1:
                with patch("store.commit", real), patch("storage.check"):
                    brain.save_memory("from elsewhere", "work")
                raise store.Conflict("Somebody else was faster.")
            return real(snapshot, files, message)
        with patch("store.commit", commit), self.assertRaisesRegex(ValueError, "Nothing was written"):
            brain.save_memory("one", "work")
        self.assertEqual([r["text"] for r in store.load().entries.values()], ["from elsewhere"])

    def test_an_import_is_checked_as_a_whole_before_its_first_commit(self):
        for number in range(4):
            brain.save_memory(f"note {number}", "big" if number else "small")
        file = self.folder / "notes.json"
        portability.export_notes(file)
        keys = [f"{k}:{brain.forget(k)['revision']}" for k in store.load().entries]
        trash_items = cli.versions(keys, "x")
        trash.purge(trash_items, True)
        storage.show(warn=10, most=sum(len(store.dump(store.new_entry(f"note {n}", "big")).encode()) for n in range(2)) + 50)
        found = {p["project"]: p for p in cli.run("import", dict(path=str(file), apply=False, leave_out=[]), False)["storage"]}
        self.assertIn("refused", found["big"])
        self.assertIn("warning", found["small"])
        self.assertEqual(found["small"]["now"], dict(notes=0, history=0, trash=0))
        with patch("portability.BATCH_NOTES", 1), self.assertRaisesRegex(ValueError, "Nothing was imported.*fit: small$"):
            cli.run("import", dict(path=str(file), apply=True, leave_out=[]), False)
        self.assertEqual(store.load().entries, {})
        storage.show(most=0)
        self.assertEqual(cli.run("import", dict(path=str(file), apply=True, leave_out=[]), False)["imported"], 4)
        self.assertEqual(self.total("big"), sum(found["big"]["after"].values()))
