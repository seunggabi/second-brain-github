"""Offline bundle and model comparison with tiny models made here. Nothing is downloaded."""
import hashlib
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from huggingface_hub import constants
from tokenizers import Tokenizer, models, pre_tokenizers

import brain
import bundle
from tests.test_brain import RepositoryTest


def make_model(folder, dimensions, license=None, sentences=()):
    """Write a real model2vec model whose vectors depend only on the words."""
    words = ["[UNK]", *sorted({w for text in (*sentences, "car engine oil")
                               for w in text.lower().split()})]
    folder.mkdir()
    tokenizer = Tokenizer(models.WordLevel({w: i for i, w in enumerate(words)}, unk_token="[UNK]"))
    tokenizer.pre_tokenizer = pre_tokenizers.WhitespaceSplit()
    tokenizer.save(str(folder / "tokenizer.json"))
    (folder / "config.json").write_text(json.dumps(dict(normalize=True)))
    values = [hashlib.sha256(f"{w}:{d}".encode()).digest()[0] - 127.5 for w in words for d in range(dimensions)]
    header = json.dumps(dict(embeddings=dict(dtype="F32", shape=[len(words), dimensions],
                                             data_offsets=[0, 4 * len(values)]))).encode()
    (folder / "model.safetensors").write_bytes(
        struct.pack("<Q", len(header)) + header + struct.pack(f"<{len(values)}f", *values))
    if license:
        (folder / "README.md").write_text(f"---\nlicense: {license}\n---\n")
    return folder


class ModelTest(RepositoryTest):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.model = make_model(self.folder / "tiny", 8, "apache-2.0")
        hashes = {name: hashlib.sha256((self.model / name).read_bytes()).hexdigest() for name in brain.MODEL_FILES}
        for item in (patch.dict(brain.MODEL_SHA256, hashes), patch.object(constants, "HF_HUB_CACHE",
                                                                         str(self.folder / "hub"))):
            item.start()
            self.addCleanup(item.stop)
        brain.embedding_model.cache_clear()
        self.addCleanup(brain.embedding_model.cache_clear)

    def block_network(self):
        """Any download or connection fails the test."""
        for item in (patch("huggingface_hub.snapshot_download", side_effect=AssertionError("download")),
                     patch("socket.socket.connect", side_effect=AssertionError("connect"))):
            item.start()
            self.addCleanup(item.stop)

    def test_export_import_and_vector_search_without_a_network(self):
        with self.assertRaisesRegex(ValueError, "not on this computer"):
            bundle.export(self.folder / "out")
        bundle.install(self.seed_bundle())
        self.block_network()
        brain.embedding_model.cache_clear()
        self.assertEqual(brain.embed(["car engine oil"]).shape, (1, 8))
        key = brain.remember("car engine oil")["id"]
        with patch.object(brain, "model_state", return_value="ready"):
            found = brain.search_memories("car engine oil", mode="semantic")
        self.assertEqual(found[0]["id"], key)
        self.assertEqual(bundle.export(self.folder / "again")["revision"], brain.MODEL_REVISION)

    def seed_bundle(self):
        out = self.folder / "bundle"
        out.mkdir()
        for name in brain.MODEL_FILES:
            (out / name).write_bytes((self.model / name).read_bytes())
        (out / bundle.MANIFEST).write_text(json.dumps(bundle.manifest()))
        return out

    def test_a_damaged_bundle_says_what_to_do_and_installs_nothing(self):
        out = self.seed_bundle()
        for name, content, message in (("config.json", b"{}", "config.json in the bundle is damaged"),
                                       ("manifest.json", b"[]", "another model revision"),
                                       ("manifest.json", b"{", "missing or unreadable")):
            old = (out / name).read_bytes()
            (out / name).write_bytes(content)
            with self.subTest(name), self.assertRaisesRegex(ValueError, message + ".*model_export"):
                bundle.install(out)
            (out / name).write_bytes(old)
        (out / "tokenizer.json").unlink()
        with self.assertRaisesRegex(ValueError, "tokenizer.json is missing"):
            bundle.install(out)
        self.assertFalse((self.folder / "hub").exists())

    def test_an_export_into_the_model_folder_itself_is_refused(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(brain, "cached_model", return_value=folder):
            with self.assertRaisesRegex(ValueError, "already holds"):
                bundle.export(folder)


if __name__ == "__main__":
    unittest.main()
