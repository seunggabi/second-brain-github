"""Give a change an ID, so that a repeated request does not write twice.

The ID comes beside the arguments, from the MCP request or an HTTP header. The records stay on this computer, next to
the local copy of the notes, and are for one repository.
"""
import contextlib
import contextvars
import functools
import hashlib
import json
from datetime import datetime, timedelta, timezone

import profiles
import local_copy
import store

META = "second-brain-github/operation-id"
KEPT, HOURS = 200, 24
# The page notes each edit too, only to know its own one again. They must not push out the records that stop a second save.
EDITS_KEPT = 50
CURRENT = contextvars.ContextVar("operation", default=None)
# The keys of changes that were saved without a record. An older record of the same key says nothing about them.
UNRECORDED = set()


NO_RECORD = "This request may have been saved already, but there is no record of it. Read the memories first."
UNREAD = ("Nothing more was written. The record of earlier tries cannot be read or written, so this request may have been saved "
          "already. Read the memories, check the access to {} and the free space, and then send the same request again with the "
          "same operation ID.")


def newest(rows):
    edits = [k for k, v in rows.items() if v.get("edit")]
    gone = {*edits[:-EDITS_KEPT], *[k for k in rows if k not in edits][:-KEPT]}
    return {k: v for k, v in rows.items() if k not in gone}


def drop_spare():
    """Remove the spare file once the cache takes records again and none of its own counts any more."""
    with contextlib.suppress(OSError):
        if spare().exists():
            with store.locked(spare()):
                if not records(spare()):
                    spare().unlink()


class Repeated(ValueError):
    """The change was saved, but the first run ended before its result was known."""


def path():
    return store.cache_path(store.repository()).with_suffix(".operations")


def spare():
    """The file for a record that the cache folder does not take, so that it outlives this process."""
    import hook

    return hook.home() / "operations" / path().name


def records(file):
    """Return the records that still count. Raise OSError when the file is there and cannot be read."""
    since = (datetime.now(timezone.utc) - timedelta(hours=HOURS)).isoformat()
    try:
        return {k: v for k, v in json.loads(file.read_text("utf-8")).items() if v["at"] > since}
    except (FileNotFoundError, NotADirectoryError):
        return {}
    except (ValueError, TypeError, KeyError, AttributeError):
        return {}


def read(unread=None):
    """Return the records of both places. A file that cannot be read gives none, and is added to unread."""
    found = {}
    for file in (path(), spare()):
        try:
            rows = records(file)
        except OSError:
            if unread is not None:
                unread.append(file)
            continue
        found.update({k: v for k, v in rows.items() if k not in found or v["at"] > found[k]["at"]})
    return found


def version(row, format):
    """Tell one state of a note from every other. A move keeps the times, and the original format has no revisions."""
    return [row["revision"] if format == 2 else row["project"], row.get("updated_at") or row["created_at"]] if row else None


def versions(row, format):
    return [version(r, format) for r in (row, *(h["before"] for h in row["history"]))] if row else [None]


