"""Save selected events of a calendar file (.ics) that the user exported as notes. No account, no network.

One event is one note; a repeating event is one note on its next date in the window, never a repeat rule,
because a note cannot express intervals, an end or exceptions.
"""
import calendar
import html
import os
import re
import unicodedata
from collections import Counter
from datetime import date, datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo

import brain
import digest
import guard
import privacy
import sources
import store
import sync
import tasks

SOURCE = "ics"
SCOPE = "events"
EVENT_LIMIT = 200
FILE_LIMIT = 50_000_000
VEVENT_LIMIT = 50_000
DAYS_LIMIT = 366
# Days that all repeats of one file may be followed together, so that a hostile file still ends.
STEPS = 5_000_000
DESCRIPTION_LIMIT = 4_000
# Raw text is cut before any pattern runs over it.
RAW_LIMIT = 20_000
LINE_LIMIT = 1_000
RULE_LIMIT = 500
PASSES = 5
WEEKDAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
FIELDS = dict(SUMMARY="first line of the note", DTSTART="due date, and the Date and Time lines", DTEND="Until or Time line",
              LOCATION="Location line", RRULE="Repeats line", DESCRIPTION="text after the other lines",
              tags=f"{digest.EVENT}, {sync.tag(SOURCE, SCOPE)}")
LINE = re.compile(r'([A-Za-z0-9-]+)((?:;[A-Za-z0-9-]+=(?:"[^"]*"|[^";:,]*)(?:,(?:"[^"]*"|[^";:,]*))*)*):(.*)', re.DOTALL)
PARAM = re.compile(r';([A-Za-z0-9-]+)=("[^"]*"|[^";:,]*)')
# The look-behinds let a match begin only at the start of a run, so that hostile text takes linear time.
LINK = re.compile(r"(?i)\b(?:(?:https?|ftp|zoommtg|msteams|webex|facetime|skype):[^\s<>\"']+|(?:mailto|tel|sip):[^\s<>\"']+"
                  r"|www\.[^\s<>\"']+)"
                  r"|(?<![\w-])(?<![\w-]\.)[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}/[^\s<>\"']*")
# A number to call, or the meeting ID and passcode that follow it in one-tap links.
DIAL = re.compile(r"\+\d[\d ().-]{6,}\d|\(\+?\d{1,4}\)[ .-]?\d{3,4}[ .-]?\d{4}"
                  r"|(?<![\d-])\d{2,4}[ .-]\d{3,4}[ .-]\d{4}(?![\d-])|(?<![\d-])(?:15|16|18)\d\d-\d{4}(?![\d-])"
                  r"|(?<!\d)01[016789]\d{7,8}(?!\d)|,,+\s*[*#]?\d|(?<!\d)\d{3,}#|\*\d{3,}")
CODE_LINE = re.compile(r"(?i)(?:passcode|password|passwort|meeting id|conference id|access code|dial[- ]?in|\bpin\b|회의 ?id|암호|비밀번호)")
# Letters that show nothing and can split a link or a code, besides those that are not printable.
IGNORABLE = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u3164\ufe00-\ufe0f\uffa0\U000e0100-\U000e01ef]")


class Unsupported(ValueError):
    pass


# ---- reading the file ----

def parse(data):
    """Return the VCALENDAR components as (name, properties, children). Raise ValueError for a broken file."""
    # Unfolded as bytes, because a fold may fall inside one letter.
    data = re.sub(rb"(?:\r\n|\n|\r)[ \t]", b"", data.removeprefix(b"\xef\xbb\xbf"))
    try:
        lines = data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    except UnicodeError:
        raise ValueError("The file is not UTF-8 text.") from None
    found, stack, count = [], [], 0
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        match = LINE.fullmatch(line)
        if not match:
            raise ValueError(f"The calendar file is broken at line {number}.")
        name, value = match[1].upper(), match[3]
        if name == "BEGIN":
            node = (value.strip().upper(), [], [])
            if not stack and node[0] != "VCALENDAR" or len(stack) > 8:
                raise ValueError("This is not a calendar file.")
            count += node[0] == "VEVENT"
            if count > VEVENT_LIMIT:
                raise ValueError(f"The file has more than {VEVENT_LIMIT} events. Export one calendar at a time.")
            (stack[-1][2] if stack else found).append(node)
            stack.append(node)
        elif name == "END":
            if not stack or stack.pop()[0] != value.strip().upper():
                raise ValueError(f"The calendar file is broken at line {number}.")
        elif not stack:
            raise ValueError("This is not a calendar file.")
        else:
            params = {k.upper(): v.strip('"') for k, v in PARAM.findall(match[2])}
            stack[-1][1].append((name, params, value))
    if stack or not found:
        raise ValueError("The calendar file is cut off or empty.")
    return found


