import os
import tempfile
import unittest
from unittest.mock import patch

import brain
import cli
import device
import outbox
import store
from tests.test_brain import RepositoryTest


class DeviceTest(RepositoryTest):
    def setUp(self):
        super().setUp()
        self.folders = {}
        for name in ("laptop", "desktop"):
            folder = tempfile.TemporaryDirectory()
            self.addCleanup(folder.cleanup)
            self.folders[name] = folder.name
        self.compared, api = "ahead", store.api
        for item in (patch.object(store, "api", lambda path, *a, **k: self.compare() if "/compare/" in path else api(path, *a, **k)),
                     patch.object(outbox, "waiting", lambda: self.kept)):
            item.start()
            self.addCleanup(item.stop)
        self.kept = []

    def compare(self):
        if isinstance(self.compared, Exception):
            raise self.compared
        return dict(status=self.compared)

    def on(self, name):
        return patch.dict(os.environ, BRAIN_CACHE_DIR=self.folders[name])

    def state(self, name):
        with self.on(name):
            return device.state()

    def test_two_devices_show_their_own_revision_and_looking_changes_nothing(self):
        with self.on("laptop"):
            brain.remember("one")
            store.load()
        self.assertEqual(self.state("desktop")["state"], "unknown")
        with self.on("desktop"):
            store.load()
            brain.remember("two")
            store.load()
        commits, was = self.github.commits, self.state("laptop")
        self.assertEqual((was["state"], self.state("desktop")["state"]), ("behind", "current"))
        self.assertEqual(was["revision_on_github"], self.state("desktop")["revision"])
        again = self.state("laptop")
        self.assertEqual([again[k] for k in ("revision", "last_read")], [was[k] for k in ("revision", "last_read")])
        self.assertEqual(self.github.commits, commits)

    def test_offline_diverged_and_unknown_differ(self):
        with self.on("laptop"):
            store.load()
            mine = device.state()["revision"]
            with patch.object(store, "repository_info", side_effect=store.Offline("away")):
                found = device.state()
            self.assertEqual((found["state"], found["revision"]), ("offline", mine))
            self.assertNotIn("revision_on_github", found)
        with self.on("desktop"):
            brain.remember("an edit while the laptop is away")
        # What store.api raises for HTTP 404.
        gone = RuntimeError("GitHub request failed.")
        gone.missing = True
        for self.compared, wanted in (("ahead", "behind"), ("diverged", "diverged"), (gone, "diverged"), (store.Offline("away"), "unknown")):
            self.assertEqual(self.state("laptop")["state"], wanted)

    def test_the_count_is_of_now_and_holds_no_text_or_path(self):
        with self.on("laptop"):
            store.load()
        self.assertEqual(self.state("laptop")["not_sent"], 0)
        self.kept = [dict(state="waiting", text="PRIVATE"), dict(state="excluded"), dict(state="elsewhere")]
        found = self.state("laptop")
        self.assertEqual(found["not_sent"], 1)
        self.assertNotIn("PRIVATE", str(found))
        self.assertNotIn(self.folders["laptop"], str(found))

    def test_lost_access_shows_only_the_error_and_clearing_removes_the_record_here_only(self):
        for name in self.folders:
            with self.on(name):
                store.load()
        with self.on("laptop"):
            with patch.object(store, "repository_info", side_effect=store.NotFound("no access")), self.assertRaises(store.NotFound):
                device.state()
            self.assertEqual(cli.main(["check_cache", "--clear", "--json"]), 0)
            self.assertEqual(device.state()["state"], "unknown")
        self.assertEqual(self.state("desktop")["state"], "current")


if __name__ == "__main__":
    unittest.main()
