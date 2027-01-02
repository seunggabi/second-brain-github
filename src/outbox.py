"""New notes of the command line and of MCP clients that GitHub surely did not get, kept on this computer until the user decides.

Off until the user turns it on. Nothing here sends a note by itself, and no tool of an AI client reads, sends or discards one.
"""
import contextlib
import json
import os
import re
import subprocess
import uuid

import access
import activity
import profiles
import store

# A note can hold 100 KB, so the size ends it first for long ones.
MOST, MOST_BYTES = 50, 1_000_000
PENDING = re.compile("pending-[0-9a-f]{12}")
LOST = "This computer no longer keeps this note. It was sent or discarded."


class Full(ValueError):
    pass


def path():
    return profiles.home() / "outbox.json"


def switch():
    return profiles.home() / "keep-unsent.json"


def enabled():
    """Tell whether the user turned this on. A damaged file keeps nothing."""
    try:
        return json.loads(switch().read_text("utf-8"))["on"] is True
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return False


def enable(value):
    import hook

    hook.replace(switch(), json.dumps(dict(on=value)) + "\n")


def destination():
    """Name the repository and the account that a save goes to now, or None when nobody can tell without GitHub."""
    account = os.environ.get("BRAIN_GH_USER", "")
    # A token names no account.
    if not account and not any(os.environ.get(k) for k in ("GH_TOKEN", "GITHUB_TOKEN")):
        try:
            # It reads only the settings of gh.
            account = subprocess.run([store.program("gh"), "config", "get", "--host", "github.com", "user"], capture_output=True,
                                     text=True, timeout=10, stdin=subprocess.DEVNULL).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            pass
    return dict(repo=store.repository().casefold(), account=account.casefold()) if account else None


def read():
    try:
        items = json.loads(path().read_text("utf-8"))
        if isinstance(items, list) and all(isinstance(i, dict) and {"id", "at", "key", "repo", "account", "client", "sent", "note"} <= set(i)
                                           and {"text", "project"} <= set(i["note"]) for i in items):
            return items
    except FileNotFoundError:
        return []
    except (OSError, ValueError, TypeError, RecursionError):
        pass
    raise ValueError(f"{path()} cannot be read, so nothing in it was changed. Correct the file or move it away.")


def write(items):
    import hook

    hook.replace(path(), json.dumps(items, ensure_ascii=False), follow=False)


def change(key, **fields):
    """Change one kept note, or remove it without fields. Raise ValueError when it is gone."""
    with store.locked(path()):
        items = read()
        if not any(i["id"] == key for i in items):
            raise ValueError(LOST)
        write([{**i, **fields} if i["id"] == key else i for i in items if fields or i["id"] != key])


def left_out(project, snapshot=None):
    """Tell whether the user leaves out this project. One that nobody can judge now counts as left out."""
    import organize

    try:
        return bool(organize.excluded({project}, snapshot))
    except ValueError:
        return True


def save(text, project, way, **given):
    """Save a new note. When GitHub surely did not get it, keep it here if the user wants that, and say so in the error."""
    import brain
    import hook

    try:
        return brain._save(text, project, way, **given)
    except hook.REFUSED as error:
        # The exact types, because Unconfirmed is a RuntimeError too. What GitHub refuses for lack of rights is no failed delivery.
        if (type(error) not in hook.REFUSED or getattr(error, "denied", False) or not enabled() or store.REMOTE.get()
                or activity.program() == "http_api" or left_out(project)):
            raise
        note = dict(given, text=text, project=project, way=way)
        admissible(note)
        try:
            key = keep(note)
        except Full as full:
            raise RuntimeError(f"{error} The note is not saved. {full}") from error
        except (OSError, ValueError):
            # Without the reason, which can name the folder of the user.
            raise RuntimeError(f"{error} The note is not saved, and it could not be kept on this computer either.") from error
        if not key:
            raise
        # A new error, because reads that share a request also share its error.
        raise RuntimeError(f"{error} The note is not saved. It is kept only on this computer, as {key}. No tool can read or send it. "
                           "The user sends or discards it in the dashboard or with cli.py outbox.") from error


def admissible(note):
    """Refuse a note that a save would refuse whatever the repository holds: a secret, orders or its size."""
    import tasks

    if note.get("due"):
        tasks.due_of(note["due"])
    fields = {k: note.get(k) for k in ("tags", "source", "task", "valid_from", "valid_until") if note.get(k) is not None}
    new = {**store.new_entry(note["text"], note["project"]), **fields}
    empty = store.Snapshot(repo="", branch="", head="", format=2, entries={}, files={})
    store.prepared(empty, {new["id"]: new}, **note["way"])


