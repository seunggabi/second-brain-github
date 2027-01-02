"""What each registered AI client may read and change, by project. Without an entry of the user nothing is limited.

A client is known by its registration, BRAIN_REGISTRATION in the settings that start this server, by the session that the
owner allowed on another computer, or by the hook that setup wrote. The name that a client gives itself never counts.
This limits the tools of this program. A client that runs as the user can still read the files and use gh itself.
"""
import contextlib
import contextvars
import json
import os
import re
from dataclasses import replace

import profiles

RIGHTS = ("deny", "read", "edit")
EVERY = "*"
# An AI client whose session hook runs now. Hooks run with the hands of the user otherwise.
HOOK = contextvars.ContextVar("hook_client", default="")
# Set while the user sends a note that a client left behind.
LIFTED = contextvars.ContextVar("lifted", default=False)
# The IDs of notes that the last reads in this call kept back, so that no link names them.
HIDDEN = contextvars.ContextVar("hidden_notes", default=None)
TAKES = "REGISTRATION:PROJECT:deny, read or edit, such as claude:Garden:read, where the project * stands for every other one"
UNREADABLE = "access.json cannot be read, so nobody knows what this client may see, and nothing is given out. Set client_rights again in the settings."
NOT_ALLOWED = "This client may not change notes of this project. Only the user can allow it, with client_rights in the settings. Nothing was changed."
NO_MOVE = "A client with limited rights cannot rename or merge a project or change its other names, because its rights follow these names. Ask the user to do it."


def file():
    return profiles.home() / "access.json"


def parsed(entries):
    """Return {registration: {project: right}} of entries such as claude:Garden:read. A project name can hold colons."""
    import store

    found = {}
    for entry in entries:
        match = re.fullmatch(r"\s*([\w.-]{1,80}):(.+):\s*(deny|read|edit)\s*", entry) if isinstance(entry, str) else None
        if not match or not (project := store.composed(match[2].strip())) or project in found.get(match[1], {}):
            raise ValueError(f"client_rights takes {TAKES}, each project once. Nothing was changed.")
        found.setdefault(match[1], {})[project] = match[3]
    return found


def read():
    """Return the entries as the user gave them. A file that cannot be read stops every limited reader."""
    try:
        found = json.loads(file().read_text("utf-8"))["rights"]
        parsed(found)
        return found
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        raise RuntimeError(UNREADABLE) from None


def write(entries):
    import hook

    parsed(entries)
    hook.replace(file(), json.dumps(dict(rights=entries), ensure_ascii=False) + "\n")


def registration():
    import store

    if remote := store.REMOTE.get():
        return f"remote-{remote[0]}"
    return HOOK.get() or os.environ.get("BRAIN_REGISTRATION", "")


def rules():
    """Return {project: right} for the client that runs this call, or None when nothing limits it. Unknown ones get nothing."""
    import store

    if store.WRITER.get() != store.CLIENT and not HOOK.get() or LIFTED.get() or not (entries := read()):
        return None
    return parsed(entries).get(registration(), {})


def names(entries):
    """Return {project: its other and earlier names} for the projects that have some."""
    import brain
    import store

    about = brain.about_projects(store.Snapshot("", "", "", 2, {}, entries))
    return {name: found for name, item in about.items() if (found := {*item["aliases"], *item.get("earlier", ())})}


def judge(entries, given):
    """Return a function that gives the right for a project. Of all rules for the names that a project has or had, the strictest counts."""
    import store

    groups = [{name, *others} for name, others in names(entries).items()]
    fold = lambda name: store.composed(name).casefold()
    known = {fold(project): right for project, right in given.items()}
    # A name that differs only in its case can be another project, so both get the stricter rule.
    for project, right in given.items():
        known[fold(project)] = min(known[fold(project)], right, key=RIGHTS.index)
    groups = [set(map(fold, group)) for group in groups]
    found = {}

    def right(name):
        if name not in found:
            names = {fold(name)}.union(*(group for group in groups if fold(name) in group))
            found[name] = min((known[n] for n in names if n in known), key=RIGHTS.index, default=known.get(EVERY, "deny"))
        return found[name]
    return right


def least(row, right):
    import brain

    return min(map(right, brain.projects_of(row)), key=RIGHTS.index)


