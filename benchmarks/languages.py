"""Compare the search of two checkouts on the made-up questions of probe.txt, for Korean, English and across them.

usage: python benchmarks/languages.py BASE [CANDIDATE] [--download]
BASE and CANDIDATE are checkouts; CANDIDATE is this one if not given. No note of anybody is read. Without --download
the search model must be on this computer. Exit code 0: no language lost. 1: one did. 2: incomplete, nothing is judged.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "benchmarks/probe.txt"
# The Recall@5 of a language may fall by this much. 0: one answer lost in its first 5 fails, unless that language gains another.
DROP = 0.0
TOP = 5
GROUPS = {"ko": "Korean", "en": "English", "cross": "Question and note in different languages"}


def probe():
    """Return the notes as {ID: text} and the questions as (group, question, IDs of the notes that answer it)."""
    notes, questions, part = {}, [], ""
    for line in PROBE.read_text("utf-8").splitlines():
        if line.startswith("["):
            part = line
        elif line and not line.startswith("#"):
            if part == "[notes]":
                key, _, text = line.partition("|")
                notes[key] = text
            else:
                kind, question, answers = line.split("|")
                questions.append((kind.split()[0], question, answers.split()))
    return notes, questions


def rank(checkout, download):
    """Print the model and the order of every question, as the search of this checkout gives it. Runs in its own process."""
    sys.path.insert(0, str(Path(checkout).resolve() / "src"))
    import brain

    if download:
        from huggingface_hub import snapshot_download

        snapshot_download(brain.MODEL, revision=brain.MODEL_REVISION, allow_patterns=brain.MODEL_FILES)
    if not brain.cached_model():
        raise SystemExit("The search model is not on this computer.")
    brain.embedding_model()
    notes, questions = probe()
    rows = [dict(id=key, text=text, project="default", tags=[]) for key, text in notes.items()]
    orders = [[r["id"] for r in brain.rank(rows, question, "", "hybrid", True)] for _, question, _ in questions]
    print(json.dumps(dict(model=f"{brain.MODEL}@{brain.MODEL_REVISION}", orders=orders)))


def run(checkout, download):
    """Return what rank prints, or None. The program gets an empty home folder, so that both have the default settings."""
    with tempfile.TemporaryDirectory() as home:
        cache = os.environ.get("HF_HOME") or str(Path.home() / ".cache/huggingface")
        env = {k: v for k, v in os.environ.items() if not k.startswith("BRAIN_")}
        env.update(HOME=home, USERPROFILE=home, HF_HOME=cache, BRAIN_REPO="example/none", BRAIN_CACHE_DIR=home,
                   **({} if download else dict(HF_HUB_OFFLINE="1")))
        done = subprocess.run([sys.executable, __file__, "--rank", str(checkout), *(["--download"] if download else [])],
                              env=env, capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        print(done.stderr[-2000:], file=sys.stderr)
        return None
    return json.loads(done.stdout.splitlines()[-1])


def report(questions, base, candidate):
    """Return the report in Markdown and the exit code. base and candidate: what run gave."""
    title = "## Search by language"
    if not base or not candidate:
        missing = " and ".join(name for name, found in (("base", base), ("candidate", candidate)) if not found)
        return f"{title}\n\n**Incomplete:** the {missing} could not be run with the search model. Nothing is judged.", 2
    if base["model"] != candidate["model"]:
        return f"{title}\n\n**Incomplete:** the two use different models, {base['model']} and {candidate['model']}. Nothing is judged.", 2
    lines = [title, "", f"Model {base['model']}. Made-up notes and questions of benchmarks/probe.txt.", "",
             "| Group | Questions | Recall@5 base | Recall@5 candidate | Gains | Losses | Other rank changes |", "|---|---|---|---|---|---|---|"]
    changes, failed = [], []
    for group, name in GROUPS.items():
        totals, gains, losses, moved, count = [0.0, 0.0], 0, 0, 0, 0
        for number, (kind, question, answers) in enumerate(questions):
            if kind != group:
                continue
            count += 1
            places = [[order["orders"][number].index(a) + 1 if a in order["orders"][number] else None for a in answers]
                      for order in (base, candidate)]
            tops = [{a for a, place in zip(answers, found) if place and place <= TOP} for found in places]
            for side in (0, 1):
                totals[side] += len(tops[side]) / len(answers)
            gains += len(tops[1] - tops[0])
            losses += len(tops[0] - tops[1])
            if places[0] != places[1]:
                moved += tops[0] == tops[1]
                shown = ", ".join(f"{a}: {old or '-'} to {new or '-'}" for a, old, new in zip(answers, *places) if old != new)
                changes.append(f"- {name}: `{question}` ({shown})")
        if not count:
            return f"{title}\n\n**Incomplete:** no question for {name}. Nothing is judged.", 2
        old, new = (total / count for total in totals)
        if old - new > DROP + 1e-9:
            failed.append(name)
        lines.append(f"| {name} | {count} | {old:.3f} | {new:.3f} | {gains} | {losses} | {moved} |")
    lines += ["", f"**Lost: {', '.join(failed)}.**" if failed else "No language lost."]
    if changes:
        lines += ["", "Places of the answers that changed, `-` for not found:", "", *changes]
    return "\n".join(lines), 1 if failed else 0


def main(words):
    download = "--download" in words
    words = [w for w in words if w != "--download"]
    if words[:1] == ["--rank"]:
        return rank(words[1], download)
    if not 1 <= len(words) <= 2:
        raise SystemExit(__doc__)
    found = [run(checkout, download) for checkout in (words[0], words[1] if len(words) > 1 else ROOT)]
    text, code = report(probe()[1], *found)
    print(text)
    return code


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
