"""Put notes that exist together for a person. No model writes anything: notes are chosen, ordered, quoted and linked.

The kinds of cli.py report: guide, lessons, faq and compact. A summary that is saved is a digest draft with its sources.
"""
import hashlib
import json
import os
import re
from datetime import date, timedelta
from itertools import combinations

import activity
import brain
import decisions
import digest
import guard
import links
import organize
import returned
import store

# ---- shared ----

NEAR, NEAR_MEANING = 0.5, 0.85
NOT = re.compile(r"\b(?:not|never|no|avoid|don't|doesn't|without|stop)\b|않|말(?:고|것|자)|금지|없이", re.IGNORECASE)
NUMBERS = re.compile(r"\d+(?:\.\d+)*")


def notes_of(snapshot, name):
    """Return the confirmed notes of one project that may be shown, oldest first."""
    rows = [r for r in organize.permitted(snapshot).values() if brain.in_project(r, name) and r["status"] in ("active", "canonical")
            and not digest.is_digest(r) and not r.get("manual_only") and brain.is_current(r, brain.today())]
    return sorted(rows, key=lambda r: (r["created_at"], r["id"]))


def shown(row):
    """Return the whole text of a note with secrets masked, or a mark when it reads like orders."""
    text = row["text"]
    waits = digest.waits(text) if store.from_others(row) else digest.waits(text, row)
    return digest.NOT_SHOWN if waits else guard.redact(text)


def about(row):
    return dict(id=row["id"], revision=row["revision"], **({"from_others": True} if store.from_others(row) else {}))


def near(rows):
    """Return the pairs of places in rows that say about the same: shared words, or meaning when the local model is there."""
    words = [digest.words(r["text"]) for r in rows]
    vectors = brain.embed([r["text"] for r in rows]) if rows and brain.model_state() == "ready" else None
    return [(i, j) for i, j in combinations(range(len(rows)), 2)
            if len(words[i] & words[j]) > 1 and len(words[i] & words[j]) >= NEAR * len(words[i] | words[j])
            or vectors is not None and float(vectors[i] @ vectors[j]) >= NEAR_MEANING]


def groups(rows, pairs):
    """Return the rows that the pairs connect, each group in the order of rows."""
    group = list(range(len(rows)))
    for i, j in pairs:
        old, new = group[j], group[i]
        group = [new if g == old else g for g in group]
    return [[r for r, g in zip(rows, group) if g == first] for first in dict.fromkeys(group)]


def differ(a, b):
    """Tell whether two notes about the same may say different things: only one says not, or the numbers differ."""
    return bool(NOT.search(a)) != bool(NOT.search(b)) or NUMBERS.findall(a) != NUMBERS.findall(b)


def propose(name, rows, text, apply, seen, out):
    """Show a summary of rows. With apply and the value of the preview, save it as a digest that waits for the person."""
    mark = hashlib.sha256(json.dumps([text, [[r["id"], r["revision"]] for r in rows]]).encode()).hexdigest()[:16]
    out = dict(out, draft=text, seen=mark, applied=False)
    if not apply:
        return dict(out, next=f"Nothing was written. To save this draft for your review, run again with --apply --seen {mark}.")
    if seen != mark:
        raise ValueError("The notes changed since the preview, or --seen is missing. Read the preview again. Nothing was written.")
    saved = brain.save_digest(name, text, digest.FIRST_DAY, (date.fromisoformat(brain.today()) + timedelta(days=1)).isoformat(),
                              [brain.Source(id=r["id"], revision=r["revision"]) for r in rows])
    return dict(out, applied=True, id=saved["id"],
                next=f"It waits for you and is used only after: cli.py set_status {saved['id']} active. To take it back: cli.py forget {saved['id']}.")


# ---- onboarding guide ----

SECTIONS = dict(setup="Setup", verification="Verification", decisions="Decisions", open="Outstanding work",
                instructions="Standing instructions", notes="Other notes")


def section_of(row):
    tags = set(row["tags"])
    if "standing" in tags:
        # One that nobody switched on is not an instruction.
        return "instructions" if decisions.is_approved(row) else None
    if row.get("task") and row["task"] != "done":
        return "open"
    if "decision" in tags:
        return "decisions"
    return "setup" if "setup" in tags else "verification" if tags & {"verification", "test", "verify"} else "notes"


def quoted(snapshot, row):
    """Return one note as Markdown: where it comes from, then its text as it is, which nothing here runs."""
    text = shown(row)
    fence = "`" * max([3, *(len(run) + 1 for run in re.findall("`{3,}", text))])
    path = store.entry_path(row["id"]) if snapshot.format == 2 else store.INDEX
    others = ", written by someone else" if store.from_others(row) else ""
    return (f"Source: [note {row['id']}](https://github.com/{snapshot.repo}/blob/{snapshot.branch}/{path}), "
            f"revision {row['revision']}{others}\n\n{fence}text\n{text}\n{fence}\n")


def guide(project, sections=(), out="", apply=False, seen=""):
    if unknown := set(sections) - set(SECTIONS):
        raise ValueError(f"--section is one of {', '.join(SECTIONS)}.")
    if not project.strip():
        raise ValueError("Name the project.")
    snapshot = store.load()
    name = brain.named_project(snapshot, project.strip())
    rows, missing, sources, masked = notes_of(snapshot, name), [], [], []
    text = [f"# Onboarding: {digest.excerpt(' '.join(project.split()), 200)['text']}\n\n"
            "Quoted from saved notes. Nothing was run or checked, and commands can be out of date.\n"]
    for key, title in SECTIONS.items():
        if sections and key not in sections:
            continue
        found = [r for r in rows if section_of(r) == key]
        text.append(f"## {title}\n")
        if not found:
            missing.append(key)
            text.append("Missing: no confirmed note.\n")
        elif key in ("setup", "verification") and len(found) > 1:
            text.append(f"{len(found)} notes. They can disagree: check which one is current.\n")
        for row in found:
            text.append(quoted(snapshot, row))
            sources.append(about(row))
            if shown(row) != row["text"]:
                masked.append(row["id"])
    text = "\n".join(text)
    mark = hashlib.sha256(text.encode()).hexdigest()[:16]
    report = dict(project=name, missing=missing, sources=sources, hidden_in_part=masked, seen=mark, written=False)
    if not apply:
        return dict(report, guide=text, next=f"Nothing was written. Read it, then: --out FILE --apply --seen {mark}.")
    if not out or seen != mark:
        raise ValueError("Give --out FILE and the --seen of a preview that still holds. Nothing was written.")
    try:
        # Never over a file that is there, also not through a link.
        handle = os.open(os.path.expanduser(out), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise ValueError("That file exists. Choose another name. Nothing was written.") from None
    with os.fdopen(handle, "w", encoding="utf-8") as file:
        file.write(text)
    return dict(report, written=True, file=out)
