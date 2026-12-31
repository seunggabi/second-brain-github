import json
import re
import subprocess
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import activity
import brain
import cli
import store
from test_brain import RepositoryTest

PLANTED = ("PLANTnote text", "PLANTproject", "ghp_" + "PLANT" * 8, "PLANT-query")


class ActivityTest(RepositoryTest):
    def rows(self, **filters):
        return cli.show_activity(**dict(since="", operation="", result="", redact=False, keep_days=None) | filters)

    def log(self):
        return store.activity_path().read_text("utf-8")

    def test_writes_and_failures_without_any_content(self):
        key = brain.remember(PLANTED[0], PLANTED[1], tags=["PLANTtag"])["id"]
        brain.recall(PLANTED[3])
        with self.assertRaises(ValueError):
            brain.remember(PLANTED[2])
        brain.forget(key)
        with self.assertRaises(ValueError):
            brain.forget(key)
        self.github.visibility = "PUBLIC"
        with self.assertRaises(ValueError):
            brain.remember(PLANTED[0])
        self.github.visibility = "PRIVATE"
        with patch.object(store, "repository_info", side_effect=store.NotFound("PLANT user/notes")), \
                self.assertRaises(ValueError):
            brain.remember(PLANTED[0])
        self.assertEqual([(r["operation"], r["result"]) for r in self.rows()], [
            ("Save memory", "ok"), ("Save memory", "refused"), ("Move memory to trash", "ok"),
            ("Move memory to trash", "refused"),
            ("Save memory", "refused"), ("Save memory", "denied")])
        self.assertEqual(self.rows()[0]["ids"], [key])
        for bad in ("PLANT", "user/notes"):
            self.assertNotIn(bad, self.log())
        self.assertEqual(len(self.rows(result="denied")), 1)
        self.assertEqual(len(self.rows(operation="Save memory", since="2000-01-01")), 4)
        self.assertEqual(self.rows(since="9999"), [])
        self.assertEqual(self.rows(redact=True)[0]["ids"], 1)

    def test_old_rows_expire_and_can_be_deleted(self):
        brain.remember("one")
        path, old = store.activity_path(), self.rows()[0]
        old["at"] = (datetime.now(timezone.utc) - timedelta(days=activity.KEEP_DAYS + 1)).isoformat()
        activity.replace(path, [old])
        brain.remember("two")
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.rows(keep_days=0), [])

    def test_a_log_that_cannot_be_written_does_not_fail_the_write(self):
        store.activity_path().mkdir(parents=True)
        self.assertTrue(brain.remember("one")["id"])
        with self.assertRaises(OSError):
            activity.replace(store.activity_path(), [])
        self.assertEqual(list(store.activity_path().parent.glob("tmp*")), [])

    def test_a_damaged_full_log_does_not_make_a_write_look_failed(self):
        store.activity_path().parent.mkdir(parents=True, exist_ok=True)
        store.activity_path().write_text("[" * 200_000 + "\n" + "x" * activity.SIZE_LIMIT + "\n")
        self.assertTrue(brain.remember("one")["id"])
        self.assertEqual(len(self.rows()), 1)

    def test_the_file_is_private_and_wrong_rows_and_dates_are_refused(self):
        brain.remember("one")
        path = store.activity_path()
        path.chmod(0o644)
        brain.remember("two")
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        with open(path, "a") as file:
            for row in (dict(at=1, actor="cli", operation="x", result="ok", ids=[]),
                        dict(at="9", actor="cli", operation="x", result="ok", ids="all")):
                file.write(json.dumps(row) + "\n")
        self.assertEqual(len(self.rows(redact=True)), 2)
        for since in ("yesterday", "2026-13-01"):
            with self.subTest(since), self.assertRaisesRegex(ValueError, "since must be a real date"):
                self.rows(since=since)

    def test_every_operation_of_the_code_has_a_name_in_the_log(self):
        source = "".join(p.read_text("utf-8") for p in Path(__file__).parent.glob("*.py")
                         if not p.name.startswith(("test_", "check_")))
        used = re.findall(r'(?:mutate\(\w+, |bulk\(\w+, \w+, |edit\(\w+, [\w"]+, )"([^"]+)"', source)
        self.assertGreater(len(used), 12)
        self.assertEqual(set(used) - set(activity.OPERATIONS), set())


if __name__ == "__main__":
    unittest.main()
