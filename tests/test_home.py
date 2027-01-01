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
        preferences.change("snippet_length", 100, apply=True)

    def test_a_run_leaves_the_home_folder_as_it_was(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = Path(folder.name).resolve()
        for name in (".second-brain-github", ".cache/second-brain-github", "claude"):
            (home / name).mkdir(parents=True)
            (home / name / "mine.json").write_text('{"mine": true}')
        before = snapshot(home)
        # As a developer starts it: no marker, and folder variables that point into their home.
        env = {k: v for k, v in os.environ.items() if k != "SBG_TEST_HOME"}
        env.update(HOME=str(home), USERPROFILE=str(home), SBG_PROBE="1", CLAUDE_CONFIG_DIR=str(home / "claude"),
                   BRAIN_CACHE_DIR=str(home / ".cache/second-brain-github"))
        done = subprocess.run([sys.executable, "-m", "unittest", "tests.test_home.HomeTest.test_writes_settings"],
                              cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("skipped", done.stderr)
        self.assertEqual(snapshot(home), before)
