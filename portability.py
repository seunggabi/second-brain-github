"""Export every note to one file and import such a file into a repository."""
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path
from typing import get_args

import brain
import guard
import store

KIND = "second-brain-github-export"
VERSION = 1
# Format 1 already sends this much in one commit, and it must upload within the 60 second timeout in store.api.
BATCH_BYTES = store.V1_LIMIT
BATCH_NOTES = 200


def canonical(notes):
    return json.dumps(sorted(notes, key=lambda n: n["id"]), sort_keys=True, separators=(",", ":")).encode()


def export_notes(path, overwrite=False):
    """Write all notes with their trash state, history and links. Only the owner can read the file."""
    notes = sorted(store.load().entries.values(), key=lambda n: n["id"])
    document = dict(format=KIND, version=VERSION, count=len(notes),
                    sha256=hashlib.sha256(canonical(notes)).hexdigest(), notes=notes)
    path = Path(path)
    handle, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(store.dump(document))
        if not overwrite:
            # Claiming the name first also protects a file that appears while the notes are loading.
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        os.replace(temporary, path)
    except FileExistsError:
        raise ValueError(f"{path} already exists. Choose another name or pass --overwrite.") from None
    finally:
        Path(temporary).unlink(missing_ok=True)
    return dict(file=str(path), count=len(notes), sha256=document["sha256"])


# ---- validation: one malformed note would break every later read of the repository ----

def is_text(value):
    return isinstance(value, str) and bool(value.strip()) and bool(value.encode())


def is_day(value):
    return isinstance(value, str) and brain.day(value, "Date") == value


def is_time(value):
    return isinstance(value, str) and value.isascii() and bool(datetime.fromisoformat(value))


def is_tags(value):
    return isinstance(value, list) and all(map(is_text, value)) and brain.clean_tags(value) == value


def is_links(value):
    return isinstance(value, list) and all(
        isinstance(e, dict) and set(e) == {"target", "type"} and isinstance(e["target"], str)
        and e["type"] in get_args(brain.LINKS) for e in value)


def is_history(value):
    return isinstance(value, list) and len(value) <= 50 and all(
        isinstance(h, dict) and set(h) == {"action", "at", "before"} and isinstance(h["before"], dict)
        and isinstance(h["action"], str) and re.fullmatch(r"[a-z_]{1,40}", h["action"]) and is_time(h["at"])
        for h in value)


REQUIRED = dict(revision=lambda v: type(v) is int and v > 0, project=is_text, text=is_text, tags=is_tags,
                status=lambda v: v in ("active", "canonical", "draft", "deprecated"), links=is_links,
                created_at=is_time)
OPTIONAL = dict(updated_at=is_time, deleted_at=is_time, source=is_text, task=lambda v: v in brain.TASKS,
                due=is_day, valid_from=is_day, valid_until=is_day, snoozed_until=is_day)


def check_fields(row, rules, where):
    if set(row) - set(rules) - set(OPTIONAL):
        raise ValueError(f"{where} has an unknown field.")
    for name, rule in {**rules, **OPTIONAL}.items():
        if name not in row and name in OPTIONAL:
            continue
        try:
            valid = name in row and rule(row[name])
        except ValueError:
            valid = False
        if not valid:
            raise ValueError(f"{where} has a missing or invalid {name}.")
    if row.get("valid_from") and row.get("valid_until") and row["valid_until"] <= row["valid_from"]:
        raise ValueError(f"{where} has a missing or invalid valid_until.")


def read(path):
    """Return the notes of an export by ID after checking all of it. Errors never quote the file."""
    try:
        document = json.loads(Path(path).read_text("utf-8"))
    except (ValueError, RecursionError):
        raise ValueError("This file is not valid JSON.") from None
    if not isinstance(document, dict) or document.get("format") != KIND:
        raise ValueError("This file is not a second-brain-github export.")
    if document.get("version") != VERSION:
        raise ValueError("This export has an unknown version. Upgrade second-brain-github.")
    rows, notes = document.get("notes"), {}
    if not isinstance(rows, list) or document.get("count") != len(rows):
        raise ValueError("The note count does not match. The file is incomplete or was changed.")
    for number, row in enumerate(rows, 1):
        key = row.get("id") if isinstance(row, dict) else None
        if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key) or key in notes:
            raise ValueError(f"Note {number} has a missing, invalid or repeated id.")
        notes[key] = row
    for number, row in enumerate(rows, 1):
        where = f"Note {number}"
        check_fields(row, dict(REQUIRED, id=is_text, history=is_history), where)
        for item in row["history"]:
            check_fields(item["before"], REQUIRED, f"{where} history")
        for state in states(row):
            if any(e["target"] not in notes or e["target"] == row["id"] for e in state["links"]):
                raise ValueError(f"{where} links to itself or to a note that is not in this file.")
    if document.get("sha256") != hashlib.sha256(canonical(rows)).hexdigest():
        raise ValueError("The checksum does not match. The file is damaged or was changed.")
    return notes


