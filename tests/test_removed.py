"""A copy laid out as setup does it, with a fake GitHub, that is removed or updated while its server runs."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Reads one command per line, as a server does, and answers with one line.
SERVER = """import json, shutil, sys
from pathlib import Path
sys.path[:0] = [sys.argv[1], sys.argv[2]]
import brain, dashboard, http_api, store
from starlette.testclient import TestClient
from test_brain import FakeGitHub
github = FakeGitHub()
real, store.api = store.api, github.api
page = TestClient(dashboard.app, base_url=f"http://{dashboard.ADDRESS}")
def uninstall(root):
    # In the order of uninstall in lib/cli.js.
    shutil.rmtree(root / "versions")
    (root / "config.json").unlink()
    shutil.rmtree(root.parent / ".cache/second-brain-github")
def ask(action):
    headers = {"origin": f"http://{dashboard.ADDRESS}", "x-brain-token": dashboard.TOKEN}
    return page.post("/api", json=dict(action="detail", id=action), headers=headers).text
def run(command, value):
    if command == "remove_during_write":
        github.before_commit = lambda root=Path(value): uninstall(root)
        command, value = "save", "late"
    if command == "cache":
        store.write_cache("user/notes", "x", {})
    return dict(save=lambda: brain.remember(value), read=lambda: [r["text"] for r in brain.list_recent()],
                page=lambda: ask(value), http=lambda: http_api.config() and "answered", cache=lambda: "tried",
                quota=lambda: real("rate_limit"))[command]()
assert store.__file__.startswith(sys.argv[1]), store.__file__
print("ready", flush=True)
for line in sys.stdin:
    try:
        out = run(*json.loads(line))
    except Exception as error:
        out = f"error: {error}"
    print(json.dumps(out), flush=True)
"""


class RemovedTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.root, self.cache = self.home / ".second-brain-github", self.home / ".cache/second-brain-github"
        self.version = self.root / "versions/1.0.0"
        self.tests = self.home / "tests"
        self.tests.mkdir()
        shutil.copy(ROOT / "tests/test_brain.py", self.tests)

    def install(self, target):
        target.mkdir(parents=True)
        for name in json.loads((ROOT / "package.json").read_text("utf-8"))["files"]:
            if name.endswith((".py", ".html", ".toml", ".json")):
                shutil.copy(ROOT / name, target)

    def start(self, folder):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("BRAIN_", "GH_"))}
        self.server = subprocess.Popen([sys.executable, "-B", "-c", SERVER, str(folder), str(self.tests)], text=True,
                                       cwd=self.home, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       env=dict(env, HOME=str(self.home), USERPROFILE=str(self.home), BRAIN_REPO="user/notes"))

        def stop():
            self.server.stdin.close()
            self.server.wait(20)
            self.server.stdout.close()
        self.addCleanup(stop)
        self.assertEqual(self.server.stdout.readline(), "ready\n")

    def ask(self, command, value=""):
        self.server.stdin.write(json.dumps([command, value]) + "\n")
        self.server.stdin.flush()
        return json.loads(self.server.stdout.readline())

    def set_up(self):
        self.install(self.version)
        (self.root / "config.json").write_text("{}")
        self.start(self.version)
        self.ask("save", "secret plan")
        self.assertTrue(any(self.cache.iterdir()))

    def uninstall(self):
        # In the order of uninstall in lib/cli.js.
        shutil.rmtree(self.root / "versions")
        (self.root / "config.json").unlink()
        shutil.rmtree(self.cache)

    def test_a_removed_installation_stops_and_leaves_no_copy(self):
        self.set_up()
        self.uninstall()
        for command in ("read", "save", "page", "http", "quota"):
            with self.subTest(command):
                answer = self.ask(command, "more")
                self.assertIn("was removed from this computer", answer)
                self.assertNotIn("secret", answer)
        self.assertEqual(self.ask("cache"), "tried")
        self.assertFalse(self.cache.exists())
        # The old process may hold another account than the new setup.
        self.install(self.version)
        (self.root / "config.json").write_text("{}")
        self.assertIn("was removed", self.ask("read"))

    def test_a_write_that_was_running_leaves_no_copy(self):
        self.set_up()
        self.ask("remove_during_write", str(self.root))
        self.assertFalse(self.version.exists())
        self.assertEqual([p.name for p in self.cache.rglob("*")] if self.cache.exists() else [], [])

    def test_an_update_keeps_answering(self):
        self.set_up()
        self.install(self.root / "versions/1.1.0")
        self.assertEqual(self.ask("read"), ["secret plan"])
        shutil.rmtree(self.version)
        self.ask("save", "after the update")
        self.assertEqual(sorted(self.ask("read")), ["after the update", "secret plan"])

    def test_a_source_checkout_needs_no_setup(self):
        folder = self.home / "versions/second-brain-github"
        self.install(folder)
        self.start(folder)
        self.ask("save", "note")
        shutil.rmtree(folder)
        self.assertEqual(self.ask("read"), ["note"])


if __name__ == "__main__":
    unittest.main()
