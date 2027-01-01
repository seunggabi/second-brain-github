"""The tests. Importing this package lets them import the program from src/ and gives them a home of their own."""
import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path


def own_home():
    """Point the home folder, and every variable that names a folder of the user, away from the real one."""
    # A process that a test started keeps the folders that the test gave it.
    if os.environ.get("SBG_TEST_HOME") == os.path.expanduser("~") or sys.argv[:1] == ["-c"]:
        return
    # What the tests only read or download stays where it is.
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    os.environ.setdefault("HF_HUB_CACHE", str(Path(os.environ.get("HF_HOME") or cache / "huggingface") / "hub"))
    if os.name != "nt":  # Windows finds both through LOCALAPPDATA, which stays.
        browsers = Path.home() / "Library/Caches" if sys.platform == "darwin" else cache
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(browsers / "ms-playwright"))
        os.environ.setdefault("UV_CACHE_DIR", str(cache / "uv"))
    home = os.path.realpath(tempfile.mkdtemp(prefix="second-brain-home-"))
    # Only the process that made the folder deletes it: a forked child runs the same handlers.
    atexit.register(lambda maker=os.getpid(): os.getpid() == maker and shutil.rmtree(home, ignore_errors=True))
    for name in list(os.environ):
        if name.startswith("BRAIN_") or name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "COPILOT_HOME", "GH_CONFIG_DIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"):
            del os.environ[name]
    os.environ.update(HOME=home, USERPROFILE=home, SBG_TEST_HOME=home)


own_home()
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
