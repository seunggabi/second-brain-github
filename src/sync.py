"""Bring notes from another service into one project: connect, status, pause, sync, scope change, disconnect.

No real provider exists yet. A provider has a method pages(cursor, scopes) that returns
dict(items, cursor, more), where an item is dict(id, scope, text) or dict(id, scope, deleted=True).
An event also has day=yyyy-mm-dd, which becomes its due date.
It raises RateLimited or Revoked. It keeps its own credentials: nothing here stores one.
"""
import functools
import hashlib
import json
import re
from collections import ChainMap
from datetime import date

import brain
import digest as digests
import guard
import limits
import store


class RateLimited(Exception):
    def __init__(self, retry_after):
        super().__init__(f"The provider limits requests. Try again in {retry_after} seconds.")
        self.retry_after = retry_after


class Revoked(Exception):
    pass


def state_path(name):
    if not re.fullmatch(r"[a-z0-9-]{1,40}", name):
        raise ValueError("A source name has only a-z, 0-9 and hyphens.")
    copy = store.cache_path(store.repository())
    return copy.parent / "sync" / f"{copy.stem}--{name}.json"


def status(name):
    path = state_path(name)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
        if not {"repository", "project", "scopes", "cursor", "paused", "revoked"} <= set(data):
            data = None
    except (ValueError, TypeError, RecursionError):
        data = None
    if not data:
        raise ValueError(f"{path} is damaged. Run disconnect and connect again; notes are not copied twice.")
    if data["repository"] != store.repository():
        raise ValueError(f"{name} is connected for another repository. Run disconnect first.")
    return data


def save(name, state):
    path = state_path(name)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state))
    temporary.chmod(0o600)
    temporary.replace(path)
    return state


def connected(name):
    state = status(name)
    if not state:
        raise ValueError(f"{name} is not connected.")
    return state


def alone(function):
    @functools.wraps(function)
    def run(name, *args, **kwargs):
        with store.locked(state_path(name)):
            return function(name, *args, **kwargs)
    return run


@alone
def connect(name, project, scopes):
    if status(name):
        raise ValueError(f"{name} is already connected.")
    return save(name, dict(repository=store.repository(), project=store.composed(project), scopes=sorted(scopes), cursor=None,
                           paused=False, revoked=False))


@alone
def pause(name, paused=True):
    state = connected(name)
    return save(name, {**state, "paused": paused, "revoked": paused and state["revoked"]})


@alone
def change_scopes(name, scopes):
    """Start over, so that newly chosen scopes bring their older items. Notes of dropped scopes stay."""
    state = connected(name)
    dropped = {tag(name, scope) for scope in set(state["scopes"]) - set(scopes)}
    rows = brain.live(store.load())
    kept = {t: sum(t in row["tags"] for row in rows) for t in sorted(dropped)}
    return dict(save(name, {**state, "scopes": sorted(scopes), "cursor": None}), kept_notes=kept,
                find="These notes stay. Find them with find_memories and the tag shown." if any(kept.values()) else "")


def tag(name, scope):
    return store.composed(f"sync:{name}:{scope}".strip())


@alone
def disconnect(name):
    """Forget the cursor. The notes stay."""
    state_path(name).unlink(missing_ok=True)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def checksum(text):
    # Letters only: digit runs of a hex hash can pass for a card number in the secret check.
    return digest(text).translate(str.maketrans("0123456789", "ghijklmnop"))


def encodable(*values):
    """A lone surrogate cannot be written, and would stop this page and every later one."""
    try:
        for value in values:
            str(value).encode()
    except UnicodeError:
        return False
    return True


def trusted(row):
    """Tell whether the user promoted or approved the note, so that new text from outside must not replace it."""
    return row["status"] == "canonical" or "approved" in row or any(
        t == "standing" or t.startswith("capsule:") for t in row["tags"])


def left_there(row):
    """Return the checksum of a note that is in the trash only because the service deleted its item, or None.

    A sync takes the checksum off when it trashes a note, and nothing else does. After an undo by the user another change is the last one.
    """
    last = row["history"][-1] if row["history"] else {}
    gone = row.get("deleted_at") and last.get("action") == "forget" and "source_checksum" not in row
    return last["before"].get("source_checksum") if gone else None


def dated_here(row):
    """Tell whether the last change of the date was made here. A sync changes a date only together with the checksum."""
    versions = [row, *(h["before"] for h in reversed(row["history"]))]
    return next((after.get("source_checksum") == before.get("source_checksum") for after, before in zip(versions, versions[1:])
                 if after.get("due") != before.get("due")), False)


def named(item):
    """Return the ID of a refused item if it can be shown. The service chose it, and an AI may read the answer."""
    key = item.get("id") if isinstance(item, dict) else None
    fine = isinstance(key, (str, int)) and str(key).strip() and len(str(key)) <= 200 and encodable(key)
    return str(key) if fine and not guard.find(str(key)) and not digests.waits(str(key)) else digests.NOT_SHOWN


