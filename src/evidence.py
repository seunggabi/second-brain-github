"""What a person found out about a note: checked against one revision of its source, or disputed. No model and no guess.

The mark is a tag, so every version keeps it and an older one shows it as a plain tag. Letters of both texts stand in it,
as in a digest: it asks for a new check when one of them changed, and a moved task or a new link changes nothing.
"""
import re

import brain
import digest
import store

PREFIX = "evidence:"
STATES = ("checked", "disputed", "unverified")
# What the person decided about a note that draws on a wrong revision, see derived.py.
DECIDED = ("confirmed", "corrected", "dismissed")
MARK = re.compile(rf"{PREFIX}([a-z]+):([0-9a-f-]{{1,64}})@(\d{{1,9}}):([a-z]{{{digest.MARK_CHARS}}})([a-z]{{{digest.MARK_CHARS}}}):(\d{{4}}-\d\d-\d\d)")


def marks(row):
    """Return the marks of a note that can be read. about and own are the letters of the source and of the note itself."""
    found = (MARK.fullmatch(t) for t in row.get("tags") or [] if t.startswith(PREFIX))
    return [dict(tag=m[0], kind=m[1], source=m[2], revision=int(m[3]), about=m[4], own=m[5], on=m[6]) for m in found if m]


def visible(snapshot, row, key):
    """Return another note if it may be named beside this one: in use, not held and in the same project."""
    other = snapshot.entries.get(key)
    return other if other and not other.get("deleted_at") and not digest.is_held(other) and other["project"] == row["project"] else None


def at(row, revision):
    """Return a note as it was at a revision."""
    found = next((v for v in (row, *(h["before"] for h in row["history"])) if v["revision"] == revision), None)
    if not found:
        raise ValueError("That revision is not available.")
    return found


def changed(snapshot, row, mark):
    """Say which side of a mark is no longer what the person looked at. A source that is gone is not named."""
    source = visible(snapshot, row, mark["source"])
    return [*(["note"] if digest.fingerprint(row) != mark["own"] else []),
            *(["source_not_available"] if not source else ["source"] if digest.fingerprint(source) != mark["about"] else [])]


def said(snapshot, row):
    """Return the field evidence for a note that a person checked, or {}."""
    out = []
    for mark in marks(row):
        if mark["kind"] in STATES:
            why = changed(snapshot, row, mark)
            cited = {} if "source_not_available" in why else dict(source=mark["source"], source_revision=mark["revision"])
            out.append(dict(state=mark["kind"], reviewed_on=mark["on"], **cited, **(dict(recheck=why) if why else {})))
    return dict(evidence=out) if out else {}


def tagged(row, kind, source, revision, about, on):
    """Return the tags of a note with this mark in the place of the one that it answers anew. row: the note as it will be."""
    family = next((f for f in (STATES, DECIDED) if kind in f), (kind,))
    old = {m["tag"] for m in marks(row) if m["source"] == source and m["kind"] in family and (kind in STATES or m["revision"] == revision)}
    mark = f"{PREFIX}{kind}:{source}@{revision}:{digest.fingerprint(about)}{digest.fingerprint(row)}:{on}"
    return brain.clean_tags([*(t for t in row["tags"] if t not in old), mark])


def expected(snapshot, id, revision):
    """Return a note that is still as the person saw it."""
    if snapshot.format == 1:
        raise ValueError(f"The original format has no revisions. {store.MIGRATE_HINT}")
    row = brain.pick(snapshot, id)
    if row["revision"] != revision:
        raise ValueError("This memory changed elsewhere. Review it again.")
    return row


def both(snapshot, id, expected_revision, source, revision):
    """Return the note and that revision of its source, or refuse what may not be named."""
    row = expected(snapshot, id, expected_revision)
    other = visible(snapshot, row, source)
    if not other or id == source:
        raise ValueError("The source must be another memory of the same project that is in use.")
    return row, at(other, revision)


def mark(id, state, source, revision, expected_revision, on=""):
    """Write what the person found out about a note. It changes only the tags."""
    if state not in STATES:
        raise ValueError(f"Use one of: {', '.join(STATES)}.")
    on = brain.day(on, "on") or brain.today()
    if on > brain.today():
        raise ValueError("The day of the review cannot be in the future.")

    def change(snapshot):
        row, about = both(snapshot, id, expected_revision, source, revision)
        row = store.revise(row, "evidence", tags=tagged(row, state, source, revision, about, on))
        return lambda rows: dict(id=id, revision=rows[id]["revision"], **said(snapshot, rows[id])), {id: row}
    return store.mutate(change, "Mark evidence", owns=(PREFIX,))
