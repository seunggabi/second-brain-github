"""Say which abilities an export needs from the program that reads it, and check a backup without GitHub."""
import json
import re
import tomllib
from pathlib import Path
from typing import get_args

import activity
import backup_lines
import brain
import portability
import store
import tasks

MANIFEST = 1
# A file made by hand can hold any number of names.
MOST = 20
# A name from a file is shown only in this form, because anything else could be text of a note.
NAME = re.compile(r"[a-z_]{1,40}")
NEED = re.compile(r"[a-z_]{1,40}([.=][a-z_]{1,40})?")
NUMBER = re.compile(r"[0-9]{1,4}(\.[0-9]{1,4}){0,2}")
# What tasks.is_repeat knows.
RULE = ("every", "timezone", "occurrence", "day", "done", "note")
STATUSES = ("active", "canonical", "draft", "deprecated")
RESTART = ("The dashboard and AI clients keep the version they started with. If one of them refuses this file, "
           "restart it after the update.")


def version():
    """Return the version of the installed files, which can be newer than a program that still runs."""
    here = Path(__file__).resolve().parent
    # Setup copies the program without its src folder.
    file = next(f for f in (here / "pyproject.toml", here.parent / "pyproject.toml") if f.is_file())
    return tomllib.loads(file.read_text("utf-8"))["project"]["version"]


def supported():
    """Return every ability of this version. A field, a name in the history or a value that a later version adds is not in here."""
    return {*portability.OPTIONAL, *(f"history.{k}" for k in store.SIGNED), *(f"by={k}" for k in activity.NAMES),
            *(f"link={k}" for k in get_args(brain.LINKS)), *(f"status={k}" for k in STATUSES), *(f"task={k}" for k in brain.TASKS),
            *(f"repeat={k}" for k in (*tasks.EVERY, "never")), *(f"repeat.{k}" for k in RULE)}


def needs(row):
    """Return the abilities that reading a note takes, also those that this version does not have.

    They come from the note itself, so a new field is named here without another list. Damaged parts are left out.
    """
    found = set()

    def value(name, given):
        if isinstance(given, str):
            found.add(f"{name}={given}")

    def state(part, known):
        found.update(set(part) - known)
        value("status", part.get("status"))
        value("task", part.get("task"))
        if isinstance(part.get("repeat"), dict):
            value("repeat", part["repeat"].get("every"))
            found.update(f"repeat.{k}" for k in part["repeat"])
        for link in part["links"] if isinstance(part.get("links"), list) else ():
            if isinstance(link, dict):
                value("link", link.get("type"))

    state(row, {*portability.REQUIRED, "id", "history"})
    for entry in row["history"] if isinstance(row.get("history"), list) else ():
        if isinstance(entry, dict):
            found.update(f"history.{k}" for k in set(entry) - {"action", "at", "before"})
            value("by", entry.get("by"))
            if isinstance(entry.get("before"), dict):
                state(entry["before"], {*portability.REQUIRED})
    return found


def manifest(notes):
    """Return what the header of an export says about its reader. Readers from before this ignore it."""
    found = set().union(*(needs(n) for n in notes if isinstance(n, dict)))
    return dict(manifest=MANIFEST, version=version(), needs=sorted(n for n in found if NEED.fullmatch(n)))


def plain(need):
    """Name an ability without quoting anything that could be text."""
    if re.match(r"(status|task|link|by|repeat)=", need):
        return f"a value of {need.partition('=')[0]}"
    group, _, name = need.rpartition(".") if need.startswith(("history.", "repeat.")) else ("", "", need)
    where = dict(history=" in the history", repeat=" in the rule of a repeating task").get(group, "")
    return f"{name}{where}" if NAME.fullmatch(name) else f"a field with an unusual name{where}"


def lines_of(text, count):
    """Return the line on which each note begins, or [] when that cannot be told."""
    first, *rest = text.split("\n")
    try:
        header = json.loads(first)
    except ValueError:
        header = None
    if isinstance(header, dict) and "notes" not in header:
        found = [number for number, line in enumerate(rest, 2) if line.strip()]
    else:
        found, decoder, start = [], json.JSONDecoder(), re.search(r'"notes"\s*:\s*\[', text)
        at, line, seen = start.end() if start else len(text), 1, 0
        try:
            while True:
                at = re.compile(r"[\s,]*").match(text, at).end()
                if text[at:at + 1] in ("", "]"):
                    break
                line, seen = line + text.count("\n", seen, at), at
                found.append(line)
                at = decoder.raw_decode(text, at)[1]
        except (ValueError, RecursionError):
            return []
    return found if len(found) == count else []


def broken_line(text):
    """Return the line of the first JSON error, or None."""
    first, *rest = text.split("\n")
    try:
        header = json.loads(first)
    except (ValueError, RecursionError):
        header = None
    try:
        if not isinstance(header, dict) or "notes" in header:
            json.loads(text)
            return None
    except json.JSONDecodeError as error:
        return error.lineno
    except (ValueError, RecursionError):
        return None
    for number, line in enumerate(rest, 2):
        try:
            if line.strip():
                json.loads(line)
        except (ValueError, RecursionError):
            return number


def newer(given):
    """Say which version reads the file. given: the version that the header names, if it does."""
    own = version()
    if isinstance(given, str) and NUMBER.fullmatch(given) and [int(n) for n in given.split(".")] > [int(n) for n in re.findall(r"\d+", own)[:3]]:
        return f"Update second-brain-github to version {given} or later. This is {own}. {RESTART}"
    return f"Update second-brain-github. The file needs a newer state of the program than this one, which calls itself {own}. {RESTART}"


