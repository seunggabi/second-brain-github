"""A local log of writes: when, which program, which operation, which note IDs and how it ended.

It never holds text, queries, project names, repository names or account names. Every value comes from a fixed list,
except the time and the random note IDs. A second file counts how often recall returned each note ID, and nothing else.
"""
import json
import os
import re
import sys
import tempfile
from contextlib import contextmanager, suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path

import profiles

KEEP_DAYS, KEEP_ROWS, SIZE_LIMIT = 90, 2000, 1_000_000
PROGRAMS = ("brain", "cli", "dashboard", "hook", "http_api")
# An AI client writes through one of these. The other two are the user at work.
AI_PROGRAMS = ("brain", "hook", "http_api")
# What the history of a note and the dashboard call them.
NAMES = dict(brain="AI client", hook="Session hook", http_api="Program over HTTP", dashboard="Dashboard", cli="Command line",
             phone="Phone")
OPERATIONS = ("Save memory", "Update memory", "Delete memory", "Move memory to trash", "Append to memory",
              "Undo memory change", "Move project", "Link memories", "Link proposed memories", "Unlink memories", "Propose digest",
              "Keep memory", "Resolve decision", "Review decision", "Reopen decision", "Change standing instruction",
              "Import memories", "Import from phone", "Import calendar events", "Sync notes", "Roll back an import", "Capture session", "Set memory status", "Snooze item",
              "Resolve item", "Move task", "Migrate", "Roll back format", "Restore broken note",
              "Edit several memories", "Undo a bulk change", "Undo a group of changes", "Rename tag", "Set up project", "Settle held memories",
              "Set repeating task", "Change one occurrence of a task", "Note on a digest", "Mark memory as shared", "Set automatic recall",
              "Set the branch of a note", "Cleanup rule", "Open proposal", "Merge proposal", "Apply chosen notes", "Delete permanently", "Claim task", "Propose handoff",
              "Keep two facts", "Mark a revision as wrong", "Mark evidence", "Review a derived memory")
RESULTS = ("ok", "denied", "refused", "conflict", "unconfirmed", "failed")
# Matched by class name, so that this module does not import store, which imports it.
ERRORS = dict(NotFound="denied", Conflict="conflict", Unconfirmed="unconfirmed", ValueError="refused")
FIELDS = ("at", "actor", "operation", "result", "ids")
# Only in rows of an AI client that gave its name. A new note has no history that could hold it.
CLIENT = "client"


def read(path):
    try:
        lines = path.read_text("utf-8").splitlines()
    except (OSError, UnicodeError):
        return []
    rows = []
    for line in lines:
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if (isinstance(row, dict) and set(row) - {CLIENT} == set(FIELDS) and isinstance(row["ids"], list)
                and isinstance(row.get(CLIENT, ""), str)
                and all(isinstance(row[k], str) for k in FIELDS[:-1]) and all(isinstance(i, str) for i in row["ids"])):
            rows.append(row)
    return rows


def keep(path, days=KEEP_DAYS):
    """Return the rows of the last days, the newest KEEP_ROWS of them."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    return [r for r in read(path) if str(r["at"]) >= cutoff][-KEEP_ROWS:]


def replace(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.writelines(json.dumps(r) + "\n" for r in rows)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def program():
    found = Path(sys.argv[0]).stem
    return found if found in PROGRAMS else "other"


def add(path, operation, result, ids, client=""):
    if profiles.removed():
        return
    # The full time tells which change of a note this row wrote. See overview.matched.
    row = dict(at=datetime.now(timezone.utc).isoformat(),
               # The user wrote these notes, whichever program was open. They are no change by an AI client.
               actor=program() if operation != "Import from phone" else "other",
               operation=operation if operation in OPERATIONS else "other", result=result,
               ids=[i for i in ids if isinstance(i, str) and re.fullmatch(r"[0-9a-f]{32}", i)][:100], **({CLIENT: client} if client else {}))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Appending keeps the rows of the server, the hooks and the dashboard when they write at once.
        with open(os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600), "a", encoding="utf-8") as file:
            # A log of an earlier version may be readable by others.
            os.chmod(path, 0o600)
            file.write(json.dumps(row) + "\n")
        # shortcut: a row appended during this rare cleanup can be lost. Lock the file if that matters.
        if path.stat().st_size > SIZE_LIMIT:
            replace(path, keep(path)[-KEEP_ROWS // 2:])
    except OSError:
        # The log must never make a write fail, or look failed.
        pass


@contextmanager
def recorded(path, operation):
    """Add one row for the block. Set wrote on the yielded entry, or nothing is logged for a success."""
    entry = dict(ids=[], wrote=False, client="")
    try:
        yield entry
    except Exception as error:
        add(path, operation, ERRORS.get(type(error).__name__, "failed"), entry["ids"], entry["client"])
        raise
    if entry["wrote"]:
        add(path, operation, "ok", entry["ids"], entry["client"])


# ---- how often recall returned a note ----

def recalled(path):
    """Return {note ID: count}, or None when counting is turned off. A damaged file counts as empty."""
    try:
        data = json.loads(path.read_text("utf-8"))
        if data.get("off") is True:
            return None
        return {k: n for k, n in data["counts"].items() if re.fullmatch("[0-9a-f]{32}", k) and type(n) is int and n > 0}
    except (OSError, ValueError, KeyError, AttributeError, RecursionError):
        return {}


def save_recalled(path, counts):
    """Write the counts, or turn counting off with None, which also deletes them and the record of returned.py in the same file."""
    record = {} if counts is None else {k: v for k, v in stored(path).items() if k == "returned"}
    replace(path, [dict(off=True) if counts is None else dict(counts=counts, **record)])


def stored(path):
    """Return the whole file, or nothing when it is missing or damaged."""
    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def count_recalled(path, ids, known):
    """Add one for each note. Notes that are gone lose their count. The caller holds the lock of the file."""
    counts = None if profiles.removed() else recalled(path)
    if counts is None or not ids:
        return
    counts = {k: n for k, n in counts.items() if k in known}
    # Reading must work even if the count cannot be written.
    with suppress(OSError):
        save_recalled(path, {**counts, **{k: counts.get(k, 0) + 1 for k in ids}})
