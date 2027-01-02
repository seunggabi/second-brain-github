"""Whether the copy of the notes and their vectors may be on the disk of this computer. They are not encrypted there.

Without them each program keeps what it read in its own memory until it ends.
"""
import json

import profiles

# What this process read, while nothing may be on the disk: {repository: what read_cache returns}.
HELD = {}
LEFT = "The setting is changed and nothing new is written, but not every file could be deleted. Run disk --clear --apply."


def file():
    return profiles.home() / "local-copy.json"


def chosen():
    """Return the choice of the user. Raise ValueError for a file that cannot be read."""
    try:
        found = json.loads(file().read_text("utf-8"))["on"]
    except FileNotFoundError:
        return True
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        found = None
    if type(found) is not bool:
        raise ValueError("local-copy.json cannot be read, so no copy of your notes is written. Set local_copy again.")
    return found


def on():
    """Tell whether the disk may hold a copy. Nobody knows with a damaged file, so then it may not."""
    try:
        return chosen()
    except ValueError:
        return False


def switch(value):
    import care
    import hook

    if not value:
        # Refuses a copy that may be the last one of a deleted repository, before anything changes.
        care.disk_use(clear=True)
    hook.replace(file(), json.dumps(dict(on=value)) + "\n")
    if value:
        return HELD.clear()
    if "refused" in care.disk_use(clear=True, apply=True):
        raise ValueError(LEFT)
