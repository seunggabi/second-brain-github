"""Run each test file in its own process, several at once, and `npm test` next to them: python -m tests.run_all

`python -m unittest` runs the same tests one after the other. CI uses this because that took 13 minutes on macOS.
"""
import concurrent.futures
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
# These take longest, so they start first. A name that is missing here only costs time.
SLOW = ("npm", "test_share", "test_calendar_import", "test_hook", "test_gate", "test_mail", "test_brain", "test_profiles",
        "test_contract", "test_portability")
LIMIT = 900


def run(name):
    command = [shutil.which("npm"), "test"] if name == "npm" else [sys.executable, "-m", "unittest", "-v", f"tests.{name}"]
    # Importing this package made a home folder for this process. Without its mark each file makes its own.
    env = {k: v for k, v in os.environ.items() if k != "SBG_TEST_HOME"}
    began = time.monotonic()
    try:
        done = subprocess.run(command, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              timeout=LIMIT)
        code, said = done.returncode, done.stdout
    except subprocess.TimeoutExpired as late:
        code, said = 1, (late.stdout or b"") + f"\nstopped after {LIMIT} seconds".encode()
    return name, code, said.decode(errors="replace"), time.monotonic() - began


def main():
    names = sorted(p.stem for p in (ROOT / "tests").glob("test_*.py"))
    names.append("npm")
    names.sort(key=lambda n: SLOW.index(n) if n in SLOW else len(SLOW))
    failed, tests = [], 0
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as pool:
        for job in concurrent.futures.as_completed([pool.submit(run, n) for n in names]):
            name, code, said, seconds = job.result()
            count = re.search(r"^Ran (\d+) tests?", said, re.MULTILINE)
            tests += int(count[1]) if count else 0
            # A file that runs nothing would otherwise pass unseen.
            if code or name != "npm" and not count:
                failed.append(name)
                print(f"::group::FAILED {name}\n{said}\n::endgroup::")
            print(f"{'FAILED' if name in failed else 'ok':6} {seconds:5.0f}s {name} {count[0] if count else ''}", flush=True)
    print(f"{len(names) - 1} files, {tests} Python tests, and npm test. Failed: {', '.join(sorted(failed)) or 'none'}")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
