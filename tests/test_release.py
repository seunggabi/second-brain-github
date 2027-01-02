import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("check_package", Path(__file__).resolve().parents[1] / ".github/scripts/check_package.py")
check_package = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_package)

FILES = {name: b"/Users/YOU/notes" for name in check_package.REQUIRED | {"src/brain.py", "src/push_seal.cjs", "src/push_worker.js", "lib/cli.js", "bin/run.js"}}


class ReleaseCheckTest(unittest.TestCase):
    def test_complete_package_passes(self):
        self.assertEqual(check_package.check_files(FILES, set(FILES) | {"tests/test_brain.py"}), [])

    def test_the_explorer_page_is_allowed_and_required(self):
        self.assertIn("missing file: src/explorer.html",
                      check_package.check_files({k: v for k, v in FILES.items() if k != "src/explorer.html"}, set(FILES)))
        files = {**FILES, "src/explorer.html": b""}
        self.assertEqual(check_package.check_files(files, set(files)), [])

    def test_private_extra_and_missing_files_fail(self):
        files = {**FILES, "memories.json": b"[]", "src/test_x.py": b"", "src/brain.py": b"/Users/someone/brain"}
        del files["lib/cli.js"]
        problems = "\n".join(check_package.check_files(files, set(FILES) | {"src/store.py"}))
        for expected in ("unexpected file: memories.json", "unexpected file: src/test_x.py", "not tracked by Git: memories.json",
                         "src/brain.py contains a home directory path", "missing file: lib/cli.js", "missing file: src/store.py"):
            self.assertIn(expected, problems)

    def test_versions_and_names_must_agree(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "package.json").write_text(json.dumps(dict(name="x", version="1.0.0", mcpName="io/x")))
            server = dict(name="io/x", version="1.0.0", packages=[dict(identifier="x", version="1.0.0")])
            (root / "server.json").write_text(json.dumps(server))
            (root / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "1.0.0"\n')
            (root / "uv.lock").write_text('[[package]]\nname = "x"\nversion = "1.0.0"\n')
            (root / "CHANGELOG.md").write_text("## [1.0.0] - 2027-01-02\n")
            self.assertEqual(check_package.check_versions(root), [])
            server["packages"][0]["version"] = "0.9.0"
            (root / "server.json").write_text(json.dumps(server))
            (root / "CHANGELOG.md").write_text("## [1.0.0] - not published yet\n")
            self.assertEqual(len(check_package.check_versions(root)), 2)


if __name__ == "__main__":
    unittest.main()