def keep(note):
    """Write a note that is admissible to this computer and return its pending ID, or None when nobody can tell which account it is for."""
    if not (place := destination()):
        return None
    # As it comes back from the file, so that the same note is known again.
    note = json.loads(json.dumps(note))
    client = store.WRITER.get() == store.CLIENT
    with store.locked(path()):
        items = read()
        for item in items:
            if item["note"] == note and item["client"] == client and {k: item[k] for k in place} == place:
                return item["id"]
        item = dict(place, id=f"pending-{uuid.uuid4().hex[:12]}", key=uuid.uuid4().hex, at=store.now(), client=client, sent=False, note=note)
        items.append(item)
        if len(items) > MOST or len(json.dumps(items, ensure_ascii=False).encode()) > MOST_BYTES:
            raise Full("It was not kept on this computer either, because too many notes wait here. Send or discard some with cli.py outbox.")
        write(items)
        return item["id"]


def waiting():
    """Return what is kept, oldest first. Of another account or repository, or of a project that is left out, only that it is there."""
    # The page asks at each load, and the account can take a start of gh.
    if not (items := read()):
        return []
    place, found = destination(), []
    for item in items:
        row, note = dict(id=item["id"], at=item["at"]), item["note"]
        if not place or {k: item[k] for k in place} != place:
            row["state"] = "elsewhere"
        elif left_out(note["project"]):
            row["state"] = "excluded"
        else:
            row.update(state="unclear" if item["sent"] else "waiting", project=note["project"], text=note["text"],
                       tags=note.get("tags") or [], due=note.get("due"), task=bool(note.get("task")), by="AI client" if item["client"] else "you")
        found.append(row)
    return found


def mine(key):
    item = next((i for i in read() if i["id"] == key), None) if PENDING.fullmatch(str(key)) else None
    if not item:
        raise ValueError(LOST if PENDING.fullmatch(str(key)) else "Give the ID of a kept note, such as pending-0123456789ab.")
    if not (place := destination()) or {k: item[k] for k in place} != place:
        raise ValueError("This note is for another account or repository. Use that one to send or discard it.")
    return item


def by_user():
    if store.WRITER.get() == store.CLIENT:
        raise ValueError("Only the user can send or discard a kept note, in the dashboard or on the command line.")


def discard(key):
    by_user()
    mine(key)
    change(key)
    return dict(id=key, discarded=True)


def send(key):
    """Save a kept note now that the user asks for it. It has one note ID for good, so no try and no second sender doubles it."""
    import brain
    import hook

    by_user()
    item = mine(key)
    note, before = dict(item["note"]), item["sent"]

    def sending(snapshot, _):
        # Of the names that a project had before only the notes know.
        if left_out(note["project"], snapshot):
            raise ValueError("This project is left out, or nobody can tell now whether it is, so the note is not sent. Change the exclusion first, or discard the note.")
        if before and snapshot.format == 2:
            file = store.entry_path(item["key"])
            if file in snapshot.skipped:
                raise ValueError("This note arrived before, but its file in the repository is damaged. Nothing was sent.")
            if store.api(f"repos/{snapshot.repo}/commits?sha={snapshot.head}&path={file}&per_page=1"):
                raise ValueError("An earlier try saved this note, and it was deleted for good since. It is not sent again. Discard it here.")
        # Without this mark nothing tells after a restart that it may have arrived. It fails when another window discarded the note.
        change(key, sent=True)

    way = dict(note.pop("way"))
    if "owns" in way:
        way["owns"] = tuple(way["owns"])
    token = store.WRITER.set(store.CLIENT if item["client"] else store.USER)
    try:
        # The user sends it, whatever the client may do now.
        lifted = access.LIFTED.set(True)
        try:
            with store.checked(sending):
                made = brain._save(way=way, written=item["at"], key=item["key"], **note)
        finally:
            access.LIFTED.reset(lifted)
    except hook.REFUSED as error:
        # GitHub surely did not get it, so the next try has nothing to look for.
        if type(error) in hook.REFUSED and not before:
            with contextlib.suppress(ValueError, OSError):
                change(key, sent=False)
        raise
    finally:
        store.WRITER.reset(token)
    # Another sender removed it already, or the next try finds the note by its ID.
    with contextlib.suppress(ValueError, OSError):
        change(key)
    return dict(made, pending=key)
