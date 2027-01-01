import importlib.util
import io
import json
import tarfile
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("inventory", ROOT / ".github/scripts/inventory.py")
inventory = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inventory)


class InventoryTest(unittest.TestCase):
    def test_every_locked_runtime_package_and_the_model_are_listed(self):
        document, review = inventory.inventory(ROOT, lambda name, version: "MIT")
        names = {c["name"] for c in document["components"]}
        # Platform packages count, although this computer may not install them.
        self.assertLessEqual({"mcp", "pywin32",
                              "model2vec-rs", "minishlab/potion-multilingual-128M"}, names)
        self.assertFalse({"playwright", "cryptography"} & names, "a development or removed package")
        locked = {p["name"] for p in tomllib.loads((ROOT / "uv.lock").read_text())["package"]}
        self.assertLessEqual(names - {"minishlab/potion-multilingual-128M"}, locked)
        self.assertEqual(review, [])

    def test_a_missing_license_and_a_new_model_revision_are_flagged(self):
        _, review = inventory.inventory(ROOT, lambda name, version: None if name == "mcp" else "MIT")
        self.assertEqual([r.split()[0] for r in review], ["mcp"])
        checked = inventory.MODEL_LICENSE
        self.addCleanup(setattr, inventory, "MODEL_LICENSE", checked)
        inventory.MODEL_LICENSE = ("0" * 40, "MIT")
        _, review = inventory.inventory(ROOT, lambda name, version: "MIT")
        self.assertEqual([r.split()[0] for r in review], ["minishlab/potion-multilingual-128M"])

    def test_an_archive_with_another_lockfile_or_bundled_files_fails(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "p.tgz"
            with tarfile.open(path, "w:gz") as archive:
                for name, data in {"uv.lock": b"other", "package.json": (ROOT / "package.json").read_bytes(),
                                   "node_modules/x/index.js": b""}.items():
                    info = tarfile.TarInfo(f"package/{name}")
                    info.size = len(data)
                    archive.addfile(info, io.BytesIO(data))
            self.assertEqual(inventory.archive_problems(path, ROOT),
                             ["uv.lock in the archive differs from the repository",
                              "third-party file in the archive: node_modules/x/index.js"])


if __name__ == "__main__":
    unittest.main()
