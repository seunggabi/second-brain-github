"""Named profiles, each with its own repository, account, copy of the notes and settings on this computer.

A process gets its profile from BRAIN_PROFILE when it starts and keeps it. Without one, everything is as before.
"""
import json
import os
import re
from pathlib import Path

NAME = r"[a-z0-9][a-z0-9-]{0,39}"
SETTINGS = ("BRAIN_REPO", "BRAIN_GH_USER")


REMOVED = ("second-brain-github was removed from this computer, so this program has stopped answering. "
           "Close it, or restart it after a new setup.")
_file = Path(__file__).resolve()
# Setup copies the program to ~/.second-brain-github/versions/VERSION. A source checkout has no such folder above it.
_setup = _file.parents[2] / "config.json" if len(_file.parents) > 2 and _file.parents[1].name == "versions" and (
    _file.parents[2].name == ".second-brain-github") else None
_removed = False


def removed():
    """Say whether uninstall ran since this process started. It keeps saying so, also after a new setup.

    An update replaces files or adds a version, but never takes away the settings of setup.
    """
    global _removed
    _removed = _removed or bool(_setup) and not _file.exists() and not _setup.exists()
    return _removed


def base():
    return Path.home() / ".second-brain-github"


def chosen():
    name = os.environ.get("BRAIN_PROFILE", "")
    if name and not re.fullmatch(NAME, name):
        raise ValueError("BRAIN_PROFILE must be a name of lower-case letters, digits and hyphens.")
    return name


def home():
    """Return the folder for settings and captures of this profile."""
    return base() / "profiles" / chosen() if chosen() else base()


def read(name):
    try:
        found = json.loads((base() / "profiles" / name / "profile.json").read_text("utf-8"))
        repo, account = found["repo"], found["account"]
        if re.fullmatch(r"[\w-]+/[\w.-]+", repo, re.ASCII) and re.fullmatch(r"[\w-]+", account, re.ASCII):
            return repo, account
    except FileNotFoundError:
        raise ValueError(f"There is no profile {name}. Create it with profile_add.") from None
    except (OSError, ValueError, KeyError, TypeError):
        pass
    raise ValueError(f"The profile {name} cannot be read. Fix or replace its profile.json.")


def team(name=None):
    """Say whether a profile is marked as one that other people use too. See team.py."""
    name = chosen() if name is None else name
    try:
        return bool(name) and json.loads((base() / "profiles" / name / "profile.json").read_text("utf-8")).get("team") is True
    except (OSError, ValueError, AttributeError):
        return False


def activate():
    """Point this process at its profile. Return what is wrong, so that commands that need no profile still work."""
    try:
        name = chosen()
        if not name:
            return None
        for key, value in zip(SETTINGS, read(name)):
            if os.environ.get(key, value).casefold() != value.casefold():
                raise ValueError(f"{key} and the profile {name} name different values. Remove one of the two settings.")
            os.environ[key] = value
    except ValueError as error:
        return str(error)
    root = Path(os.environ.get("BRAIN_CACHE_DIR") or Path.home() / ".cache" / "second-brain-github")
    # A program that this one starts inherits the folder of the profile.
    if root.parts[-2:] != ("profiles", name):
        os.environ["BRAIN_CACHE_DIR"] = str(root / "profiles" / name)
    return None


PROBLEM = activate()
_announced = False


def announce():
    """Name the identity on the error output before the first write of a process."""
    global _announced
    if chosen() and not _announced:
        import sys

        print(f"Writing to {os.environ['BRAIN_REPO']} as {os.environ['BRAIN_GH_USER']} (profile {chosen()}).", file=sys.stderr)
        _announced = True


def add(name, repo, account, team=False):
    """Create a profile. An existing one is never changed, except that team marks one with the same repository and account."""
    if not re.fullmatch(NAME, name) or not re.fullmatch(r"[\w-]+/[\w.-]+", repo, re.ASCII) \
            or not re.fullmatch(r"[\w-]+", account, re.ASCII):
        raise ValueError("Use a name of lower-case letters, digits and hyphens, then owner/repo and a GitHub account.")
    folder = base() / "profiles" / name
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        with os.fdopen(os.open(folder / "profile.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w",
                       encoding="utf-8") as file:
            json.dump(dict(repo=repo, account=account, **(dict(team=True) if team else {})), file)
    except FileExistsError:
        if team and read(name) == (repo, account):
            part = folder / "profile.json.part"
            with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
                json.dump(dict(repo=repo, account=account, team=True), file)
            os.replace(part, folder / "profile.json")
            return dict(profile=name, repo=repo, account=account, use="It is marked as a team now.")
        raise ValueError(f"The profile {name} already exists.") from None
    return dict(profile=name, repo=repo, account=account, use=f"Set BRAIN_PROFILE={name} for the program that should use it.")


def show():
    """Return the identity that this process uses, and the names of the other profiles."""
    if PROBLEM:
        raise ValueError(PROBLEM)
    names = sorted(p.parent.name for p in (base() / "profiles").glob("*/profile.json"))
    return dict(profile=chosen() or "none", repo=os.environ.get("BRAIN_REPO", ""),
                account=os.environ.get("BRAIN_GH_USER") or "the account gh uses", settings=str(home()), profiles=names)