class Operation:
    # Set by a change that finds itself what is left to write. A repeat runs it again, and only it can say that nothing is left.
    resumes = False
    tries = head = None
    # The files of records that the last look could not read.
    unread = ()
    # Set when nobody asked for the guarantee. Then a folder that cannot be written stops no change.
    optional = False
    # Set when an earlier try lost its answer. Without a record nobody can tell then whether this one is the second.
    again = False
    # Set for an edit of the page, which is refused by its revision when it comes twice.
    edit = False

    def __init__(self, key, *request):
        if not isinstance(key, str) or not 1 <= len(key) <= 200:
            raise ValueError("An operation ID must have 1 to 200 characters.")
        # Two sessions that choose the same ID must not get each other's answers.
        session = f"{store.REMOTE.get()[0]} " if store.REMOTE.get() else ""
        self.key = hashlib.sha256((session + key).encode()).hexdigest()
        self.request = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()

    @functools.cached_property
    def known(self):
        """The record of an earlier run. Read before this run writes its own."""
        self.unread = []
        return read(self.unread).get(self.key)

    @property
    def tried(self):
        """Return {note ID: each version that an earlier run was about to write}."""
        known = self.known or {}
        # A record of an earlier version of this program holds the time only.
        return known["tries"] if "tries" in known else {k: [at] for k, at in known.get("notes", {}).items()}

    def landed(self, snapshot):
        """Return {note ID: whether nothing changed the note since} for what an earlier run saved."""
        rows = {k: snapshot.entries.get(k) for k in self.tried}
        among = lambda v, tries: v in tries or bool(v) and v[1] in tries
        return {k: among(version(rows[k], snapshot.format), tries) for k, tries in self.tried.items()
                if any(among(v, tries) for v in versions(rows[k], snapshot.format))}

    def wrote(self, row, format):
        """Return the state of a note that an earlier run saved, or None when nothing shows it."""
        tries = self.tried.get(row["id"], ())
        return next((r for r in (row, *(h["before"] for h in reversed(row["history"])))
                     if (v := version(r, format)) in tries or v[1] in tries), None)

    def untold(self, snapshot):
        """Return the IDs of notes whose history no longer has the revision of a try. It is cut, or was edited by hand."""
        def gap(row, tries):
            there = {v[0] for v in versions(row, 2)}
            return any(isinstance(t, list) and t[0] < row["revision"] and t[0] not in there for t in tries)
        return [k for k, tries in self.tried.items() if snapshot.format == 2 and (row := snapshot.entries.get(k)) and gap(row, tries)]

    def failed(self, snapshot):
        """Tell whether an earlier run cannot have saved anything. A commit fits only on the state that it was made for."""
        return bool(self.known and self.known.get("head") not in (None, snapshot.head) and not self.landed(snapshot)
                    and not self.untold(snapshot))

    def earlier(self):
        """Return the result of the first run, or None if nothing was written. Asks GitHub for access first."""
        if self.key in UNRECORDED:
            raise Repeated(NO_RECORD)
        known = self.known
        # A file that was not read may hold the record, or a newer one.
        if self.again and self.unread:
            raise Repeated(NO_RECORD)
        if not known:
            return None
        if known["request"] != self.request:
            raise ValueError("This operation ID was used for another request.")
        snapshot = store.load()
        if known["result"] is not None:
            return known["result"]
        # A record of an earlier version of this program does not say it, so the request does.
        if not known.get("resumes", self.resumes):
            self.refuse_repeat(snapshot)
        return None

    def refuse_repeat(self, snapshot):
        if landed := list(self.landed(snapshot)):
            raise Repeated(f"This request was saved already. Read the memories instead of sending it again: {', '.join(landed[:10])}")
        if untold := self.untold(snapshot):
            raise Repeated("This request may have been saved already, and too much changed since to tell. Read the memories, and "
                           f"send it with a new operation ID if it is missing: {', '.join(untold[:10])}")

    def begin(self, rows, snapshot):
        """Remember what is about to be written, unless an earlier run was saved only now."""
        if not self.resumes:
            self.refuse_repeat(snapshot)
        self.head = snapshot.head
        # An earlier run can still be saved while this one is on its way.
        self.tries = {k: [*self.tried.get(k, []), version(r, snapshot.format)] for k, r in list(rows.items())[:10]}
        # Here, so that a tool that only reads still answers. A request with the guarantee writes its record in the cache only.
        if not self.optional and path() in self.unread:
            raise ValueError(UNREAD.format(path()))
        try:
            self.write(None)
        except OSError as error:
            raise ValueError(UNREAD.format(path())) from error

    def finish(self, result):
        # A call that wrote nothing can run again.
        if self.tries is not None:
            # The change is saved by now, and the record from begin() stops a repeat.
            with contextlib.suppress(OSError):
                self.write(result)

    def write(self, result):
        try:
            self.record(result, path())
            return drop_spare()
        except OSError:
            if not self.optional:
                raise
        try:
            # After an uninstall it would make the folder again.
            if profiles.removed():
                raise OSError
            self.record(result, spare())
        except OSError:
            if self.again:
                raise Repeated(NO_RECORD) from None
            UNRECORDED.add(self.key)

    def record(self, result, file):
        import hook

        with store.locked(file):
            kept = {k: v for k, v in records(file).items() if k != self.key}
            kept[self.key] = dict(at=datetime.now(timezone.utc).isoformat(), request=self.request, tries=self.tries, result=result,
                                  resumes=self.resumes, head=self.head, edit=self.edit)
            # An answer holds text of notes. Without it a repeated request is refused instead of answered.
            plain = {k: dict(v, result=None) for k, v in kept.items()}
            hook.replace(file, json.dumps(newest(kept if local_copy.on() else plain)))
            # The user can have turned the copy off while this was written, after its deletion passed.
            if not local_copy.on():
                hook.replace(file, json.dumps(newest(plain)))