def first(node, name):
    return next(((params, value) for key, params, value in node[1] if key == name), ({}, ""))


def unescaped(value):
    return re.sub(r"\\([\\;,nN])", lambda m: "\n" if m[1] in "nN" else m[1], value)


# ---- time ----

def month_day(day, ordinal):
    """Tell whether day is the ordinal-th day of its weekday in its month, counted from the end if negative."""
    if ordinal > 0:
        return (day.day - 1) // 7 + 1 == ordinal
    return (calendar.monthrange(day.year, day.month)[1] - day.day) // 7 + 1 == -ordinal


class FileZone(tzinfo):
    """A VTIMEZONE of the file, for names that this computer does not know, such as those of Outlook."""

    def __init__(self, node):
        self.parts = []
        for kind, props, _ in node[2]:
            part = (kind, props, [])
            start = stamp(first(part, "DTSTART")[1])[0]
            found = re.fullmatch(r"([+-])(\d\d)(\d\d)(\d\d)?", first(part, "TZOFFSETTO")[1])
            if not found or not isinstance(start, datetime) or first(part, "RDATE")[1]:
                raise Unsupported("unknown time zone")
            offset = timedelta(hours=int(found[2]), minutes=int(found[3])) * (-1 if found[1] == "-" else 1)
            rule, until = None, None
            if text := first(part, "RRULE")[1]:
                rule = dict(p.split("=", 1) for p in text.upper().split(";") if "=" in p)
                by = re.fullmatch(r"(-?\d)(MO|TU|WE|TH|FR|SA|SU)", rule.get("BYDAY", ""))
                if rule.get("FREQ") != "YEARLY" or not by or not set(rule) <= {"FREQ", "BYMONTH", "BYDAY", "UNTIL", "INTERVAL"} \
                        or rule.get("INTERVAL", "1") != "1":
                    raise Unsupported("unknown time zone")
                until = stamp(rule["UNTIL"])[0].year if "UNTIL" in rule else None
                rule = (int(rule.get("BYMONTH", start.month)), int(by[1]), WEEKDAYS.index(by[2]))
            self.parts.append((start, offset, rule, until))
        if not self.parts:
            raise Unsupported("unknown time zone")

    def onsets(self, start, rule, until, year):
        if not rule:
            yield start
            return
        month, ordinal, weekday = rule
        for y in (year - 1, year):
            if y < start.year or until and y > until:
                continue
            for number in range(1, calendar.monthrange(y, month)[1] + 1):
                day = date(y, month, number)
                if day.weekday() == weekday and month_day(day, ordinal):
                    yield datetime.combine(day, start.time())
        if until and year > until:
            yield start.replace(year=until)

    def utcoffset(self, when):
        naive = when.replace(tzinfo=None)
        past = [(onset, offset) for start, offset, rule, until in self.parts
                for onset in self.onsets(start, rule, until, naive.year) if onset <= naive]
        return max(past)[1] if past else self.parts[0][1]

    def dst(self, when):
        return None


