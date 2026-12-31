"""Tasks that repeat, tasks that wait for others, and a calendar file of due tasks."""
import calendar
import contextlib
import os
import re
import tempfile
from datetime import date, datetime, timedelta, timezone as utc
from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, available_timezones

import brain
import guard
import organize
import store


@lru_cache(maxsize=1_000)
def known_zone(name):
    """Return the zone or None. Kept, because an unknown name is searched for on the disk, and a list asks for every note.

    Another error, such as too many open files, says nothing about the name and is not kept.
    """
    try:
        return ZoneInfo(name)
    # America is a folder of the database.
    except (KeyError, ValueError, IsADirectoryError):
        return None


def zone(name):
    with contextlib.suppress(OSError):
        if found := known_zone(name):
            return found
    raise ValueError("Unknown time zone. Use a name such as Asia/Seoul. Windows may need its time zone data "
                     "installed for Python.")


# ---- the time of a due date ----

# due stays a day, so all that compares days goes on working. The optional due_time holds the time on that day and its
# zone, such as "14:00 Asia/Seoul". Versions that do not know it keep it, also when they move or remove the day.
def is_clock(value):
    """Say whether a stored time can be used. Another version may have written something else."""
    try:
        clock, name = value.split(" ")
        return bool(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", clock, re.ASCII) and zone(name))
    except (AttributeError, ValueError):
        return False


WHEN = re.compile(r"(\d{4}-\d\d-\d\d)[Tt ]+(\d\d:\d\d)(?::\d\d(?:\.\d+)?)?\s*([Zz]|[+-]\d\d:?\d\d)?\s*\[?([A-Za-z][\w/+-]*)?\]?",
                  re.ASCII)


def due_of(when, row=None, name="when", any_year=False):
    """Return the fields that a due date sets: due, and due_time if it names a time.

    A day alone does not say due_time, so a note keeps the time that it has. "none" after the day removes it.
    Without a zone the time is in that of the note, or else of this computer. A time with an offset is a moment, which is
    put into that zone. any_year: for a caller that does not know the note yet, which can hold such a time already.
    """
    if when and (alone := re.fullmatch(r"(\S+) +none", when.strip(), re.IGNORECASE)):
        return dict(due=brain.day(alone[1], name), due_time=None)
    given = WHEN.fullmatch(when.strip()) if when else None
    if not given:
        if when and re.match(r"\d{4}-\d\d-\d\d[Tt ]+\d", when.strip()):
            raise ValueError(f"{name} must be a date such as 2026-06-15, with a time such as 2026-06-15T14:00, or with a "
                             "time and its zone such as 2026-06-15T14:00 Asia/Seoul.")
        return dict(due=brain.day(when, name))
    day, clock, offset, place = given.groups()
    stored = row["due_time"] if row and row.get("due") and is_clock(row.get("due_time")) else ""
    # On some systems a name in other letter case also opens the file, but no other computer could read it. A page sends
    # back the one that a note has.
    if place and zone(place) and place != stored[6:] and place not in available_timezones():
        raise ValueError("Unknown time zone. Use a name such as Asia/Seoul.")
    place = place or place_of(row or {})
    zone(place)
    try:
        at = datetime.fromisoformat(f"{day}T{clock}{(offset or '').upper()}")
        at = at.astimezone(zone(place)) if offset else at
    except (ValueError, OverflowError):
        raise ValueError(f"{name} must be a real date and time such as 2026-06-15T14:00.") from None
    if at.fold:
        raise ValueError("Clocks go back then, so this time comes twice, and a note can hold only the first one. Give this one in UTC, "
                         f"such as {at.astimezone(utc.utc):%Y-%m-%dT%H:%M} UTC.")
    found = dict(due=at.date().isoformat(), due_time=f"{at:%H:%M} {place}")
    if found == dict(due=(row or {}).get("due"), due_time=stored):
        return found
    # Another zone, or the next date of a repeating task, can lie outside the calendar.
    if at.year in (date.min.year, date.max.year) and not any_year:
        raise ValueError(f"{name} can have a time only from the year 2 to 9998.")
    return found


def place_of(row):
    """Return the zone for a time that names none."""
    import jobs

    if row.get("due") and is_clock(row.get("due_time")):
        return row["due_time"].split(" ")[1]
    if rule := repeats(row):
        return rule["timezone"]
    if (name := jobs.zone_name())[0] in "+-":
        raise ValueError("This computer does not tell the name of its time zone. Write it after the time, such as "
                         "2026-06-15T14:00 Asia/Seoul.")
    return name


def due_at(row):
    """Return the moment at which a note is due, or None for one with a day alone."""
    if not row.get("due") or not is_clock(row.get("due_time")):
        return None
    clock, place = row["due_time"].split(" ")
    try:
        at = datetime.fromisoformat(f"{row['due']}T{clock}").replace(tzinfo=zone(place))
        # A day at the end of the calendar has no moment in UTC, and one such note must not stop a list.
        at.astimezone(utc.utc)
    except (ValueError, OverflowError):
        return None
    return at


def here(row):
    """Return the due date on this computer, with the time if there is one. Every list that asks for the day starts here.

    Near midnight it can be another day than in the zone of the note.
    """
    at = due_at(row)
    try:
        return at.astimezone().strftime("%Y-%m-%dT%H:%M") if at else row["due"]
    except (ValueError, OverflowError, OSError):
        return row["due"]


def day_here(row):
    return here(row)[:10] if due_at(row) else row["due"]


def late(row, on):
    """Tell whether a note with a due date is overdue. For an event: whether its day here has passed."""
    at = None if brain.is_event(row) else due_at(row)
    return at < now() if at else day_here(row) < on


def said(row):
    """Return the due date of a note in words, with its time if it has one."""
    return f"{row['due']} {row['due_time']}" if due_at(row) else row["due"]


def due_fields(row):
    """Return the due date of a note for a list that names only some fields."""
    return {k: v for k, v in brain.view(row).items() if k in ("due", "due_time", "due_at")}


# ---- repeating tasks ----

# One optional field holds the rule: every, timezone, occurrence, day for monthly, done, and note for one occurrence.
# Versions that do not know it keep it. done lists the days of each month, so years of a daily task stay small.
EVERY = ("daily", "weekly", "monthly")


def is_repeat(value):
    """Say whether a stored rule can be used. Another version may have written something else."""
    def is_day(text):
        return isinstance(text, str) and date.fromisoformat(text).isoformat() == text

    try:
        return (set(value) <= {"every", "timezone", "occurrence", "day", "done", "note"}
                and value["every"] in (*EVERY, "never") and isinstance(value["timezone"], str)
                and is_day(value["occurrence"]) and isinstance(value.get("note", ""), str)
                and (value["every"] != "monthly" or type(value["day"]) is int and 1 <= value["day"] <= 31)
                and all(type(d) is int and is_day(f"{month}-{d:02}") for month, days in value["done"].items() for d in days))
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


def repeats(row):
    """Return the rule of an open repeating task."""
    rule = row.get("repeat")
    return rule if row.get("task") and is_repeat(rule) and rule["every"] != "never" else None


def now():
    return datetime.now(utc.utc)


def following(rule, on=""):
    """Return the first occurrence after this one that is not before the day on, by default today where the task lives."""
    last = date.fromisoformat(rule["occurrence"])
    today = date.fromisoformat(on) if on else now().astimezone(zone(rule["timezone"])).date()
    try:
        return after_day(rule, last, today).isoformat()
    # A date near the year 9999 has no later one. It can come from a file that was written by hand or imported.
    except (OverflowError, ValueError):
        raise ValueError("There is no later date. Stop the task with set_repeat never.") from None


def after_day(rule, last, today):
    after = max(last, today - timedelta(days=1))
    if rule["every"] == "daily":
        return after + timedelta(days=1)
    if rule["every"] == "weekly":
        return last + timedelta(days=7 * ((after - last).days // 7 + 1))
    year, month, found = after.year, after.month, last
    while found <= after:
        # The chosen day stays in the rule, so a short month does not move the ones after it.
        found = date(year, month, min(rule["day"], calendar.monthrange(year, month)[1]))
        year, month = year + month // 12, month % 12 + 1
    return found


def living(row, rule):
    """Return the rule with the zone that counts. The one of a time wins, so that a rule never moves the moment."""
    return {**rule, "timezone": due_at(row).tzinfo.key} if due_at(row) else rule


def next_day(row, rule, on):
    """Return the next date of an event that has not passed on the day on here."""
    # In another zone it can be up to two days earlier.
    start = (date.fromisoformat(on) - timedelta(days=2)).isoformat() if due_at(row) else on
    while True:
        day = following(rule, start)
        if not due_at(row) or not late({**row, "due": day}, on):
            return day
        rule = {**rule, "occurrence": day}


def upcoming(row, on):
    """Return a repeating event whose day has passed as it is on its next date. Reading it writes nothing."""
    rule = repeats(row)
    if not rule or not brain.is_event(row) or not late(row, on):
        return row
    try:
        day = next_day(row, rule, on)
    except ValueError:
        # One such note must not stop every read, so it keeps its stored date.
        return row
    return {**row, "due": day, "repeat": {k: v for k, v in {**rule, "occurrence": day}.items() if k != "note"}}


def current(row):
    """Return a note as a person or a client reads it today. The trash keeps the stored date."""
    return row if row.get("deleted_at") else upcoming(row, brain.today())


def unmoved(row, due, changes):
    """Return the date to store. A shown date that a caller sends back does not move the occurrence.

    A note that stops being a repeating event with this change keeps the date that was sent, as the older one would
    make it late at once.
    """
    after = {**row, **changes, "due": due}
    stays = after.get("task") != "done" and repeats(after) and brain.is_event(after)
    shown = current(row).get("due")
    # Read on an earlier day, it was an occurrence that has passed since then.
    stays = stays and due and (due == shown or shown and row["due"] < due < shown and following(repeats(row), due) == due)
    return row.get("due") if stays else due


@brain.server.tool()
def set_repeat(id: str, every: Literal["daily", "weekly", "monthly", "never"], timezone: str = "") -> dict:
    """Make a task with a due date repeat from that date, or stop it with never. Completed dates are kept.
    The same call again changes only the timezone. To start from a new date, stop the task and set it again.

    timezone: where the task lives, such as Asia/Seoul. It decides when a day of a task ends. If the due date has a time,
    the zone of that time decides instead. An event passes by the clock of this computer. A monthly task on day 31 falls on
    the last day of shorter months. Use finish_occurrence instead of resolve to complete one occurrence.
    """
    if every != "never":
        zone(timezone)

    def change(snapshot):
        if snapshot.format == 1:
            raise ValueError(f"The original format has no tasks. {store.MIGRATE_HINT}")
        row = brain.pick(snapshot, id)
        old = row.get("repeat") if is_repeat(row.get("repeat")) else None
        if every == "never":
            if not old:
                raise ValueError("This memory does not repeat.")
            rule = {**old, "every": "never"}
        elif not row.get("task") or row["task"] == "done" or not row.get("due") or "decision" in row["tags"]:
            raise ValueError("Only an open task with a due date can repeat.")
        elif old and old["every"] == every:
            # The due date can be a short month or a moved occurrence, so it must not become the new start.
            rule = {**old, "timezone": timezone}
        else:
            rule = dict(every=every, timezone=timezone, occurrence=row["due"], done=(old or {}).get("done", {}))
            if every == "monthly":
                # A damaged date is refused below.
                rule["day"] = int(row["due"][8:]) if row["due"][8:].isdigit() else 0
        if every != "never":
            try:
                following(rule)
            except (TypeError, ValueError):
                raise ValueError("No next date can be worked out from this due date, so the task cannot repeat.") from None
        if rule == old:
            return brain.shown(snapshot, row), {}
        new = store.revise(row, "repeat", repeat=rule)
        return brain.shown(snapshot, new), {id: new}
    return store.mutate(change, "Set repeating task")


@brain.server.tool()
def finish_occurrence(id: str, occurrence: str, action: Literal["done", "skip", "edit"], when: str = "",
                      note: str = "") -> dict:
    """Complete, skip or edit one occurrence of a repeating task. occurrence is repeat.occurrence as last read.

    done and skip move the task to its next date that is not in the past. Repeating the same call changes nothing, so
    it never completes the next occurrence. edit moves only this occurrence to when, or adds a note to it.
    """
    wanted, due = brain.day(occurrence, "occurrence"), brain.day(when, "when")
    if (action == "edit") != bool(due or note.strip()):
        raise ValueError("edit needs when or note, and the other actions take neither.")

    def change(snapshot):
        row = brain.pick(snapshot, id)
        rule = repeats(row)
        if not rule:
            raise ValueError("This is not a repeating task.")
        # An event whose day passed is shown on its next date. That date and every one before it can be finished.
        next_one = upcoming(row, brain.today())["repeat"]["occurrence"]
        day = wanted
        shown = row
        # No loop: a rule that started long ago has very many dates between.
        if wanted and rule["occurrence"] < wanted <= next_one and following(rule, wanted) == wanted:
            shown = {**row, "due": day, "repeat": {k: v for k, v in {**rule, "occurrence": day}.items() if k != "note"}}
        rule = shown["repeat"]
        done = wanted and int(wanted[8:]) in rule["done"].get(wanted[:7], [])
        if wanted != rule["occurrence"]:
            if wanted and wanted < rule["occurrence"] and action != "edit":
                return dict(brain.shown(snapshot, row), changed=False, completed=done), {}
            raise ValueError(f"The current occurrence is {next_one if shown is row else wanted}.")
        if action == "edit":
            new = store.revise(row, "edit_occurrence", due=due or shown.get("due"),
                               repeat={**rule, **(dict(note=note.strip()) if note.strip() else {})})
        else:
            # brief moves an event on by the clock of this computer, so finishing one does too.
            after = next_day(row, rule, brain.today()) if brain.is_event(row) else following(living(row, rule))
            rule = {k: v for k, v in {**rule, "occurrence": after}.items() if k != "note"}
            if action == "done":
                month = wanted[:7]
                rule["done"] = {**rule["done"], month: sorted({*rule["done"].get(month, []), int(wanted[8:])})}
            new = store.revise(row, f"{action}_occurrence", repeat=rule, due=rule["occurrence"], task="todo",
                               snoozed_until=None)
        return dict(brain.shown(snapshot, new), changed=True, completed=action == "done"), {id: new}
    return store.mutate(change, "Change one occurrence of a task")


# ---- tasks that wait for others ----

def prerequisites(row):
    return [e["target"] for e in row["links"] if e["type"] == "depends_on"]


def refuse_cycle(entries, key):
    """Refuse a state in which a task would wait for itself. The path is not named, as part of it may be private."""
    if in_cycle(entries, key):
        raise ValueError("This task would wait for itself, directly or through other tasks.")


def in_cycle(entries, key):
    seen, edge = set(), prerequisites(entries[key])
    while edge:
        if key in edge:
            return True
        seen.update(edge)
        edge = [t for k in edge if k in entries for t in prerequisites(entries[k]) if t not in seen]
    return False


def is_open(row):
    """Say whether a task holds up those that depend on it. A repeating one does so until its due occurrence is done."""
    if not row.get("task") or row["task"] == "done" or row["status"] == "deprecated":
        return False
    return not repeats(row) or not row.get("due") or day_here(upcoming(row, brain.today())) <= brain.today()


@brain.server.tool()
def blocked_tasks(project: str = "") -> list[dict]:
    """List open tasks that wait for others, with the open tasks each one waits for. Read-only.

    Connect them with link type depends_on. A task is free again when what it waits for is done, and waits again when
    that is reopened. some_unavailable: a prerequisite was deleted or may not be shown, so its state is unknown.
    """
    snapshot = store.load()
    notes, found = organize.permitted(snapshot), []
    project = brain.known_project(snapshot, project)

    def about(row):
        return dict(id=row["id"], title=organize.title(row), project=row["project"], state=row["task"], **brain.store.mark(row),
                    **due_fields(current(row)))

    for row in notes.values():
        needs = prerequisites(row)
        if not needs or not row.get("task") or row["task"] == "done" or row["status"] == "deprecated" \
                or not brain.in_project(row, project):
            continue
        waiting = [about(notes[k]) for k in needs if k in notes and is_open(notes[k])]
        unknown = any(k not in notes for k in needs)
        if waiting or unknown:
            found.append(dict(about(row), blocked=bool(waiting), waiting_for=waiting, some_unavailable=unknown))
    return found


# ---- calendar file ----

PRODUCT = "PRODID:-//second-brain-github//due tasks//EN"


def content_line(name, value):
    """Return one line of the file, folded at 75 bytes without splitting a letter."""
    value = "".join(c for c in value.replace("\r\n", "\n") if c == "\n" or c.isprintable())
    line, out = f"{name}:{value}".replace("\n", "\\n"), [b""]
    for letter in line:
        if len(out[-1]) + len(letter.encode()) > 75:
            out.append(b" ")
        out[-1] += letter.encode()
    return b"\r\n".join(out) + b"\r\n"


def escaped(text):
    return re.sub(r"([\\;,])", r"\\\1", text)


def recurrence(rule):
    if rule["every"] != "monthly":
        return f"FREQ={rule['every'].upper()}"
    # A calendar skips months without day 31, so the rule names the last one that exists.
    days = ",".join(map(str, range(28, rule["day"] + 1)))
    return f"FREQ=MONTHLY;BYMONTHDAY={days};BYSETPOS=-1" if rule["day"] > 28 else f"FREQ=MONTHLY;BYMONTHDAY={rule['day']}"


def events(row, redact):
    """Return a task as events. A finished or deleted one is cancelled, so a calendar that has it removes it."""
    def compact(day):
        return day.replace("-", "")

    deleted, rule = bool(row.get("deleted_at")), None if row.get("deleted_at") else repeats(row)
    # A calendar needs this time in every event, also when the one in the note cannot be read.
    stamp = (brain.read_time(row.get("updated_at") or row["created_at"]) or datetime.now()).astimezone(utc.utc)
    summary = "Task" if redact or deleted else organize.title(row).lstrip("# ") or "Task"

    def on(name, day):
        at = due_at({**row, "due": day})
        if not at:
            return f"{name};VALUE=DATE", compact(day)
        if rule:
            # In UTC a repeating event would move by an hour when clocks change.
            # shortcut: the zone has only its name, which calendars know; add a VTIMEZONE when one refuses the file.
            return f"{name};TZID={at.tzinfo.key}", f"{at:%Y%m%dT%H%M%S}"
        return name, f"{at.astimezone(utc.utc):%Y%m%dT%H%M%SZ}"

    def event(start, *more):
        return b"".join(content_line(k, v) for k, v in (
            ("BEGIN", "VEVENT"), ("UID", f"{row['id']}@second-brain-github"), ("DTSTAMP", f"{stamp:%Y%m%dT%H%M%SZ}"),
            ("SEQUENCE", str(row["revision"])), on("DTSTART", start), *more,
            ("SUMMARY", escaped(summary)), ("TRANSP", "TRANSPARENT"),
            ("STATUS", "CANCELLED" if deleted or row["task"] == "done" else "CONFIRMED"), ("END", "VEVENT")))

    if not rule:
        return event(row["due"])
    out = event(rule["occurrence"], ("RRULE", recurrence(rule)), ("X-SECOND-BRAIN-TIMEZONE", living(row, rule)["timezone"]))
    if row["due"] != rule["occurrence"] or rule.get("note"):
        note = [("DESCRIPTION", escaped(guard.redact(rule["note"])))] if rule.get("note") and not redact else []
        out += event(row["due"], on("RECURRENCE-ID", rule["occurrence"]), *note)
    return out


def export_calendar(path, redact=False):
    """Write the tasks with a due date to an iCalendar file. Only a file that this export made is replaced."""
    path, snapshot = Path(path), store.load()
    store.require_complete(snapshot)
    hidden = organize.left_out(snapshot)
    rows = [r for r in [*organize.permitted(snapshot).values(), *(
        r for r in snapshot.entries.values() if r.get("deleted_at") and not hidden & set(brain.projects_of(r)))]
        if r.get("task") and r.get("due") and r["status"] != "deprecated"]
    head = b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\n" + PRODUCT.encode() + b"\r\n"

    def ours():
        if path.is_symlink() or not path.is_file():
            return False
        with path.open("rb") as file:
            return file.read(len(head)) == head

    if not path.parent.is_dir():
        raise ValueError(f"The folder {path.parent} does not exist.")
    handle, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(head + b"CALSCALE:GREGORIAN\r\n")
            file.writelines(events(r, redact) for r in sorted(rows, key=lambda r: (r["due"], r["id"])))
            file.write(b"END:VCALENDAR\r\n")
        if not ours():
            # Claiming the name first also protects a file that appears while the notes are loading.
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        os.replace(temporary, path)
    except FileExistsError:
        raise ValueError("This file exists and is not a calendar of this command. Choose another name.") from None
    finally:
        Path(temporary).unlink(missing_ok=True)
    return dict(file=str(path), count=len(rows))
