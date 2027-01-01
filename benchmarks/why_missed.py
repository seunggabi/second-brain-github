"""Say why the search misses notes of the open half of benchmarks/untuned. The closed half is never read here.

Run: uv run python benchmarks/why_missed.py. The search model must be cached.
"""
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "benchmarks"), str(ROOT / "src")]
os.environ["HF_HUB_OFFLINE"] = "1"
import brain  # noqa: E402
import untuned  # noqa: E402


def korean(text):
    return bool(re.search("[가-힣]", text))


def cause(meaning, final):
    """Name what happened to the right note, by its place by meaning alone and in the final list (None: left out as weak)."""
    if final and final <= 5:
        return "found in the first 5"
    if meaning <= 5:
        return "1 to 5 by meaning, " + ("pushed down by the merge" if final else "left out as weak")
    return next((f"{low} to {high} by meaning" for low, high in ((6, 10), (11, 30), (31, 100)) if meaning <= high), "beyond 100 by meaning")


def places():
    """Return for each question its group, and the place of the right note: by meaning, by meaning in its language, in the end."""
    sessions, questions = untuned.load("open")
    # Newest first, the order in which the store returns notes.
    notes = [dict(id=s["id"], text=s["text"], project="default", tags=[], links=[], status="active", created_at="2026-01-01T00:00:00+00:00")
             for s in reversed(sessions)]
    language, out = {n["id"]: korean(n["text"]) for n in notes}, []
    for q in questions:
        gold, asked = q["gold"][0], korean(q["text"])
        final, mode = brain.search(notes, q["text"], "", "hybrid", drop_weak=True)
        assert mode == "hybrid", "The search model is not cached."
        final = [r["id"] for r in final]
        meaning = [r["id"] for r in brain.search(notes, q["text"], "", "semantic")[0]]
        group = q["kind"] if q["kind"] != "cross" else "cross, Korean question" if asked else "cross, English question"
        out.append((group, meaning.index(gold) + 1, [k for k in meaning if language[k] == language[gold]].index(gold) + 1,
                    final.index(gold) + 1 if gold in final else None))
    return out


if __name__ == "__main__":
    found, table = places(), defaultdict(Counter)
    for group, meaning, _, final in found:
        table[cause(meaning, final)][group] += 1
    groups = list(dict.fromkeys(row[0] for row in sorted(found, key=lambda row: row[0])))
    print("open half", *[f"{g} ({sum(row[0] == g for row in found)})" for g in groups], sep=" | ")
    for name, counts in table.items():
        print(name, *[counts[g] for g in groups], sep=" | ")
    for title, at in (("in the first 5 by meaning alone", 1), ("the same, among notes in the language of the right note", 2)):
        print(title, *[f"{sum(row[at] <= 5 for row in found if row[0] == g) / sum(row[0] == g for row in found):.3f}" for g in groups], sep=" | ")
