"""Bring notes from another service into one project: connect, status, pause, sync, scope change, disconnect.

No real provider exists yet. A provider has a method pages(cursor, scopes) that returns
dict(items, cursor, more), where an item is dict(id, scope, text) or dict(id, scope, deleted=True).
It raises RateLimited or Revoked. It keeps its own credentials: nothing here stores one.
"""
import hashlib
import json
import re
from collections import ChainMap

import guard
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
    return store.cache_path(store.repository()).parent / "sync" / f"{name}.json"


def status(name):
    path = state_path(name)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
        if {"project", "scopes", "cursor", "paused", "revoked"} <= set(data):
            return data
    except (ValueError, TypeError, RecursionError):
        pass
    raise ValueError(f"{path} is damaged. Remove it and connect again; notes are not copied twice.")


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


def connect(name, project, scopes):
    if status(name):
        raise ValueError(f"{name} is already connected.")
    return save(name, dict(project=store.composed(project), scopes=sorted(scopes), cursor=None,
                           paused=False, revoked=False))


def pause(name, paused=True):
    state = connected(name)
    return save(name, {**state, "paused": paused, "revoked": paused and state["revoked"]})


def change_scopes(name, scopes):
    """Start over, so that newly chosen scopes bring their older items. Notes of dropped scopes stay."""
    return save(name, {**connected(name), "scopes": sorted(scopes), "cursor": None})


def disconnect(name):
    """Forget the cursor. The notes stay."""
    state_path(name).unlink(missing_ok=True)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def plan(snapshot, name, state, items, earlier):
    """Return (counts, changed entries) for one page. Edits made here are never overwritten or removed."""
    counts, changed = dict.fromkeys(
        ("added", "updated", "trashed", "unchanged", "conflicts", "echoes", "refused", "out_of_scope"), 0), {}
    entries = ChainMap(changed, earlier, snapshot.entries)
    for item in items:
        if item["scope"] not in state["scopes"]:
            counts["out_of_scope"] += 1
            continue
        source = f"sync:{name}:{item['id']}"
        key = digest(source)[:32]
        row = entries.get(key)
        text = "" if item.get("deleted") else item["text"].strip()
        if not item.get("deleted") and (not text or guard.find(text) or guard.find(str(item["id"]))):
            counts["refused"] += 1
        elif row and row.get("deleted_at"):
            counts["unchanged"] += 1
        elif row and text == row["text"]:
            counts["unchanged"] += 1
        elif row and digest(row["text"]) != row.get("source_checksum"):
            counts["conflicts"] += 1
        elif item.get("deleted"):
            if row:
                counts["trashed"] += 1
                changed[key] = store.revise(row, "forget", deleted_at=store.now())
        elif row:
            counts["updated"] += 1
            changed[key] = store.revise(row, "update", text=text, source_checksum=digest(text))
        elif any(other and not other.get("deleted_at") and (other["text"], other["project"]) == (text, state["project"])
                 for other in entries.values()):
            counts["echoes"] += 1
        else:
            counts["added"] += 1
            changed[key] = dict(store.new_entry(text, state["project"], source=source, source_checksum=digest(text)),
                                id=key)
    return counts, changed


def sync(name, provider, apply=False):
    """Preview what a sync would change. With apply, write one commit per page and remember the cursor."""
    state = connected(name)
    if state["paused"]:
        raise ValueError(f"{name} is paused" + (" because access was revoked." if state["revoked"] else "."))
    total, cursor, preview = {}, state["cursor"], {}
    while True:
        try:
            page = provider.pages(cursor, state["scopes"])
        except RateLimited as error:
            return dict(total, applied=apply, retry_after=error.retry_after)
        except Revoked:
            save(name, {**connected(name), "paused": True, "revoked": True})
            raise

        def change(snapshot):
            if snapshot.format == 1:
                raise ValueError("Sync needs the current storage format. Run migrate first.")
            counts, changed = plan(snapshot, name, state, page["items"], preview)
            return (counts, changed), changed if apply else {}

        counts, changed = store.mutate(change, "Sync notes") if apply else change(store.load())[0]
        for kind, number in counts.items():
            total[kind] = total.get(kind, 0) + number
        if not apply:
            preview.update(changed)
        if page["more"] and page["cursor"] == cursor:
            raise ValueError("The provider did not move to the next page.")
        cursor = page["cursor"]
        if apply:
            save(name, {**connected(name), "cursor": cursor})
        if not page["more"]:
            return dict(total, applied=apply)
