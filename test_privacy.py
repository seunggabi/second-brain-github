import json
import os
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import brain
import privacy
import store
from test_brain import RepositoryTest

SECRET = "ghp_" + "PLANT" * 8
PLANTED = (SECRET, "PLANT@example.com", "010-1234-5678", "PLANTtitle", "PLANTproject", "user/notes")


class PrivacyTest(RepositoryTest):
    def test_findings_name_places_and_never_values(self):
        row = dict(store.new_entry(f"my key {SECRET}", "PLANTproject"), tags=["mail PLANT@example.com"])
        self.github.files[store.entry_path(row["id"])] = store.dump(row)
        self.github.files["imports/PLANTtitle.md"] = "call 010-1234-5678\n"
        before, calls = dict(self.github.files), []

        def api(path, payload=None):
            calls.append((path, payload["query"] if payload else ""))
            return self.github.api(path, payload)
        with patch.object(store, "api", api):
            report = privacy.scan()
        found = {(f["file"], f["place"]): f["kinds"] for f in report["findings"]}
        self.assertEqual(found[store.entry_path(row["id"]), "text"], ["provider token"])
        self.assertEqual(found[store.entry_path(row["id"]), "tags[0]"], ["email address"])
        other = [k for k in found if k[0].startswith("another file, blob ")]
        self.assertEqual([found[k] for k in other], [["phone number"]])
        for bad in PLANTED:
            self.assertNotIn(bad, json.dumps(report))
        self.assertIn("Git history keeps every earlier version", report["guidance"][1])
        # Nothing is written, on GitHub or here, and only this repository is asked.
        self.assertEqual(self.github.files, before)
        self.assertFalse(any(query.startswith("mutation") for _, query in calls))
        self.assertTrue(all(path == "graphql" or path.startswith("repos/user/notes/") for path, _ in calls))
        self.assertEqual(list(Path(os.environ["BRAIN_CACHE_DIR"]).iterdir()), [])

    def test_a_long_line_without_spaces_is_fast(self):
        started = time.process_time()
        self.assertEqual(privacy.kinds("a" * 100_000), [])
        self.assertLess(time.process_time() - started, 3)
        self.assertEqual(privacy.kinds("write to first.last+x@example.com"), ["email address"])

    def test_phone_numbers_without_separators(self):
        for number in ("01012345678", "+821012345678"):
            self.assertEqual(privacy.kinds(f"call {number} now"), ["phone number"], number)
        self.assertEqual(privacy.kinds("order 20260101123456 and 12345678"), [])

    def test_the_original_format_and_a_clean_note(self):
        self.legacy("Walk every morning", f"my key {SECRET}")
        self.assertEqual(privacy.scan()["findings"], [dict(file="memories.json", place="[1].text", kinds=["provider token"])])


if __name__ == "__main__":
    unittest.main()