def check_backup(path):
    """Say whether this version can restore an export file. It reads the file, and nothing else."""
    def report(result, advice, **more):
        return dict(result=result, advice=advice, **more)

    def damaged(why, **more):
        return report("damaged", f"{why} Use another backup. Nothing was changed.", **more)

    streamed = backup_lines.header(path)
    raw = b"" if streamed else Path(path).read_bytes()
    try:
        if streamed:
            document = streamed
            count, checksum = backup_lines.summed(path)
        else:
            text = raw.decode("utf-8-sig")
            document = portability.parse(text)
    except backup_lines.Broken as error:
        return damaged("The file is not valid JSON. It is cut off or was changed." if error.text else "The file is no readable text.", line=error.line)
    except UnicodeDecodeError as error:
        return damaged("The file is no readable text.", line=raw.count(b"\n", 0, error.start) + 1)
    except (ValueError, RecursionError):
        line = broken_line(text)
        return damaged("The file is not valid JSON. It is cut off or was changed.", **(dict(line=line) if line else {}))
    if not isinstance(document, dict) or document.get("format") != portability.KIND:
        raise ValueError("This file is not a second-brain-github export.")
    header = document.get("reader")
    given = header.get("version") if isinstance(header, dict) else None
    number = document.get("version")
    if type(number) is not int or number < 1:
        return damaged("The header of the file has no valid version.", line=1)
    if number > portability.VERSION:
        return report("needs a newer version", newer(given), unsupported=["the format of the file"])
    if streamed and document.get("count") != count:
        return damaged(portability.WRONG_COUNT)
    if streamed and checksum and document.get("sha256") != checksum:
        return damaged(portability.WRONG_SUM)
    if streamed and checksum:
        numbered = backup_lines.rows(path)
    else:
        try:
            portability.read(path if streamed else raw, compose=False)
        except ValueError as error:
            return damaged(str(error))
        if streamed:
            count, numbered = document["count"], backup_lines.rows(path)
        else:
            count = len(document["notes"])
            numbered = zip(lines_of(text, count) or [None] * count, document["notes"])
    known, later, wrong, filtered, whole, aside = supported(), [], [], [], 0, {}
    for line, position, row, key, reason, formed in backup_lines.judged(numbered):
        set_aside(row, aside)
        whole += formed and key is not None
        place = dict(line=line) if line else dict(note=position)
        if reason and key:
            place["id"] = key
        unknown = needs(row) - known if isinstance(row, dict) else set()
        if not reason:
            continue
        if formed:
            filtered.append(dict(place, reason=reason))
        elif unknown and "id" in place and not broken(row):
            later.append(dict(place, unsupported=sorted({plain(n) for n in unknown})[:MOST]))
        else:
            wrong.append(dict(place, reason=reason))
    # The header is not under the checksum, so it can only add a need. The notes say by themselves what they use.
    asked = header.get("needs") if isinstance(header, dict) else None
    extra = {n for n in asked if n not in known} if isinstance(asked, list) and all(isinstance(n, str) for n in asked) else set()
    about = header is None or isinstance(header, dict) and header.get("manifest") == MANIFEST and isinstance(asked, list)
    unsupported = sorted({plain(n) for n in extra} | (set() if about else {"the description of the reader in the header"}) | {name for item in later for name in item["unsupported"]})
    if len(unsupported) > MOST:
        unsupported = [*unsupported[:MOST], f"{len(unsupported) - MOST} more"]
    found = dict(notes=count, can_restore=whole - len(filtered), **(dict(unsupported=unsupported) if unsupported else {}),
                 **(dict(newer_notes=later) if later else {}), **(dict(damaged_notes=wrong) if wrong else {}),
                 **(dict(refused=filtered) if filtered else {}), **{why: aside[why] for why in ASIDE.values() if why in aside})
    if wrong:
        return damaged("The file is whole, but the named notes in it are broken." + (f" Other notes need more: {newer(given)}" if unsupported else ""), **found)
    if unsupported:
        return report("needs a newer version", newer(given), **found)
    return report("can be restored", f"This version can restore the file. {RESTART}", **found)


def broken(row):
    """Tell whether something is wrong with a note beside what a newer version added to it."""
    known = supported()
    entries = row["history"] if isinstance(row.get("history"), list) else None
    # Without what says who made a change, which is where a later version can add a value.
    plainly = [{k: v for k, v in h.items() if k in ("action", "at", "before")} if isinstance(h, dict) else h for h in entries or ()]
    if entries is None or portability.problem(dict(history=plainly), dict(history=portability.is_history)):
        return True
    for part in (row, *(h["before"] for h in entries)):
        part = {k: v for k, v in part.items() if k in portability.REQUIRED or k in portability.OPTIONAL}
        # A value that only a later version knows is no damage.
        for name, usual in (("status", "active"), ("task", "todo")):
            if isinstance(part.get(name), str) and f"{name}={part[name]}" not in known:
                part[name] = usual
        if needs(dict(repeat=part.get("repeat"))) - known:
            del part["repeat"]
        if isinstance(part.get("links"), list):
            part["links"] = [dict(e, type="relates_to") if isinstance(e, dict) and isinstance(e.get("type"), str) else e for e in part["links"]]
        if portability.problem(part, portability.REQUIRED):
            return True
    return False


ASIDE = dict(approved="instructions_to_confirm_again", shared="marks_of_sharing_left_out")


def set_aside(row, found):
    """Count what an import leaves out on purpose, so that nobody finds it missing later."""
    for name, why in ASIDE.items():
        if isinstance(row, dict) and name in row:
            found[why] = found.get(why, 0) + 1
