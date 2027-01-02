"""Delete notes in the trash for good, by hand or after a number of days that the user chose.

Only the user can do this, on the page or on the command line. An AI client has forget, which undo takes back.
"""
import json
import math
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

import brain
import digest
import limits
import organize
import store

STAYS = ("This removes the notes from the current files of your repository, and undo cannot bring them back. Their text stays in "
         "the Git history there, and in clones, exports, backups and open pull requests. Importing an old export brings them back. "
         f"If a note held a secret, change the secret first. To take the text out of the history, follow {store.ERASE_GUIDE}")
LONGEST = 3650


def user_only():
    if store.WRITER.get() == store.CLIENT:
        raise ValueError("Only the user can delete a memory for good, in the dashboard or on the command line.")


def since(row):
    """Return when a note went to the trash, or None if that is not certain."""
    # An undo can put a note back into the trash with the time of its first delete, and only the last change tells that.
    times = [datetime.fromisoformat(row[k]) for k in ("deleted_at", "updated_at") if row.get(k)]
    return max(times) if all(t.tzinfo for t in times) else None


def deletion(row):
    """Return the change that moved a note to the trash, or None when its history does not hold it."""
    # An undo can put it back there, so this is the last change that did, not the first delete.
    return next((h for h in reversed(row["history"]) if not h["before"].get("deleted_at")), None)


def deleted_by(row):
    """Name who moved a note to the trash, or "" when its history does not say."""
    found = deletion(row)
    return store.signer(found) if found else ""


def comes_back(row):
    """Return the revision that a restore goes back to, or None. A rename of the project counts a revision in the trash too."""
    found = deletion(row)
    return found["before"]["revision"] if found else None


def days_left(row, chosen):
    """Return the days until the retention period deletes a note in the trash, 0 if it is due, or None without one."""
    try:
        at = since(row) if chosen else None
        return max(0, math.ceil((at + timedelta(days=chosen) - datetime.now(timezone.utc)) / timedelta(days=1))) if at else None
    except (ValueError, OverflowError, TypeError):
        return None


def expired(row, before):
    try:
        at = since(row)
    except (ValueError, OverflowError, TypeError):
        return False
    return bool(at) and at < before


def check_clock():
    """Refuse to count days when the clock of this computer is far ahead, because every note would look old."""
    # The limit starts again within an hour, by the clock of GitHub.
    if time.time() - store.api("rate_limit")["resources"]["core"]["reset"] > 24 * 60 * 60:
        raise ValueError("The clock of this computer is more than a day ahead. Correct it first. Nothing was deleted.")


def purge(items=(), apply=False, days=None):
    """Delete notes in the trash for good, in one commit. Read-only without apply.

    items: the id and revision of each one as the trash shows it. days: instead of items, all that are in there for longer.
    """
    user_only()

    def change(snapshot):
        if snapshot.format == 1:
            raise ValueError(f"The original format has no trash. {store.MIGRATE_HINT}")
        gone = {k: r for k, r in snapshot.entries.items() if r.get("deleted_at")}
        if days is None:
            if not items or any(i.id not in gone or gone[i.id]["revision"] != i.revision for i in items):
                raise ValueError("A memory changed, or is not in the trash. Look at the trash again. Nothing was deleted.")
            chosen = [gone[k] for k in dict.fromkeys(i.id for i in items)]
        else:
            before = datetime.now(timezone.utc) - timedelta(days=days)
            chosen = [r for r in gone.values() if expired(r, before)]
            if apply and chosen:
                check_clock()
        chosen, left = chosen[:store.FILES_PER_COMMIT], len(chosen) - store.FILES_PER_COMMIT
        links = [{e["target"] for e in r["links"]} for r in snapshot.entries.values() if not r.get("deleted_at")]
        notes = [dict(id=r["id"], title=digest.HELD_TEXT if digest.is_held(r) else organize.title(r), project=r["project"],
                      deleted_at=r["deleted_at"], linked_from=sum(r["id"] in targets for targets in links), **store.mark(r)) for r in chosen]
        going = {r["id"] for r in chosen}
        orphans = sum(not r.get("deleted_at") and digest.is_digest(r) and bool(going & set(digest.drawn_from(r))) for r in snapshot.entries.values())
        # They do not come back by themselves, because what replaced them may have been right. The user has to know about them.
        replaced = {k for r in chosen for k in brain.supersedes(r)} - {k for r in snapshot.entries.values() if r["id"] not in going for k in brain.supersedes(r)}
        outdated = [r for k in sorted(replaced) if (r := snapshot.entries.get(k)) and not r.get("deleted_at") and r["status"] == "deprecated"]
        return dict(applied=apply, count=len(notes), left=max(0, left), notes=notes, digests_hidden=orphans, stays=STAYS,
                    still_deprecated=[dict(id=r["id"], title=digest.HELD_TEXT if digest.is_held(r) else organize.title(r), **store.mark(r)) for r in outdated]), {r["id"]: None for r in chosen}
    return store.mutate(change, "Delete permanently") if apply else change(store.load())[0]


# ---- after a number of days ----

def path():
    return store.cache_path(store.repository()).with_suffix(".trash")


def days():
    """Return after how many days this computer deletes notes in the trash, or None for never. A damaged file means never."""
    try:
        found = json.loads(path().read_text("utf-8"))["days"]
        return found if type(found) is int and 1 <= found <= LONGEST else None
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None


def retention(new=None, apply=False):
    """Show or set the number of days, 0 for never, and delete what is older. Read-only without apply."""
    import hook

    user_only()
    if new is not None and (type(new) is not int or not 0 <= new <= LONGEST):
        raise ValueError(f"Choose 1 to {LONGEST} days, or 0 to keep notes in the trash.")
    chosen = (days() if new is None else new) or None
    # Before the setting is saved, so that a failure leaves it as it was.
    done = purge(apply=apply, days=chosen) if chosen else dict(applied=apply, count=0, left=0, notes=[])
    if apply and new is not None:
        path().parent.mkdir(parents=True, exist_ok=True)
        hook.replace(path(), json.dumps(dict(days=chosen)) + "\n")
    return dict(days=days(), **done)


def start():
    """Delete what is due in the background when the dashboard starts, if the user turned it on."""
    if days():
        thread = threading.Thread(target=quietly, daemon=True)
        thread.start()
        return thread


def quietly():
    try:
        with limits.background():
            retention(apply=True)
    except limits.Deferred as error:
        print(error, file=sys.stderr)
    except Exception as error:
        print(f"Old notes stay in the trash for now ({type(error).__name__}). Run: cli.py retention --apply", file=sys.stderr)
