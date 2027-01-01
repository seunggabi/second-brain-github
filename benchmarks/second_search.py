"""Measure what a second search by the client can bring: the question in the other language, or once more in other words.

usage: python benchmarks/second_search.py print    the questions alone, for a writer who has not seen the notes
       python benchmarks/second_search.py score    needs benchmarks/second_search.txt with one line ID|second question for each
Only the open half of benchmarks/untuned is used: all questions across languages, and 30 Korean and 30 English ones, the
first by the SHA-256 of their ID. This choice was made before any second question was written.

What is reported, fixed before the second questions were there, and scored once:
- For each group the recall of the first search and of the second in the first 5, of both together (in the first 5 of either),
  and of the first search in the first 10. The last is the fair comparison: a client reads ten results in both cases.
- Both together against those ten: questions found more, lost, and p of the exact two-sided sign test.
- The sentence in `recall` has two halves. "In the other language" is judged on the questions across languages, "in other
  words" on the Korean and English ones together. A half stays only if both together find more than the ten results with
  p < 0.05, corrected for the two tests (Holm). Otherwise it goes, or becomes "ask for more results" if ten find more than five.
- A language model wrote the second questions, without the notes. Every question gets a second search here, also those that
  the first one answered. So this is the best case of a client that follows the sentence. No real client was tested.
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
    rows = [dict(kind=a["kind"], first=a["recall5"], ten=a["recall10"], second=b["recall5"], either=max(a["recall5"], b["recall5"]))
            for a, b in zip(first, second, strict=True)]
    halves = {"in the other language": ("cross",), "in other words": ("ko meaning", "en meaning")}
    for name, kinds in {**{name: (kind,) for kind, name in untuned.NAMES.items()}, **halves}.items():
        group = [r for r in rows if r["kind"] in kinds]
        share = {key: sum(r[key] for r in group) / len(group) for key in ("first", "second", "either", "ten")}
        wins, losses, p = compare_upstream.sign_test([r["either"] - r["ten"] for r in group])
        print(f"{name} ({len(group)}): first search {share['first']:.3f}, second {share['second']:.3f}, either {share['either']:.3f}, "
              f"first 10 of the first search {share['ten']:.3f}. Either against those 10: {wins} more, {losses} lost, p = {p:.4f}")
        halves |= {name: p if share["either"] > share["ten"] else 1} if name in halves else {}
    for (name, _), corrected in zip(halves.items(), untuned.holm(list(halves.values())), strict=True):
        print(f"\"{name}\": corrected p = {corrected:.4f}, {'stays' if corrected < 0.05 else 'goes'}")


if __name__ == "__main__":
    if sys.argv[1:] == ["print"]:
        print(*[f"{q['id']}|{'translate' if q['kind'] == 'cross' else 'reword'}|{q['text']}" for q in chosen()[1]], sep="\n")
    elif sys.argv[1:] == ["score"]:
        score()
    else:
        sys.exit(__doc__)