def stamp(value):
    """Read a date or a date and time. The second value says whether it ends with Z."""
    found = re.fullmatch(r"(\d{4})(\d\d)(\d\d)(?:T(\d\d)(\d\d)(\d\d)(Z?))?", value.strip())
    if not found:
        raise Unsupported("unreadable date")
    try:
        day = date(*map(int, found.groups()[:3]))
        if found[4] is None:
            return day, False
        return datetime(day.year, day.month, day.day, int(found[4]), int(found[5]), min(int(found[6]), 59)), found[7] == "Z"
    except ValueError:
        raise Unsupported("unreadable date") from None


def moment(params, value, zones):
    """Return a date, an aware time, or a naive time that means the clock of whoever reads it."""
    when, utc = stamp(value)
    if not isinstance(when, datetime):
        return when
    if utc:
        return when.replace(tzinfo=timezone.utc)
    name = params.get("TZID")
    if not name:
        return when
    try:
        return when.replace(tzinfo=ZoneInfo(name.lstrip("/")))
    except (KeyError, ValueError, OSError):
        if name not in zones:
            raise Unsupported("unknown time zone") from None
        return when.replace(tzinfo=FileZone(zones[name]))


def instant(when):
    """Make values of different zones comparable."""
    return when.astimezone(timezone.utc) if isinstance(when, datetime) else when


def local_time(when, local):
    """Return the time on the clock of this computer. A date is never shifted."""
    if isinstance(when, datetime) and when.tzinfo:
        return when.astimezone(local)
    return when


def day_of(when):
    return when.date() if isinstance(when, datetime) else when


# ---- repeats ----

def read_rule(text, start):
    parts = [p for p in text.upper().split(";") if p]
    if len(text) > RULE_LIMIT or not all("=" in p for p in parts):
        raise Unsupported("repeat rule")
    rule = dict(p.split("=", 1) for p in parts)
    if len(rule) != len(parts):
        raise Unsupported("repeat rule")
    freq = rule.get("FREQ")
    allowed = dict(DAILY={"BYDAY"}, WEEKLY={"BYDAY"}, MONTHLY={"BYDAY", "BYMONTHDAY"},
                   YEARLY={"BYDAY", "BYMONTHDAY", "BYMONTH"})
    if freq not in allowed or not set(rule) <= {"FREQ", "INTERVAL", "COUNT", "UNTIL", "WKST", *allowed[freq]}:
        raise Unsupported("repeat rule")
    try:
        days = []
        for part in rule.get("BYDAY", "").split(",") if "BYDAY" in rule else []:
            found = re.fullmatch(r"([+-]?[1-5])?(MO|TU|WE|TH|FR|SA|SU)", part)
            if not found or found[1] and freq in ("DAILY", "WEEKLY"):
                raise Unsupported("repeat rule")
            days.append((int(found[1] or 0), WEEKDAYS.index(found[2])))
        month_days = [int(v) for v in rule["BYMONTHDAY"].split(",")] if "BYMONTHDAY" in rule else []
        months = [int(v) for v in rule["BYMONTH"].split(",")] if "BYMONTH" in rule else []
        interval, count = int(rule.get("INTERVAL", 1)), int(rule["COUNT"]) if "COUNT" in rule else None
        week_start = WEEKDAYS.index(rule.get("WKST", "MO"))
    except ValueError:
        raise Unsupported("repeat rule") from None
    # In a year without BYMONTH, BYDAY and BYMONTHDAY mean every month, which a note rarely needs.
    if interval < 1 or count is not None and count < 1 or not all(1 <= abs(n) <= 31 for n in month_days) \
            or not all(1 <= n <= 12 for n in months) or days and month_days or freq == "YEARLY" and (days or month_days) and not months:
        raise Unsupported("repeat rule")
    until = stamp(rule["UNTIL"]) if "UNTIL" in rule else None
    return freq, interval, count, until, days, month_days, months, week_start


