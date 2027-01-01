"""Measure what a second search by the client can bring: the question in the other language, or once more in other words.

usage: python benchmarks/second_search.py print    the questions alone, for a writer who has not seen the notes
       python benchmarks/second_search.py score    needs benchmarks/second_search.txt with one line ID|second question for each
Only the open half of benchmarks/untuned is used: all questions across languages, and 30 Korean and 30 English ones, the
first by the SHA-256 of their ID. This choice was made before any second question was written.
"""
import hashlib
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "benchmarks"), str(ROOT / "src")]
os.environ["HF_HUB_OFFLINE"] = "1"
import compare_upstream  # noqa: E402
import untuned  # noqa: E402

WRITTEN, SAMPLE = ROOT / "benchmarks/second_search.txt", 30


def chosen():
    """Return the notes and the questions, each group in an order that says nothing about the topics."""
    notes, questions = untuned.load("open")
    questions.sort(key=lambda q: hashlib.sha256(q["id"].encode()).hexdigest())
    return notes, [q for kind in untuned.NAMES for q in [q for q in questions if q["kind"] == kind][:None if kind == "cross" else SAMPLE]]


def score():
    notes, questions = chosen()
    written = dict(line.split("|") for line in WRITTEN.read_text("utf-8").splitlines() if line and not line.startswith("#"))
    assert written.keys() == {q["id"] for q in questions}, "Each question needs exactly one second question."
    known = {n["id"]: n for n in notes}
    first = compare_upstream.score_here(known, questions)
    second = compare_upstream.score_here(known, [dict(q, text=written[q["id"]]) for q in questions])
    for kind, name in untuned.NAMES.items():
        rows = [(a["recall5"], a["recall10"], b["recall5"], max(a["recall5"], b["recall5"])) for a, b in zip(first, second, strict=True) if a["kind"] == kind]
        one, ten, two, both = (sum(column) / len(rows) for column in zip(*rows))
        print(f"{name} ({len(rows)}): first search {one:.3f}, second {two:.3f}, in the first 5 of one of them {both:.3f}. First 10 of the first search {ten:.3f}")


if __name__ == "__main__":
    if sys.argv[1:] == ["print"]:
        print(*[f"{q['id']}|{'translate' if q['kind'] == 'cross' else 'reword'}|{q['text']}" for q in chosen()[1]], sep="\n")
    elif sys.argv[1:] == ["score"]:
        score()
    else:
        sys.exit(__doc__)
