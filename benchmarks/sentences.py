"""Measure two guesses with sentences that were written before their words were changed.

Run: uv run python benchmarks/sentences.py [--work]. --work names the sentences of the first half that are wrong.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import dates  # noqa: E402
import digest  # noqa: E402

WRITTEN, STALE_ON, DUE_ON = "2026-06-01T12:00:00+00:00", "2026-12-18", "2027-01-01"


def halves():
    """Return {(kind, half): [(whether it should be named, sentence)]}. Every second sentence of a group is measured only."""
    found, kind, wanted, count = {}, "", False, 0
    for line in (Path(__file__).parent / "sentences.txt").read_text("utf-8").splitlines():
        if group := re.fullmatch(r"\[(\w+) (yes|no) \w+\]", line):
            kind, wanted, count = group[1], group[2] == "yes", 0
        elif line and not line.startswith("#"):
            found.setdefault((kind, "measured" if count % 2 else "work"), []).append((wanted, line))
            count += 1
    return found


def named(kind, text):
    if kind == "due":
        return bool(dates.certain(text, DUE_ON))
    row = dict(id="1", text=text, project="p", tags=[], status="active", source="", links=[], history=[], revision=1, created_at=WRITTEN)
    return "likely_to_change" in digest.stale_reasons(None, row, STALE_ON)


def result(kind, half):
    """Return (named rightly, of how many, named wrongly, of how many)."""
    pairs = halves()[kind, half]
    good, bad = ([named(kind, text) for wanted, text in pairs if wanted is side] for side in (True, False))
    return sum(good), len(good), sum(bad), len(bad)


if __name__ == "__main__":
    for (kind, half), pairs in halves().items():
        right, of, wrong, among = result(kind, half)
        print(f"{kind} {half}: {right} of {of} named that should be, {wrong} of {among} that should not")
        if half == "work" and "--work" in sys.argv:
            print(*(f"  {'missed' if wanted else 'wrong'}: {text}" for wanted, text in pairs if named(kind, text) != wanted), sep="\n")