def shown_rule(rule):
    """Write a rule again from what was read, so that no other text of the file gets into the note."""
    freq, interval, count, until, days, month_days, months, week_start = rule
    parts = [f"FREQ={freq}"]
    if interval > 1:
        parts.append(f"INTERVAL={interval}")
    if count is not None:
        parts.append(f"COUNT={count}")
    if until:
        parts.append(f"UNTIL={day_of(until[0]).isoformat()}")
    for name, values in (("BYMONTH", months), ("BYMONTHDAY", month_days),
                         ("BYDAY", [f"{n or ''}{WEEKDAYS[w]}" for n, w in days])):
        if values:
            parts.append(f"{name}={','.join(map(str, values))}")
    if week_start:
        parts.append(f"WKST={WEEKDAYS[week_start]}")
    return ";".join(parts)


def on_rule(day, start, rule):
    freq, interval, _, _, days, month_days, months, week_start = rule
    by_weekday = any(day.weekday() == w and (not n or month_day(day, n)) for n, w in days)
    if freq == "DAILY":
        return (day - start).days % interval == 0 and (not days or by_weekday)
    if freq == "WEEKLY":
        weeks = (day - start + timedelta(days=(start.weekday() - week_start) % 7)).days // 7
        return weeks % interval == 0 and (by_weekday if days else day.weekday() == start.weekday())
    if freq == "MONTHLY":
        apart = (day.year - start.year) * 12 + day.month - start.month
    else:
        apart = day.year - start.year
        if day.month not in (months or [start.month]):
            return False
    if apart % interval:
        return False
    if days:
        return by_weekday
    size = calendar.monthrange(day.year, day.month)[1]
    return any(day.day == (n if n > 0 else size + 1 + n) for n in month_days or [start.day])


def occurrences(start, text, low, high, steps):
    """Return the starts from low to high, in the zone of the event."""
    rule = read_rule(text, start)
    count, until, begin = rule[2], rule[3], day_of(start)
    day, found, number = begin if count is not None else max(begin, low), [], 0
    while day <= high and (count is None or number < count):
        steps[0] -= 1
        if steps[0] < 0:
            raise Unsupported("too much repeating in this file")
        # The start is the first occurrence, also when the rule would not name it.
        if day == begin or on_rule(day, begin, rule):
            when = datetime.combine(day, start.timetz()) if isinstance(start, datetime) else day
            if until:
                end, utc = until
                if isinstance(end, datetime) and isinstance(when, datetime):
                    end = end.replace(tzinfo=timezone.utc if utc else when.tzinfo)
                    late = when > end if (when.tzinfo is None) == (end.tzinfo is None) else when.replace(tzinfo=None) > end.replace(tzinfo=None)
                else:
                    late = day > day_of(end)
                if late:
                    break
            number += 1
            if day >= low:
                found.append(when)
        day += timedelta(days=1)
    return found


# ---- events ----

def cancelled(node):
    return first(node, "STATUS")[1].strip().upper() == "CANCELLED"


def private(node):
    return first(node, "CLASS")[1].strip().upper() in ("PRIVATE", "CONFIDENTIAL")


def pick(master, changes, zones, low, high, today, local, steps):
    """Return (the event to show, its start) for one series or single event, or None when no day is in the window."""
    found = {}
    if master:
        params, value = first(master, "DTSTART")
        start = moment(params, value, zones)
        text = first(master, "RRULE")[1]
        if first(master, "RDATE")[1] or len([p for p in master[1] if p[0] == "RRULE"]) > 1:
            raise Unsupported("repeat rule")
        # Two extra days, because the day on this clock can differ from the day where the event is.
        margin = timedelta(days=2)
        starts = occurrences(start, text, low - margin, high + margin, steps) if text else [start]
        found = {instant(w): (master, w) for w in starts}
        for name, params, value in master[1]:
            if name == "EXDATE":
                for part in value.split(","):
                    gone = instant(moment(params, part, zones))
                    for key in [k for k in found if k == gone or not isinstance(gone, datetime) and day_of(found[k][1]) == gone]:
                        del found[key]
    for node in changes:
        params, value = first(node, "RECURRENCE-ID")
        if params.get("RANGE"):
            raise Unsupported("repeat rule")
        key = instant(moment(params, value, zones))
        found.pop(key, None)
        if not cancelled(node):
            params, value = first(node, "DTSTART")
            found[key] = (node, moment(params, value, zones) if value else moment(*first(node, "RECURRENCE-ID"), zones))
    inside = sorted(((day_of(local_time(w, local)), str(w), node, w) for node, w in found.values()), key=lambda x: x[:2])
    inside = [x for x in inside if low <= x[0] <= high]
    if not inside:
        return None
    _, _, node, when = next((x for x in inside if x[0] >= today), inside[-1])
    return node, when


