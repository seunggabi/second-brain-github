"""Numbers that the user chose, in small files. They are read again each time, so a change counts at once in every process.

A list or a search reads them once, not for each note.
"""
import json
import os

import profiles

# No value may switch a protection off: 60 notes within 10 minutes still wait, and at 30 percent few instructions come up wrongly.
RANGES = dict(old_note_days=(90, 1095), burst_notes=(10, 60), trigger_least_meaning=(30, 100), snippet_length=(100, 1000),
              decision_review_days=(1, 365))


def path():
    return profiles.home() / "choices.json"


def load(file):
    """Return what the file holds, or nothing without a file. Only the settings name one that cannot be read."""
    # On Windows a folder reads as "permission denied", so look first. This program never removes it.
    if os.path.isdir(file()):
        raise ValueError(f"{file()} is a folder, so the defaults count for all numbers in it. Move the folder away.")
    try:
        found = json.loads(file().read_text("utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError):
        found = None
    if not isinstance(found, dict):
        raise ValueError(f"{file()} cannot be read, so the defaults count for all numbers in it. Correct the file, or save a number here to start a new one.")
    return found


def read(file, ranges):
    """Return the numbers that were chosen. What is damaged or out of its range counts as not chosen, so that nothing stops."""
    try:
        found = load(file)
    except ValueError:
        found = {}
    return {k: v for k, (low, high) in ranges.items() if type(v := found.get(k)) is int and low <= v <= high}


def write(file, ranges, name, value):
    import hook
    import store

    with store.locked(file()):
        if os.path.isdir(file()):
            load(file)
        hook.replace(file(), json.dumps(dict(read(file, ranges), **{name: value})) + "\n")


def numbers():
    return read(path, RANGES)


def chosen(name, default, known=None):
    """Return one number. known: what numbers() gave, for a call that needs several and reads the file once."""
    return (numbers() if known is None else known).get(name, default)
