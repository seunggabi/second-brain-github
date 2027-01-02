"""Whether the copy of the notes and their vectors may be on the disk of this computer. They are not encrypted there.

Without them each program keeps what it read in its own memory until it ends.
"""
import json
import re

import profiles

# What this process read, while nothing may be on the disk: {repository: what read_cache returns}.
HELD = {}
LEFT = ("The setting is changed and nothing new is written, but files with text of notes or its vectors are still in the cache folder."
        " Close the other programs that use your notes, then turn it off again. For the copy of another repository, run disk --clear --apply with that repository.")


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


def holds_text(start):
    """Tell from its first 100 bytes whether a file is a copy of notes, a file of vectors or one of stored answers."""
    return bool(re.match(rb'\{"(?:version|vectors)": 1, "repo": |\{"[0-9a-f]{64}": \{', start))


def left():
    """Return the files of every repository of this profile that still hold text of notes or vectors. One that cannot be read counts."""
    import operations
    import store

    found = []
    for folder in (store.cache_path(store.repository()).parent, operations.spare().parent):
        for path in folder.iterdir() if folder.is_dir() else ():
            try:
                if path.is_dir() or path.suffix not in ("", ".json", ".vectors", ".operations"):
                    continue
                with path.open("rb") as file:
                    if not holds_text(file.read(100)):
                        continue
                # Without the answers, the records name IDs and times only.
                if path.suffix == ".operations" and not any(r.get("result") for r in json.loads(path.read_text("utf-8")).values()):
                    continue
            except FileNotFoundError:
                continue
            except (OSError, ValueError, AttributeError):
                pass
            found.append(path)
    return found


def switch(value):
    import care
    import hook

    if not value:
        # Refuses a copy that may be the last one of a deleted repository, before anything changes.
        care.disk_use(clear=True)
    hook.replace(file(), json.dumps(dict(on=value)) + "\n")
    if value:
        return HELD.clear()
    care.disk_use(clear=True, apply=True)
    if left():
        raise ValueError(LEFT)