def visible(value):
    value = unicodedata.normalize("NFKC", value).replace("\r", "")
    return IGNORABLE.sub("", "".join(c for c in value if c.isprintable() or c in "\n\t"))


def filtered(value, dropped, title):
    # Google puts the meeting link and its codes in a block that begins like this.
    value, block, _ = value.partition("-::~:~")
    dropped["conference details"] += bool(block)
    dropped["links"] += len(LINK.findall(value))
    value = re.sub(r"(?i)<br\s*/?>|</(?:p|div|li|tr|h\d)>", "\n", value)
    value = visible(html.unescape(re.sub(r"<[^<>]*>", "", value)))
    kept = []
    for line in value.split("\n"):
        if DIAL.search(line) or CODE_LINE.search(line) or not title and LINK.search(line):
            dropped["lines with a link, a number to call or a code"] += 1
            continue
        line = LINK.sub("", line)
        for name, pattern in privacy.EXTRA.items():
            line, number = pattern.subn("", line)
            dropped[name] += number
        kept.append(line.rstrip())
    return "\n".join(kept)


def clean(value, dropped, limit=LINE_LIMIT, title=False):
    """Return text without links, addresses, numbers to call, access codes and markup.

    A line with a link, a number to call or a code goes as a whole, because codes stand next to them. A title
    keeps the rest of a line that only holds a link or an address.
    """
    cut = len(value) > limit
    value = visible(unescaped(value[:limit]))
    if cut:
        # The last line may hold half of an address or a number, which no pattern knows.
        value = value[:max(0, value.rfind("\n"))]
        dropped["long texts cut"] += 1
    # What one pass takes away can leave a new link or number behind.
    for _ in range(PASSES):
        before, value = value, filtered(value, dropped, title)
        if value == before:
            return re.sub(r"\n{3,}", "\n\n", value).strip()
    dropped["texts that could not be cleaned"] += 1
    return ""


def note_text(node, when, master, zones, local, dropped):
    title = " ".join(clean(first(node, "SUMMARY")[1], dropped, title=True).split()) or "Event"
    start = local_time(when, local)
    lines = [title, f"Date: {day_of(start).isoformat()}"]
    params, value = first(node, "DTEND")
    end = moment(params, value, zones) if value else None
    base_params, base_value = first(node, "DTSTART")
    if end is not None and base_value:
        base = moment(base_params, base_value, zones)
        if isinstance(end, datetime) == isinstance(base, datetime) == isinstance(when, datetime):
            # The length is that of the event, also for a later occurrence of a series.
            length = instant(end) - instant(base)
            end = local_time(instant(when) + length, local) if isinstance(when, datetime) and when.tzinfo else when + length
        else:
            end = None
    if not isinstance(start, datetime):
        lines.append("Time: all day")
        if end is not None and (end - start).days > 1:
            lines.append(f"Until: {(end - timedelta(days=1)).isoformat()}")
    else:
        until = ""
        if end is not None and end != start:
            until = f"-{end:%H:%M}" if end.date() == start.date() else f" to {end:%Y-%m-%d %H:%M}"
        lines.append(f"Time: {start:%H:%M}{until}")
    if place := " ".join(clean(first(node, "LOCATION")[1], dropped).split()):
        lines.append(f"Location: {place}")
    if master and (rule := first(master, "RRULE")[1]):
        lines.append(f"Repeats: {shown_rule(read_rule(rule, moment(*first(master, 'DTSTART'), zones)))}")
    if about := clean(first(node, "DESCRIPTION")[1], dropped, RAW_LIMIT)[:DESCRIPTION_LIMIT]:
        lines += ["", about]
    return "\n".join(lines)