# ---- import ----

def states(note):
    return [note, *(h["before"] for h in note["history"])]


def refusal(note):
    """Explain why a note cannot be stored. store.mutate rejects a whole commit and does not look at history."""
    if (len(note["text"].encode()) > store.NOTE_LIMIT or max(len(note["project"]), len(note.get("source", ""))) > 200
            or len(store.dump(note).encode()) > store.NOTE_LIMIT * 5):
        return "too large"
    texts = {text for state in states(note) for text in store.written_text(state, {})}
    kinds = sorted({kind for text in texts for kind in guard.find(text)})
    return f"looks like it contains a {', '.join(kinds)}" if kinds else None


def relink(note, targets):
    """Point links at new IDs, also in history because undo restores them. A target of None drops the link."""
    def fix(state):
        links = [dict(e, target=targets.get(e["target"], e["target"])) for e in state["links"]]
        return dict(state, links=[e for e in links if e["target"]])
    return dict(fix(note), history=[dict(h, before=fix(h["before"])) for h in note["history"]])


def import_notes(path, apply=False):
    """Compare an export with the repository. Write the missing notes only when apply is set."""
    notes = read(path)
    # A copy's ID depends only on the note, so a repeated or resumed import finds the copy it already made.
    copies = {key: hashlib.sha256(canonical([note])).hexdigest()[:32] for key, note in notes.items()}
    if set(copies.values()) & set(notes):
        raise ValueError("This file contains conflicting IDs.")
    originals = {copy: key for key, copy in copies.items()}
    refusals = {key: reason for key, note in notes.items() if (reason := refusal(note))}
    without_refused = dict.fromkeys(refusals)
    written = {}

    def plan(snapshot):
        if snapshot.format == 1:
            raise ValueError("This repository uses the original format. Run: npx second-brain-github migrate")
        found = dict(new=[], identical=[], conflicting=[], refused=[])
        targets, pending = dict(written), []
        for key, note in notes.items():
            if key in written:
                continue
            row, item = snapshot.entries.get(key), dict(
                id=key, project=note["project"], text=" ".join(note["text"].split())[:80])
            if row and relink(row, originals) in (note, relink(note, without_refused)):
                targets[key] = key
                found["identical"].append(item)
            elif copies[key] in snapshot.entries:
                targets[key] = copies[key]
                found["identical"].append(dict(item, new_id=copies[key]))
            elif key in refusals:
                targets[key] = None
                found["refused"].append(dict(id=key, reason=refusals[key]))
            else:
                targets[key] = copies[key] if row else key
                found["conflicting" if row else "new"].append(dict(item, new_id=copies[key]) if row else item)
                pending.append(key)
        rows = {key: dict(relink(notes[key], targets), id=targets[key]) for key in pending}
        found["removed_links"] = sum(len(notes[k]["links"]) - len(row["links"]) for k, row in rows.items())
        return found, rows

    def write(snapshot):
        found, rows = plan(snapshot)
        batch, size = {}, 0
        for key, row in rows.items():
            size += len(store.dump(row).encode())
            if batch and (size > BATCH_BYTES or len(batch) == BATCH_NOTES):
                break
            batch[key] = row
        return (found, {k: r["id"] for k, r in batch.items()}), {r["id"]: r for r in batch.values()}

    if not apply:
        found = plan(store.load())[0]
    else:
        found, batch = None, True
        try:
            while batch:
                latest, batch = store.mutate(write, "Import memories")
                found = found or latest
                written.update(batch)
        except (RuntimeError, ValueError) as error:
            if not written:
                raise
            raise RuntimeError(f"{error} The import stopped after {len(written)} notes. "
                               "Run the same import again to finish it.") from error
    summary = ", ".join(f"{len(found[k])} {k}" for k in ("new", "identical", "conflicting", "refused"))
    return dict(found, summary=summary, imported=len(written),
                status="done" if apply else "preview, nothing was written. Pass --apply to import")
