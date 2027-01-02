"""Measure the peak memory of checking and reading a backup of made-up notes.

Run: uv run --locked python benchmarks/backup_memory.py [--src FOLDER] [NOTES ...]
--src: the src folder of another version, to compare with.
"""
import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

CALL = """import hashlib, resource, sys
sys.path.insert(0, sys.argv[1])
import portability, readers
start = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
found = readers.check_backup(sys.argv[3]) if sys.argv[2] == "check" else portability.read(sys.argv[3])
unit = 1 if sys.platform == "darwin" else 1024
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
print(round((peak - start) * unit / 1e6, 1), hashlib.sha256(repr(found).encode()).hexdigest()[:12])
"""


def write(path, number):
    """Write the lines that export writes for these notes."""
    rows = sorted((dict(id=hashlib.sha256(str(n).encode()).hexdigest()[:32], revision=1, project=f"project {n % 7}", text=f"made-up note {n} " + "some words " * 100,
                        tags=[], status="active", links=[], history=[], created_at="2026-01-31T10:00:00+00:00") for n in range(number)), key=lambda r: r["id"])
    checksum = hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    with open(path, "w", encoding="utf-8") as file:
        for row in [dict(format="second-brain-github-export", version=1, count=number, sha256=checksum), *rows]:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--src", default=str(Path(__file__).resolve().parents[1] / "src"))
    parser.add_argument("notes", nargs="*", type=int, default=[2000, 10000, 20000])
    given = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        for number in given.notes:
            path = Path(folder) / f"{number}.jsonl"
            write(path, number)
            for what in ("check", "read"):
                out = subprocess.run([sys.executable, "-c", CALL, given.src, what, str(path)], capture_output=True, text=True, check=True).stdout.split()
                print(f"{number} notes, {path.stat().st_size / 1e6:.1f} MB, {what}: {out[0]} MB more at the peak, result {out[1]}", flush=True)