def select(calendars, today, days, past, include_private, local):
    """Return the items for sync.plan, the events that were left out and what was dropped from the kept ones."""
    low, high = today - timedelta(days=past), today + timedelta(days=days)
    zones, series = {}, {}
    left, dropped, unsupported = Counter(), Counter(), []
    for _, props, children in calendars:
        cancel = first(("", props, []), "METHOD")[1].strip().upper() == "CANCEL"
        for child in children:
            if child[0] == "VTIMEZONE":
                zones[first(child, "TZID")[1]] = child
            elif child[0] == "VEVENT":
                uid = first(child, "UID")[1].strip()
                if not uid:
                    left["without an ID"] += 1
                elif uid.endswith("@second-brain-github"):
                    left["written by the calendar command of this program"] += 1
                else:
                    series.setdefault(uid, []).append((child, cancel))
    items, gone, steps = [], [], [STEPS]
    for uid, found in series.items():
        masters = [(n, c) for n, c in found if not first(n, "RECURRENCE-ID")[1]]
        changes = [n for n, _ in found if first(n, "RECURRENCE-ID")[1]]
        master, cancel = max(masters, key=lambda x: int(first(x[0], "SEQUENCE")[1] or 0) if first(x[0], "SEQUENCE")[1].isdigit() else 0,
                             default=(None, False))
        try:
            # A change without its series, such as one invitation to one date, is an event of its own.
            groups = [(uid, master, changes)] if master else [
                (f"{uid}\0{instant(moment(*first(n, 'RECURRENCE-ID'), zones))}", None, [n]) for n in changes]
            for identity, main, others in groups:
                # The ID of the provider is hashed: some look like card numbers or addresses to the secret check.
                key = sync.checksum(identity)[:32]
                if main and (cancelled(main) or cancel) or not main and cancelled(others[0]):
                    gone.append(dict(id=key, scope=SCOPE, deleted=True))
                    continue
                if not include_private and any(private(n) for n in ([main] if main else []) + others):
                    left["private or confidential"] += 1
                    continue
                chosen = pick(main, others, zones, low, high, today, local, steps)
                if not chosen:
                    left["not in the window"] += 1
                    continue
                node, when = chosen
                day = day_of(local_time(when, local))
                lost = Counter()
                text = note_text(node, when, main, zones, local, lost)
                for name, label in (("ATTENDEE", "attendees"), ("ORGANIZER", "organizers"), ("URL", "links"), ("ATTACH", "attachments"),
                                    ("CONFERENCE", "conference details"), ("X-GOOGLE-CONFERENCE", "conference details")):
                    lost[label] += sum(p[0] == name for p in node[1])
                lost["alarms"] += sum(c[0] == "VALARM" for c in node[2])
                dropped += lost
                items.append(dict(id=key, scope=SCOPE, text=text, day=day.isoformat()))
        except (Unsupported, OverflowError, ValueError) as error:
            reason = str(error) if isinstance(error, Unsupported) else "unreadable date"
            title = " ".join(clean(first(found[0][0], "SUMMARY")[1], Counter(), title=True).split())
            hidden = not include_private and any(private(n) for n, _ in found) or guard.find(title)
            unsupported.append(dict(title="[withheld]" if hidden else title[:100], reason=reason, from_others=True))
    # Coming events first, so that the limit drops the far and the past ones.
    items.sort(key=lambda i: (i["day"] < today.isoformat(), i["day"], i["id"]))
    if len(items) > EVENT_LIMIT:
        left[f"over the limit of {EVENT_LIMIT}"] = len(items) - EVENT_LIMIT
    return items[:EVENT_LIMIT], gone, items, left, dropped, unsupported


def moved_here(row):
    """Tell whether the user changed the date of the note, which its text cannot show."""
    lines = row["text"].split("\n")
    return len(lines) < 2 or lines[1] != f"Date: {row.get('due')}"


