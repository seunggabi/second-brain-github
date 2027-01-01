import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import preferences

ROOT = Path(__file__).resolve().parents[1]


def snapshot(folder):
    return {str(p.relative_to(folder)): p.read_bytes() if p.is_file() else None for p in folder.rglob("*")}


class HomeTest(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("SBG_PROBE"), "run by the test below")
    def test_writes_settings(self):
        marked = os.environ["SBG_PROBE"]
        self.assertEqual({k: v for k, v in os.environ.items() if marked in v and k != "SBG_PROBE"}, {})
        preferences.change("snippet_length", 100, apply=True)

    def test_a_run_leaves_the_home_folder_as_it_was(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = Path(folder.name).resolve()
        for name in (".second-brain-github", ".cache/second-brain-github", "claude"):
            (home / name).mkdir(parents=True)
            (home / name / "mine.json").write_text('{"mine": true}')
        before = snapshot(home)
        # As a developer starts it: folder variables that point into their home, and an old marker of their own.
        env = dict(os.environ, SBG_TEST_HOME="1", SBG_PROBE=str(home))
        env.update({name: str(home) for name in (
            "HOME", "USERPROFILE", "CLAUDE_CONFIG_DIR", "CODEX_HOME", "COPILOT_HOME", "GH_CONFIG_DIR", "XDG_CONFIG_HOME",
            "XDG_DATA_HOME", "XDG_STATE_HOME", "BRAIN_ANYTHING")}, BRAIN_CACHE_DIR=str(home / ".cache/second-brain-github"))
        done = subprocess.run([sys.executable, "-m", "unittest", "tests.test_home.HomeTest.test_writes_settings"],
                              cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("skipped", done.stderr)
        self.assertEqual(snapshot(home), before)

    @unittest.skipUnless(hasattr(os, "fork"), "needs os.fork")
    def test_a_forked_child_leaves_the_folder_of_its_parent(self):
        code = ("import os, sys, tests\npid = os.fork()\nif not pid:\n    sys.exit(0)\n"
                "os.waitpid(pid, 0)\nprint(os.path.isdir(os.environ['HOME']))")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        # From standard input: a child started with -c would keep this home and make no folder.
        done = subprocess.run([sys.executable, "-"], input=code, cwd=ROOT, capture_output=True, text=True, timeout=60,
                              env=dict({k: v for k, v in os.environ.items() if k != "SBG_TEST_HOME"},
                                       HOME=folder.name, USERPROFILE=folder.name))
        self.assertEqual(done.stdout, "True\n", done.stderr)
