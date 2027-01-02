import contextlib
import hashlib
import io
import json
import unittest
from unittest.mock import patch

import activity
import brain
import cli
import decisions
import portability
import readers
import store
from tests.test_brain import FakeGitHub
from tests.test_portability import RELEASED, PortabilityTest

CANARY = "zebra"


class CheckTest(PortabilityTest):
    def library(self):
        """Save notes that use what later versions added: a time beside the day, a rule, and who made a change."""
        call = brain.remember(f"{CANARY} call", tags=["x"], when="2026-06-01")["id"]
        brain.move_task(call, "todo")
        brain.update(call, when="2026-06-01 09:30 Asia/Seoul")
        with patch.object(activity, "program", lambda: "cli"):
            brain.update(call, f"{CANARY} call again")
        brain.forget(brain.remember(f"{CANARY} gone")["id"])
        return call

    def check(self, path=None):
        """Every check leaves the file and the repository alone, asks GitHub for nothing and quotes no note."""
        path, github = path or self.file, (dict(self.github.files), self.github.commits)
        before = path.read_bytes()
        with patch.object(store, "api", side_effect=AssertionError("asked GitHub")):
            found = readers.check_backup(path)
        self.assertEqual((path.read_bytes(), (self.github.files, self.github.commits)), (before, github))
        self.assertNotIn(CANARY, json.dumps(found))
        return found

    def test_a_good_backup_says_so_and_comes_back_whole(self):
        self.library()
        for name in ("notes.json", "notes.jsonl"):
            with self.subTest(name):
                portability.export_notes(self.folder / name)
                found = self.check(self.folder / name)
                self.assertEqual((found["result"], found["notes"], found["can_restore"]), ("can be restored", 2, 2))
                self.assertIn("restart", found["advice"])
        document = json.loads(self.file.read_text("utf-8"))
        self.assertEqual(document["reader"]["version"], readers.version())
        self.assertLessEqual({"due_time", "history.by", "by=cli", "deleted_at", "task=todo"}, set(document["reader"]["needs"]))
        self.assertLessEqual(set(document["reader"]["needs"]), readers.supported())
        self.use(FakeGitHub(), "other")
        portability.import_notes(self.file, apply=True)
        self.assertEqual(self.export("again.json")["notes"], document["notes"])

    def test_an_older_reader_names_what_it_lacks(self):
        key = self.library()
        self.export()
        fields = {k: v for k, v in portability.OPTIONAL.items() if k != "due_time"}
        names = {k: v for k, v in activity.NAMES.items() if k != "cli"}
        for lacks, older in (("due_time", patch.object(portability, "OPTIONAL", fields)), ("a value of by", patch.object(activity, "NAMES", names))):
            with self.subTest(lacks), older:
                found = self.check()
                self.assertEqual((found["result"], found["unsupported"], found["can_restore"]), ("needs a newer version", [lacks], 1))
                self.assertEqual([(n["id"], n["unsupported"]) for n in found["newer_notes"]], [(key, [lacks])])
                self.assertIn("Update second-brain-github", found["advice"])
                self.assertIn("restart", found["advice"])

    def test_files_from_before_the_header(self):
        self.file.write_text(RELEASED, "utf-8")
        self.assertEqual(self.check()["result"], "can be restored")
        self.library()
        document = self.export()
        del document["reader"]
        self.write(document)
        self.assertEqual(self.check()["result"], "can be restored")
        self.assertEqual(self.counts(self.load(False)), [0, 2, 0, 0])
        document["notes"][0]["mood"] = CANARY
        self.write(document)
        self.assertEqual((self.check()["result"], self.check()["unsupported"]), ("needs a newer version", ["mood"]))

    def test_unknown_fields_and_damage_are_told_apart(self):
        self.library()
        clean = self.export()

        def changed(change):
            document = json.loads(json.dumps(clean))
            note = next(n for n in document["notes"] if n.get("task"))
            change(note)
            self.write(document)
            found = self.check()
            return found["result"], found.get("unsupported"), len(found.get("newer_notes", [])), len(found.get("damaged_notes", []))

        newer, broken = "needs a newer version", "damaged"
        for change, expected in (
                (lambda n: n.update({f"{CANARY} is here!": 1}), (newer, ["a field with an unusual name"], 1, 0)),
                (lambda n: n["history"][-1].update(mood=1), (newer, ["mood in the history"], 1, 0)),
                (lambda n: n["history"][-1]["before"].update(mood=1), (newer, ["mood"], 1, 0)),
                (lambda n: n.update(status=CANARY), (newer, ["a value of status"], 1, 0)),
                (lambda n: n.update(links=[dict(target="a" * 32, type=CANARY)]), (newer, ["a value of link"], 1, 0)),
                (lambda n: n.update(repeat=dict(every=CANARY)), (newer, ["a value of repeat"], 1, 0)),
                (lambda n: n.update(due=5), (broken, None, 0, 1)),
                (lambda n: n.pop("text"), (broken, None, 0, 1)),
                (lambda n: n.update(id="x"), (broken, None, 0, 1)),
                (lambda n: n.update(mood=1, due=5), (broken, ["mood"], 0, 1)),
                (lambda n: (n.update(mood=1), n["history"][-1].update(at="x")), (broken, ["mood"], 0, 1))):
            result, unsupported, later, wrong = changed(change)
            with self.subTest(expected):
                if expected[0] == broken:
                    unsupported, expected = None, (broken, None, *expected[2:])
                self.assertEqual((result, unsupported, later, wrong), expected)

    def test_the_line_of_a_note_and_of_the_damage(self):
        self.library()
        for name in ("notes.json", "notes.jsonl"):
            with self.subTest(name):
                path = self.folder / name
                portability.export_notes(path)
                lines = path.read_text("utf-8").split("\n")
                document = portability.parse("\n".join(lines))
                document["notes"][1]["due"] = 5
                document["sha256"] = hashlib.sha256(portability.canonical(document["notes"])).hexdigest()
                if name.endswith("l"):
                    text = "\n".join(json.dumps(r) for r in ({k: v for k, v in document.items() if k != "notes"}, *document["notes"]))
                else:
                    text = store.dump(document)
                path.write_text(text, "utf-8")
                line = self.check(path)["damaged_notes"][0]["line"]
                at = 3 if name.endswith("l") else [n for n, t in enumerate(text.split("\n"), 1) if t == "    {"][1]
                self.assertEqual(line, at)
                cut = text[:len(text) - 60]
                path.write_text(cut, "utf-8")
                found = self.check(path)
                self.assertEqual((found["result"], found["line"]), ("damaged", cut.count("\n") + 1))
        self.file.write_bytes(b"{\n\xff")
        self.assertEqual(self.check()["line"], 2)

    def test_the_header_names_the_version_but_never_vouches(self):
        self.library()
        clean = self.export()

        def checked(**reader):
            document = json.loads(json.dumps(clean))
            document["reader"].update(reader)
            self.write(document)
            return self.check()

        found = checked(version="9.1.0", needs=["colour"])
        self.assertEqual((found["result"], found["unsupported"]), ("needs a newer version", ["colour"]))
        self.assertIn("version 9.1.0", found["advice"])
        # A version is only repeated when it is one, and only when it is newer.
        for given in (f"9 {CANARY}", readers.version(), "0.0.1", 9, None):
            self.assertRegex(checked(version=given, needs=["colour"])["advice"], "^Update second-brain-github. The file needs a newer state")
        self.assertEqual(checked(needs=[f"a_{'b' * n}" for n in range(30)])["unsupported"][-1], "10 more")
        self.assertEqual(checked(manifest=2)["result"], "needs a newer version")
        self.assertEqual(checked(needs="x")["result"], "needs a newer version")
        document = json.loads(json.dumps(clean))
        document["notes"][0]["mood"] = 1
        self.write(document)
        self.assertEqual(self.check()["unsupported"], ["mood"])
        self.write(dict(clean, version=2))
        self.assertEqual(self.check()["result"], "needs a newer version")
        self.write(dict(clean, sha256="0" * 64), seal=False)
        self.assertEqual(self.check()["result"], "damaged")

    def test_what_an_import_leaves_out_is_said(self):
        decisions.add_standing_instruction("Say please", "home", ["letter"])
        self.export()
        self.assertEqual(self.check()["instructions_to_confirm_again"], 1)

    def test_command(self):
        self.library()
        document = self.export()

        def run():
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as problems:
                return cli.main(["check_backup", str(self.file), "--json"]), out.getvalue() + problems.getvalue()

        self.assertEqual(run()[0], 0)
        document["notes"][0]["mood"] = CANARY
        self.write(document)
        code, said = run()
        self.assertEqual((code, json.loads(said)["result"]), (3, "needs a newer version"))
        self.file.write_text('{"a": 1}')
        self.assertEqual(run()[0], 1)


if __name__ == "__main__":
    unittest.main()