def import_calendar(path, project="default", days=60, past=7, include_private=False, apply=False, today="", local=None):
    """Preview the notes that a calendar file would add, change or move to the trash. Write only with apply.

    A note that was edited here is left alone. An event that is not in the file or in the window keeps its note.
    """
    if not (0 <= days <= DAYS_LIMIT and 0 <= past <= DAYS_LIMIT):
        raise ValueError(f"--days and --past go from 0 to {DAYS_LIMIT}.")
    project = store.composed(project.strip())
    if not project:
        raise ValueError("Enter a project.")
    if not os.path.isfile(path):
        raise ValueError("The calendar file was not found.")
    with open(path, "rb") as file:
        data = file.read(FILE_LIMIT + 1)
    if len(data) > FILE_LIMIT:
        raise ValueError("The file is too large. Export one calendar at a time.")
    today = date.fromisoformat(today or brain.today())
    items, gone, present, left, dropped, unsupported = select(parse(data), today, days, past, include_private, local)
    keys = {i["id"]: sync.digest(f"sync:{SOURCE}:{i['id']}")[:32] for i in [*present, *gone]}
    rules = sources.rules()

    def change(snapshot):
        if snapshot.format == 1:
            raise ValueError(f"The calendar import needs the current storage format. {store.MIGRATE_HINT}")
        report = dict(new=[], updated=[], trashed=[], unchanged=[], conflicts=[], held=[], refused=[])
        changed = {}
        for item in [*items, *gone]:
            key = keys[item["id"]]
            row = changed.get(key) or snapshot.entries.get(key)
            alive = row and not row.get("deleted_at")
            into = row["project"] if row else project
            if not item.get("deleted") and not sources.allowed("import", into, rules):
                counts, found = dict(refused=1), {}
            elif alive and row["text"] != item.get("text") and moved_here(row):
                counts, found = dict(conflicts=1), {}
            else:
                state = dict(scopes=[SCOPE], project=into)
                counts, found = sync.plan(snapshot, SOURCE, state, [item], changed)
            changed.update(found)
            held = not item.get("text") and row and digest.is_held(row)
            title = (item.get("text") or (row["text"] if row else "")).split("\n")[0][:100]
            shown = dict(date=item.get("day") or (row or {}).get("due"), from_others=True,
                         title="[withheld]" if held or guard.find(title) else title)
            for kind, name in (("added", "new"), ("updated", "updated"), ("trashed", "trashed"), ("unchanged", "unchanged"),
                               ("echoes", "unchanged"), ("conflicts", "conflicts"), ("held", "held"), ("refused", "refused")):
                if counts.get(kind):
                    # New and changed text is shown whole, so that names left in it are seen before --apply.
                    text = dict(text=item["text"]) if name in ("new", "updated") else {}
                    if name == "refused" and not sources.allowed("import", into, rules):
                        text = dict(reason=sources.NOT_ALLOWED)
                    report[name].append(dict(shown, **text))
        chosen = set(keys.values())
        report["not_in_selection"] = sorted(
            (dict(date=row.get("due"), from_others=True,
                  title="[withheld]" if digest.is_held(row) else row["text"].split("\n")[0][:100])
             for key, row in snapshot.entries.items()
             if key not in chosen and not row.get("deleted_at") and row.get("source", "").startswith(f"sync:{SOURCE}:")),
            key=lambda x: (x["date"] or "", x["title"]))
        return report, changed if apply else {}

    report = store.mutate(change, "Import calendar events", writer=store.OTHERS) if apply else change(store.load())[0]
    summary = ", ".join(f"{len(report[k])} {label}" for k, label in (
        ("new", "new"), ("updated", "updated"), ("trashed", "cancelled and moved to the trash"), ("unchanged", "unchanged"),
        ("conflicts", "edited here and left alone"), ("refused", "refused"), ("not_in_selection", "kept but not selected")))
    return dict(report, applied=apply, summary=summary, window=dict(
        first=(today - timedelta(days=past)).isoformat(), last=(today + timedelta(days=days)).isoformat()),
        fields=FIELDS, left_out=dict(left), unsupported=unsupported, dropped={k: v for k, v in dropped.items() if v})
