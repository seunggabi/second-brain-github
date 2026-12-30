"""Export every note to one file, import such a file into a repository and undo an import."""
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


def note_order(note):
    return str(note.get("id")) if isinstance(note, dict) else ""


def canonical(notes):
    return json.dumps(sorted(notes, key=note_order), sort_keys=True, separators=(",", ":")).encode()


def export_notes(path, overwrite=False):
    """Write all notes with their trash state, history and links. Only the owner can read the file.

    A path ending in .jsonl gets a header line and then one note per line.
    """
    snapshot = store.load()
    if snapshot.format == 1 and len(json.loads(snapshot.files[store.INDEX])) != len(snapshot.entries):
        raise ValueError("memories.json contains duplicate IDs. Fix them before exporting.")
    notes = sorted(snapshot.entries.values(), key=note_order)
    document = dict(format=KIND, version=VERSION, count=len(notes),
                    sha256=hashlib.sha256(canonical(notes)).hexdigest(), notes=notes)
    path = Path(path)
    handle, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            if path.suffix.lower() == ".jsonl":
                header = {k: v for k, v in document.items() if k != "notes"}
                file.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in [header, *notes])
            else:
                file.write(store.dump(document))
        refused = read(temporary)[1]
        if not overwrite:
            # Claiming the name first also protects a file that appears while the notes are loading.
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        os.replace(temporary, path)
    except FileExistsError:
        raise ValueError(f"{path} already exists. Choose another name or pass --overwrite.") from None
    finally:
        Path(temporary).unlink(missing_ok=True)
    return dict(file=str(path), count=len(notes), sha256=document["sha256"],
                refused=[dict(id=k, reason=r) for k, r in refused.items()])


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


def problem(row, rules):
    """Name the first field that is wrong, without quoting it."""
    if set(row) - set(rules) - set(OPTIONAL):
        return "unknown field"
    for name, rule in {**rules, **OPTIONAL}.items():
        if name not in row and name in OPTIONAL:
            continue
        try:
            valid = name in row and rule(row[name])
        except ValueError:
            valid = False
        if not valid:
            return f"missing or invalid {name}"
    if row.get("valid_from") and row.get("valid_until") and row["valid_until"] <= row["valid_from"]:
        return "invalid valid_until, it must be after valid_from"


def note_problem(note, ids):
    found = problem(note, dict(REQUIRED, id=is_text, history=is_history))
    if found:
        return found
    for item in note["history"]:
        if found := problem(item["before"], REQUIRED):
            return f"{found} in its history"
    if any(e["target"] not in ids or e["target"] == note["id"] for s in states(note) for e in s["links"]):
        return "invalid links, one points to itself or to a note that is not in this file"


def parse(text):
    """Read either layout. The content decides, so a renamed file still works."""
    # Only "\n" ends a line. str.splitlines would also cut a note at U+2028, which JSON leaves unescaped.
    first, *rest = text.split("\n")
    try:
        header = json.loads(first)
    except ValueError:
        header = None
    if isinstance(header, dict) and header.get("format") == KIND and "notes" not in header:
        return dict(header, notes=[json.loads(line) for line in rest if line])
    return json.loads(text)


def read(path):
    """Return the well-formed notes by ID, and why each note that cannot be imported is refused."""
    try:
        document = parse(Path(path).read_text("utf-8"))
    except (ValueError, RecursionError):
        raise ValueError("This file is not valid JSON.") from None
    if not isinstance(document, dict) or document.get("format") != KIND:
        raise ValueError("This file is not a second-brain-github export.")
    if document.get("version") != VERSION:
        raise ValueError("This export has an unknown version. Upgrade second-brain-github.")
    rows = document.get("notes")
    if not isinstance(rows, list) or document.get("count") != len(rows):
        raise ValueError("The note count does not match. The file is incomplete or was changed.")
    try:
        intact = document.get("sha256") == hashlib.sha256(canonical(rows)).hexdigest()
    except RecursionError:
        intact = False
    if not intact:
        raise ValueError("The checksum does not match. The file is damaged or was changed.")
    found, notes, refused = {}, {}, {}
    for number, row in enumerate(rows, 1):
        key = row.get("id") if isinstance(row, dict) else None
        if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key) or key in found:
            refused[f"note {number}"] = "missing, invalid or repeated id"
        else:
            found[key] = row
    for key, row in found.items():
        reason = note_problem(row, found)
        if not reason:
            notes[key] = row
            reason = refusal(row)
        if reason:
            refused[key] = reason
    return notes, refused


# ---- import ----

def states(note):
    return [note, *(h["before"] for h in note["history"])]


def refusal(note):
    """Explain why a note cannot be stored. store.mutate rejects a whole commit and does not look at history."""
    if (len(note["text"].encode()) > store.NOTE_LIMIT or max(len(note["project"]), len(note.get("source", ""))) > 200
            or len(store.dump(note).encode()) > store.NOTE_LIMIT * 5):
        return "too large"
    texts = {text for state in states(note) for text in store.written_text(state, {})}
    texts.update(h["action"] for h in note["history"])
    kinds = sorted({kind for text in texts for kind in guard.find(text)})
    return f"looks like it contains a {', '.join(kinds)}" if kinds else None


def relink(note, targets):
    """Point links at new IDs, also in history because undo restores them. A target of None drops the link."""
    def fix(state):
        links = [dict(e, target=targets.get(e["target"], e["target"])) for e in state["links"]]
        return dict(state, links=[e for e in links if e["target"]])
    return dict(fix(note), history=[dict(h, before=fix(h["before"])) for h in note["history"]])


def matches(row, note, originals, refusals):
    """Compare a stored note with the file, allowing for the link changes an import makes."""
    row = relink(row, originals)
    kept = {e["target"] for state in states(row) for e in state["links"]}
    return row == relink(note, {key: None for key in refusals if key not in kept})