def plan(snapshot, name, state, items, earlier, refused=None, gone=()):
    """Return (counts, changed entries) for one page. Edits made here are never overwritten or removed.

    refused: a list that gets (place on the page, ID) of each refused item.
    gone: IDs of notes that were deleted for good. Their items are counted as "deleted" and not saved.
    """
    counts, changed = dict.fromkeys(
        ("added", "updated", "trashed", "unchanged", "conflicts", "echoes", "refused", "out_of_scope", "held"), 0), {}
    entries = ChainMap(changed, earlier, snapshot.entries)
    note = lambda place, item: None if refused is None else refused.append(dict(item=place, id=named(item)))
    for place, item in enumerate(items, 1):
        # One such item must not stop the others.
        if not isinstance(item, dict) or item.get("id") in (None, "") or not isinstance(item.get("scope"), str):
            counts["refused"] += 1
            note(place, item)
            continue
        if item["scope"] not in state["scopes"]:
            counts["out_of_scope"] += 1
            continue
        if not encodable(item["id"], item["scope"], item.get("text")):
            counts["refused"] += 1
            note(place, item)
            continue
        source = f"sync:{name}:{item['id']}"
        key = digest(source)[:32]
        row = entries.get(key)
        deleted = item.get("deleted")
        if not row and not deleted and key in gone:
            counts["deleted"] = counts.get("deleted", 0) + 1
            continue
        back = left_there(row) if row and not deleted else None
        known = back or row and row.get("source_checksum")
        text = "" if deleted or not isinstance(item.get("text"), str) else item["text"].strip()
        dated = {}
        if item.get("day") and not deleted:
            try:
                dated = dict(due=date.fromisoformat(item["day"]).isoformat())
            except (TypeError, ValueError):
                text = ""
        # One item that could not be written would stop every later page.
        if not deleted and (not text or len(text.encode()) > store.NOTE_LIMIT or len(source) > 200
                            or len(tag(name, item["scope"])) > 128
                            or not row and store.broken_lines(dict(text="", source=source, tags=[tag(name, item["scope"])]))
                            or guard.find(text) or guard.find(source) or guard.find(str(item["id"]))
                            or guard.find(tag(name, item["scope"]))):
            counts["refused"] += 1
            note(place, item)
        elif row and not back and (row.get("deleted_at") or text == row["text"]):
            counts["unchanged"] += 1
        elif row and (checksum(row["text"]) != known or trusted(row) or row["status"] == "deprecated" and not deleted and text != row["text"]):
            counts["conflicts"] += 1
        elif item.get("deleted"):
            if row:
                counts["trashed"] += 1
                changed[key] = store.revise(row, "forget", deleted_at=store.now(), source_checksum=None)
        elif row:
            if back and dated_here(row):
                dated = {}
            new = store.admit(store.revise(row, "update", text=text, source_checksum=checksum(text), deleted_at=None, **dated), row, snapshot, store.OTHERS)
            # The text can have been saved again while the note was in the trash.
            if back and brain.duplicate(snapshot, {**earlier, **changed}, row, new):
                counts["echoes"] += 1
                continue
            counts["updated"] += 1
            changed[key] = new
            counts["held"] += digests.is_held(changed[key]) and not digests.is_held(row)
        elif any(other and not other.get("deleted_at") and (other["text"], other["project"]) == (text, state["project"])
                 for other in entries.values()):
            counts["echoes"] += 1
        else:
            counts["added"] += 1
            changed[key] = store.admit(dict(store.new_entry(text, state["project"], source=source, source_checksum=checksum(text), **dated),
                                            id=key, tags=[tag(name, item["scope"]), *([digests.EVENT] if dated else [])]), None, snapshot, store.OTHERS)
            counts["held"] += digests.is_held(changed[key])
    return counts, changed


@limits.bulk
def sync(name, provider, apply=False):
    """Preview what a sync would change. With apply, write one commit per page and remember the cursor.

    refused_items names the first 20 refused ones by their page, place and ID.
    """
    state = connected(name)
    if state["paused"]:
        raise ValueError(f"{name} is paused" + (" because access was revoked." if state["revoked"] else "."))
    total, cursor, preview, number, refused = {}, state["cursor"], {}, 0, []

    def unchanged():
        """Stop when the source was paused, disconnected or changed while this run was going."""
        if status(name) != {**state, "cursor": cursor if apply else state["cursor"]}:
            raise ValueError(f"{name} changed during the sync. Nothing more was written.")

    while True:
        unchanged()
        try:
            page = provider.pages(cursor, state["scopes"])
        except RateLimited as error:
            return dict(total, applied=apply, retry_after=error.retry_after, **(dict(refused_items=refused[:20]) if refused else {}))
        except Revoked:
            with store.locked(state_path(name)):
                if status(name):
                    save(name, {**status(name), "paused": True, "revoked": True})
            raise

        def change(snapshot):
            unchanged()
            if snapshot.format == 1:
                raise ValueError("Sync needs the current storage format. Run migrate first.")
            # Begun again with each try of the commit.
            left = []
            counts, changed = plan(snapshot, name, state, page["items"], preview, left)
            return (counts, changed, left), changed if apply else {}

        # Locked from the last look at the state to the saved cursor, so that a pause cannot fall between them.
        with store.locked(state_path(name)):
            counts, changed, left = store.mutate(change, "Sync notes", writer=store.OTHERS) if apply else change(store.load())[0]
            number += 1
            refused += [dict(page=number, **item) for item in left]
            for kind, count in counts.items():
                total[kind] = total.get(kind, 0) + count
            if not apply:
                preview.update(changed)
            if page["more"] and page["cursor"] == cursor:
                raise ValueError("The provider did not move to the next page.")
            if apply:
                unchanged()
                save(name, {**state, "cursor": page["cursor"]})
        cursor = page["cursor"]
        if not page["more"]:
            return dict(total, applied=apply, **(dict(refused_items=refused[:20]) if refused else {}))