def allowed(snapshot):
    """Return the snapshot with only the notes that this client may read, as if the others did not exist. Every load ends here."""
    import digest

    if (given := rules()) is None:
        return snapshot
    right, seen = judge(snapshot.entries, given), {}
    for key, row in snapshot.entries.items():
        if least(row, right) == "deny":
            continue
        # A note that came out of a closed project brings nothing of its time there.
        past = [n for n, h in enumerate(row["history"], 1) if least(dict(h["before"], tags=h["before"].get("tags", [])), right) == "deny"]
        seen[key] = dict(row, history=row["history"][past[-1]:]) if past else row
    # A digest repeats its sources.
    while closed := [k for k, r in seen.items() if digest.is_digest(r) and any(s in snapshot.entries and s not in seen for s in digest.drawn_from(r))]:
        for key in closed:
            del seen[key]
    if HIDDEN.get() is not None:
        HIDDEN.get().update(snapshot.entries.keys() - seen.keys())
    return replace(snapshot, entries=seen, whole=snapshot.entries)


def whole(snapshot):
    """Return the snapshot with all notes again, for the checks and the writing that need them."""
    return snapshot if snapshot.whole is None else replace(snapshot, entries={**snapshot.whole, **snapshot.entries}, whole=None)


def rejoined(snapshot, changed):
    """Put back the part of the history that the client did not see, so that its change does not lose it."""
    import store

    if snapshot.whole is None:
        return changed
    out = {}
    for key, row in changed.items():
        full, seen = snapshot.whole.get(key), snapshot.entries.get(key)
        cut = len(full["history"]) - len(seen["history"]) if full and seen else 0
        # A change is put together only once.
        cut = 0 if row and row["history"][:cut] == (full or row)["history"][:cut] else cut
        out[key] = dict(row, history=[*full["history"][:cut], *row["history"]][-store.versions_kept():]) if row and cut else row
    return out


def check(snapshot, changed, message=""):
    """Refuse a change as a whole when this client may not edit one of its notes, in each project that the note is or comes to be in."""
    if not changed or (given := rules()) is None:
        return
    if message == "Move project":
        raise ValueError(NO_MOVE)
    entries = snapshot.entries if snapshot.whole is None else snapshot.whole
    right = judge(entries, given)
    for key, row in changed.items():
        if any(r and least(r, right) != "edit" for r in (row, entries.get(key))):
            raise ValueError(NOT_ALLOWED)


def keep_names(snapshot, rows):
    """Refuse a change by a limited client after which a project has other names, whatever tool makes it. Rights follow the names.

    snapshot: with all notes. rows: the notes as they will be saved, after store.admit put back the tags that stay.
    """
    if rules() is None:
        return
    after = {k: r for k, r in {**snapshot.entries, **{r["id"] if r else k: r for k, r in rows.items()}}.items() if r}
    if names(after) != names(snapshot.entries):
        raise ValueError(NO_MOVE)


def effective(snapshot):
    """Return what this client may do in each project that it can see, or None when nothing limits it."""
    import brain

    if (given := rules()) is None:
        return None
    right = judge(snapshot.whole, given)
    names = sorted({p for r in snapshot.entries.values() for p in brain.projects_of(r)})
    return dict(registration=registration() or "unknown", projects={p: right(p) for p in names}, others=given.get(EVERY, "deny"))


@contextlib.contextmanager
def answer():
    token = HIDDEN.set(set())
    try:
        yield
    finally:
        HIDDEN.reset(token)


def scrubbed(value):
    """Return an answer without the links to notes that this client may not read."""
    hidden = HIDDEN.get()
    if not hidden:
        return value
    if isinstance(value, dict):
        return {k: scrubbed(v) for k, v in value.items() if k not in hidden}
    if isinstance(value, (list, tuple)):
        return [scrubbed(v) for v in value if not (v in hidden if isinstance(v, str) else isinstance(v, dict) and any(
            isinstance(x, str) and x in hidden for x in v.values()))]
    return re.sub("[0-9a-f]{32}", lambda m: "(hidden)" if m[0] in hidden else m[0], value) if isinstance(value, str) else value


def repeated(value):
    """Return an answer that was made before, as this client may have it now."""
    import store

    with answer():
        if rules() is None:
            return value
        store.load()
        if scrubbed(value) != value:
            raise ValueError("This was done before, and the answer names a note that this client may not read now.")
        return value
