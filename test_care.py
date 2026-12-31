import json
import os
import unittest

import brain
import care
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


if __name__ == "__main__":
    unittest.main()
