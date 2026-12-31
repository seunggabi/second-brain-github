"""Give a change an ID, so that a repeated request does not write twice.

The ID comes beside the arguments, from the MCP request or an HTTP header. The records stay on this computer, next to
the local copy of the notes, and are for one repository.
"""
import contextvars
import hashlib
import json
import os
import tempfile
from datetime import datetime, timedelta, timezone

import store

META = "second-brain-github/operation-id"
KEPT, HOURS = 200, 24
CURRENT = contextvars.ContextVar("operation", default=None)


class Repeated(ValueError):
    """The change was saved, but the first run ended before its result was known."""


def path():
    return store.cache_path(store.repository()).with_suffix(".operations")


def read():
    since = (datetime.now(timezone.utc) - timedelta(hours=HOURS)).isoformat()
    try:
        return {k: v for k, v in json.loads(path().read_text("utf-8")).items() if v["at"] > since}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {}


def times(row):
    return {r.get("updated_at") or r["created_at"] for r in (row, *(h["before"] for h in row["history"]))} if row else {None}


class Operation:
    def __init__(self, key, *request):
        if not isinstance(key, str) or not 1 <= len(key) <= 200:
            raise ValueError("An operation ID must have 1 to 200 characters.")
        self.key = hashlib.sha256(key.encode()).hexdigest()
        self.request = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()

    def earlier(self):
        """Return the result of the first run, or None if nothing was written. Asks GitHub for access first."""
        known = read().get(self.key)
        if not known:
            return None
        if known["request"] != self.request:
            raise ValueError("This operation ID was used for another request.")
        rows = store.load().entries
        if known["result"] is not None:
            return known["result"]
        landed = [k for k, at in known["notes"].items() if at in times(rows.get(k))]
        if landed:
            raise Repeated(f"This request was saved already. Read the memories instead of sending it again: {', '.join(landed[:10])}")
        return None

    def begin(self, rows):
        """Remember what is about to be written."""
        self.notes = {k: (r.get("updated_at") or r["created_at"]) if r else None for k, r in list(rows.items())[:10]}
        self.write(None)

    def finish(self, result):
        # A call that wrote nothing can run again.
        if hasattr(self, "notes"):
            self.write(result)

    def write(self, result):
        # shortcut: two programs that write at once can lose one record. Lock the file if several run with IDs.
        records = {k: v for k, v in read().items() if k != self.key}
        records[self.key] = dict(at=datetime.now(timezone.utc).isoformat(), request=self.request, notes=self.notes, result=result)
        file = path()
        file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # mkstemp makes a file that only the user can read, and a stopped write leaves the old records whole.
        number, temporary = tempfile.mkstemp(dir=file.parent, prefix=file.name)
        try:
            with os.fdopen(number, "w", encoding="utf-8") as out:
                json.dump(dict(list(records.items())[-KEPT:]), out)
            os.replace(temporary, file)
        except BaseException:
            os.unlink(temporary)
            raise