def plan_ids(path):
    """Read a file and derive the ID each note gets if its own ID is taken."""
    notes, refusals = read(path)
    # A copy's ID depends only on the note, so a repeated or resumed import finds the copy it already made.
    copies = {key: hashlib.sha256(canonical([note])).hexdigest()[:32] for key, note in notes.items()}
    if set(copies.values()) & set(notes):
        raise ValueError("This file contains conflicting IDs.")
    return notes, refusals, copies, {copy: key for key, copy in copies.items()}


def import_notes(path, apply=False, progress=None):
    """Compare an export with the repository. Write the missing notes only when apply is set.

    progress(written, total) is called after each commit. rollback_import takes the returned restore_point.
    """
    notes, refusals, copies, originals = plan_ids(path)
    written = {}

    def plan(snapshot):
        if snapshot.format == 1:
            raise ValueError("This repository uses the original format. Run: npx second-brain-github migrate")
        found = dict(new=[], identical=[], conflicting=[], refused=[
            dict(id=k, reason=r) for k, r in refusals.items() if k not in notes], restore_point=snapshot.head)
        targets, pending = {**dict.fromkeys(refusals), **{k: r["id"] for k, r in written.items()}}, []
        for key, note in notes.items():
            if key in written:
                continue
            row, item = snapshot.entries.get(key), dict(
                id=key, project=note["project"], text=" ".join(note["text"].split())[:80])
            if row and matches(row, note, originals, refusals):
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
        for key, row in written.items():
            # Someone may take the ID of a note that is still waiting. Links written earlier must then follow the copy.
            fixed = dict(relink(notes[key], targets), id=row["id"])
            if fixed != row and snapshot.entries.get(row["id"]) == row:
                rows[key] = fixed
        return found, rows

    def write(snapshot):
        found, rows = plan(snapshot)
        batch, size = {}, 0
        for key, row in rows.items():
            size += len(store.dump(row).encode())
            if batch and (size > BATCH_BYTES or len(batch) == BATCH_NOTES):
                break
            batch[key] = row
        return (found, batch), {r["id"]: r for r in batch.values()}

    if not apply:
        found = plan(store.load())[0]
    else:
        found, batch = None, True
        try:
            while batch:
                latest, batch = store.mutate(write, "Import memories")
                found = found or latest
                written.update(batch)
                if progress and batch:
                    progress(len(written), len(found["new"]) + len(found["conflicting"]))
        except (RuntimeError, ValueError) as error:
            if not written:
                raise
            raise RuntimeError(f"{error} The import stopped after {len(written)} notes. "
                               "Run the same import again to finish it, or undo it with the restore point "
                               f"{found['restore_point']}.") from error
    summary = ", ".join(f"{len(found[k])} {k}" for k in ("new", "identical", "conflicting", "refused"))
    return dict(found, summary=summary, imported=len(written),
                status="done" if apply else "preview, nothing was written. Pass --apply to import")


# ---- rollback ----

def paths_at(commit):
    """Return the note files that existed in a commit."""
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("The restore point must be a full commit ID of 40 characters.")
    repo = store.repository()
    tree = store.api(f"repos/{repo}/git/trees/{commit}?recursive=1")
    if tree.get("truncated"):
        raise ValueError("The repository has too many files. Nothing was changed.")
    files = {f["path"]: f for f in tree["tree"] if f["type"] == "blob"}
    if index := files.get(store.INDEX):
        text = store.fetch_blobs(repo, {index["sha"]: index.get("size", 0)})[index["sha"]]
        # In the original format every note is in one file, so all of them would look new.
        if isinstance(json.loads(text), list):
            raise ValueError("The restore point uses the original format. Choose a later one.")
    return set(files)


def rollback_import(path, restore_point, apply=False):
    """Remove the notes an import of this file added after restore_point. Writes only when apply is set.

    A note is removed only if it is still as the file has it and no remaining note links to it.
    """
    notes, refusals, copies, originals = plan_ids(path)
    removed = set()

    def plan(snapshot):
        if snapshot.format == 1:
            raise ValueError("This repository uses the original format. Nothing was imported into it.")
        doomed, kept = {}, {}
        for key, note in notes.items():
            for target in (key, copies[key]):
                row = snapshot.entries.get(target)
                if not row or store.entry_path(target) in before:
                    continue
                if matches(dict(row, id=key), note, originals, refusals):
                    doomed[target] = row
                else:
                    kept[target] = "differs from the file, so it was edited or written by someone else"
        while True:
            linked = {e["target"] for key, row in snapshot.entries.items() if key not in doomed
                      for state in states(row) for e in state["links"]}
            if not (blocked := linked & set(doomed)):
                break
            for key in blocked:
                del doomed[key]
                kept[key] = "another note links to it"
        return doomed, kept

    def write(snapshot):
        doomed, kept = plan(snapshot)
        batch = dict.fromkeys(list(doomed)[:BATCH_NOTES])
        return (doomed, kept, set(batch)), batch

    before = paths_at(restore_point)
    if not apply:
        doomed, kept = plan(store.load())
    else:
        doomed, batch = {}, True
        while batch:
            latest, kept, batch = store.mutate(write, "Roll back an import")
            doomed = {**latest, **doomed}
            removed.update(batch)
    return dict(remove=[dict(id=k, project=r["project"], text=" ".join(r["text"].split())[:80])
                        for k, r in doomed.items()],
                kept=[dict(id=k, reason=r) for k, r in kept.items()], removed=len(removed),
                summary=f"{len(doomed)} to remove, {len(kept)} kept",
                status="done" if apply else "preview, nothing was written. Pass --apply to remove")
