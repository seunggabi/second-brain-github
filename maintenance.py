"""A daily check that counts what waits for the user and notes when each proposal first came up.

It changes no note. Its file on this computer holds hashes, days and counts, never text or names. Schedule it with
`reminders.py setup --maintain`, or run this file by hand.
"""
import json
import os
import sys
import tempfile
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import brain
import digest
import profiles
import store

KINDS = ("dates", "digests", "held", "links", "patterns", "stale", "summaries")
# A proposal can leave a list for a while because the lists have a limit. It is not new when it comes back.
REMEMBER_DAYS = 30


def state_path():
    return store.cache_path(store.repository()).with_suffix(".maintenance")


def is_day(value):
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def usable(state):
    try:
        return (is_day(state["day"]) and all(type(state[name][kind]) is int for name in ("waiting", "new") for kind in KINDS)
                and set(state["limited"]) <= set(KINDS) and set(state["seen"]) == set(KINDS)
                and all((first == "" or is_day(first)) and is_day(last) for found in state["seen"].values()
                        for first, last in found.values()))
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


def read():
    """Return {day, waiting, new, limited, seen: {kind: {key: [first day, last day]}}}, or None without a usable file."""
    try:
        state = json.loads(state_path().read_text("utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    return state if usable(state) else None


def summary():
    """Return what the last run counted and what was new on that day, or None before the first run.

    limited names the kinds whose number can be too low, because their lists have a limit.
    """
    state = read()
    return state and {name: state[name] for name in ("day", "waiting", "new", "limited")}


def proposals(snapshot):
    """Return the keys of everything that waits in the dashboard for all projects, and the kinds that reached a limit."""
    # weekly imports this module.
    import weekly

    week = weekly.week(snapshot, "")
    stale = brain.unarchived(snapshot, [row for row, _ in digest.stale(snapshot, "", brain.today())])
    found = dict({kind: [p["key"] for p in week[kind]] for kind in ("dates", "digests", "links", "patterns")},
                 held=[weekly.key(r["id"]) for r in digest.waiting(snapshot)],
                 stale=[weekly.key(r["id"]) for r in stale], summaries=[weekly.key(r["id"]) for r in week["summaries"]])
    projects = {r["project"] for r in brain.unarchived(snapshot, brain.live(snapshot))}
    full = lambda kind, limit: max(Counter(p["project"] for p in week[kind]).values(), default=0) >= limit
    limited = dict(dates=len(found["dates"]) >= weekly.DATED, digests=False, links=full("links", weekly.LINKS),
                   patterns=full("patterns", weekly.PATTERNS))
    return found, [kind for kind, reached in limited.items() if reached or kind != "dates" and len(projects) > weekly.PROJECTS]


def run():
    """Record what waits now. A second run on the same day changes nothing unless the notes changed."""
    on, before = brain.today(), read()
    found, limited = proposals(store.load())
    since = (date.fromisoformat(on) - timedelta(days=REMEMBER_DAYS)).isoformat()
    # What was there before the first run is not news. Its first day stays empty.
    fresh = on if before else ""
    seen = {}
    for kind in KINDS:
        past = {k: days for k, days in before["seen"][kind].items() if days[1] >= since} if before else {}
        seen[kind] = dict(sorted((past | {k: [past.get(k, [fresh])[0], on] for k in found[kind]}).items()))
    state = dict(day=on, waiting={kind: len(found[kind]) for kind in KINDS}, limited=limited, seen=seen,
                 new={kind: sum(seen[kind][k][0] == on for k in found[kind]) for kind in KINDS})
    save(state_path(), state)
    return summary()


def save(path, state):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(state, file)
        if not profiles.removed():
            os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def daily():
    """Run once a day, however often the scheduler starts it. A run that failed is tried again the next time."""
    state, on = read(), date.fromisoformat(brain.today())
    # A day later than today means the clock moved to an earlier time zone.
    if not state or state["day"] not in (on.isoformat(), (on + timedelta(days=1)).isoformat()):
        run()


def check_index():
    """Read the notes into the local copy that every search uses, and fetch again what is damaged there. Return their number.

    Vectors are kept only in the memory of each program, so there is no file of them to repair. The model is tried only
    when it is already here: a download needs the user.
    """
    def whole(sha, text):
        try:
            return store.blob_sha(text) == sha
        except UnicodeEncodeError:
            return False
    snapshot, repo = store.load(), store.repository()
    cached = store.read_cache(repo)
    damaged = {path: sha for path, (sha, text) in cached["blobs"].items() if not whole(sha, text)} if cached else {}
    if damaged:
        # The copy may be the last one, so it stays as it is until GitHub has sent every part.
        fresh = store.fetch_blobs(repo, {sha: 0 for sha in damaged.values()})
        store.write_cache(repo, cached["head"], cached["blobs"] | {path: [sha, fresh[sha]] for path, sha in damaged.items()})
        snapshot = store.load()
    if brain.model_state() == "ready":
        brain.embed(["check"])
    return len(snapshot.entries)


def main():
    try:
        found = run()
    except (ValueError, RuntimeError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print("No note was changed. Waiting for you, with what is new today:")
    for kind in KINDS:
        print(f"  {kind}: {found['waiting'][kind]}{'+' * (kind in found['limited'])} ({found['new'][kind]} new)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
