"""A daily check that counts what waits for the user and notes when each proposal first came up.

It changes no note. Its file on this computer holds hashes, days and counts, never text or names. Schedule it with
`reminders.py setup --maintain`, or run this file by hand.
"""
import json
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

import brain
import digest
import profiles
import store

KINDS = ("dates", "digests", "links", "patterns", "stale", "summaries")


def state_path():
    return store.cache_path(store.repository()).with_suffix(".maintenance.json")


def is_day(value):
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def read():
    """Return {day, seen: {kind: {key: day it first came up}}}, or None without a usable file."""
    try:
        state = json.loads(state_path().read_text("utf-8"))
        usable = (is_day(state["day"]) and set(state["seen"]) == set(KINDS) and all(
            isinstance(k, str) and (day == "" or is_day(day)) for found in state["seen"].values() for k, day in found.items()))
        return state if usable else None
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None


def summary():
    """Return what the last run counted and what was new on that day, or None before the first run."""
    state = read()
    return state and dict(day=state["day"], waiting={kind: len(found) for kind, found in state["seen"].items()},
                          new={kind: sum(day == state["day"] for day in found.values()) for kind, found in state["seen"].items()})


def proposals(snapshot):
    """Return the keys of everything that the review pages of the dashboard propose for all projects."""
    # weekly imports this module.
    import weekly

    week = weekly.week(snapshot, "")
    stale = brain.unarchived(snapshot, [row for row, _ in digest.stale(snapshot, "", brain.today())])
    return dict({kind: [p["key"] for p in week[kind]] for kind in ("dates", "digests", "links", "patterns")},
                stale=[weekly.key(r["id"]) for r in stale], summaries=[weekly.key(r["id"]) for r in week["summaries"]])


def run():
    """Record what waits now. A second run on the same day changes nothing unless the notes changed."""
    on, before = brain.today(), read()
    found = proposals(store.load())
    # What was there before the first run is not news. Its day stays empty.
    fresh = on if before else ""
    seen = {kind: {k: before["seen"][kind].get(k, fresh) if before else fresh for k in sorted(found[kind])} for kind in KINDS}
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(dict(day=on, seen=seen), file)
        if not profiles.removed():
            os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return summary()


def daily():
    """Run once a day, however often the scheduler starts it. A run that failed is tried again the next time."""
    state, on = read(), date.fromisoformat(brain.today())
    # A day later than today means the clock moved to an earlier time zone.
    if not state or state["day"] not in (on.isoformat(), (on + timedelta(days=1)).isoformat()):
        run()


def main():
    try:
        found = run()
    except (ValueError, RuntimeError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print("No note was changed. Waiting for you, with what is new today:")
    for kind in KINDS:
        print(f"  {kind}: {found['waiting'][kind]} ({found['new'][kind]} new)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
