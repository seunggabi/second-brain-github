"""Save selected events of a calendar as notes: of a file (.ics) that the user exported, or from the private address of one calendar. No account.

One event is one note; a repeating event is one note on its next date in the window, never a repeat rule,
because a note cannot express intervals, an end or exceptions.
"""
import calendar
import getpass
import html
import http.client
import os
import re
import ssl
import sys
import time
import warnings
from collections import Counter
from datetime import date, datetime, timedelta, timezone, tzinfo
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

import brain
import digest
import guard
import limits
import outside
import privacy
import sources
import store
import sync
import tasks

SOURCE = "ics"
SCOPE = "events"
EVENT_LIMIT = 200
FILE_LIMIT = 50_000_000
# Seconds for a whole download with its redirects, and for one connection.
DOWNLOAD_LIMIT, CONNECT_LIMIT = 60, 10
REDIRECTS = 3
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
# No property of a file can have this name.
BROKEN = "broken line"
WITHHELD = digest.NOT_SHOWN
EXCEPTION_LIMIT = 5_000
ZONE_PARTS = 50
LOOKBACK = 366
SHOWN_LIMIT = 200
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
                  r"|(?<!\d)01[016789]\d{7,8}(?!\d)|(?<!,),{2,20}\s{0,5}[*#]?\d|(?<!\d)\d{3,30}#|\*\d{3}")
DURATION = re.compile(r"\+?P(?:(\d{1,4})W)?(?:(\d{1,5})D)?(?:T(?:(\d{1,6})H)?(?:(\d{1,7})M)?(?:(\d{1,8})S)?)?")
CODE_LINE = re.compile(r"(?i)(?:passcode|password|passwort|meeting id|conference id|access code|dial[- ]?in|\bpin\b|\bpw(?![a-z])(?=\s*(?:[:=]|$)|[^\n]{0,20}\d)"
                       r"|(?:회의|모임|미팅) ?(?:id|아이디|번호)|(?:액세스|접속|참가|참여|입장|인증) ?(?:코드|번호)|암호|비밀번호|비번(?!호))")



class Unsupported(ValueError):
    pass


# ---- the address of a calendar: who has it reads the calendar, so no error, note or file holds it ----

def ask_address():
    """Ask for the address without showing it. An argument would stay in the history of the shell and in the list of processes."""
    if not sys.stdin.isatty():
        raise ValueError("--address works only at a terminal, because the address is a secret that you type or paste yourself.")
    with warnings.catch_warnings():
        # Without control of the terminal getpass would show what is typed.
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass("Private address of the calendar (not shown): ").strip()
        except (getpass.GetPassWarning, EOFError):
            raise ValueError("No address was read, so nothing was changed.") from None


def request(address, end):
    """Ask once and return (status, next address, content). Raise one of few fixed errors, because those of the libraries can quote the address."""
    try:
        if not outside.ADDRESS.fullmatch(address):
            raise outside.NotPublic
        to, left = urlsplit(address), end - time.monotonic()
        # Three addresses and the handshake can take this long each.
        connection = outside.connect(to.hostname, min(CONNECT_LIMIT, max(left, 0.01) / 4))
        with outside.timed(connection, max(end - time.monotonic(), 0)):
            connection.request("GET", to.path + f"?{to.query}" * bool(to.query), headers={"User-Agent": "calendar-import", "Accept": "text/calendar"})
            answer = connection.getresponse()
            if answer.status in (301, 302, 303, 307, 308):
                return answer.status, urljoin(address, answer.headers.get("Location", "")).partition("#")[0], b""
            data = answer.read(FILE_LIMIT + 1) if answer.status == 200 else b""
        # A connection that was cut can look like the end of the answer.
        if time.monotonic() >= end or answer.status == 200 and answer.length and len(data) <= FILE_LIMIT:
            raise TimeoutError
        return answer.status, "", data
    except outside.NotPublic:
        raise ValueError("This address, or one that it leads to, is not a public https address, so nothing was read.") from None
    except ssl.SSLCertVerificationError:
        raise ValueError("The server has no valid certificate for this address, so nothing was read.") from None
    except (OSError, ValueError, http.client.HTTPException):
        raise ValueError("The calendar could not be read completely in time. Check the address and your connection, then try again.") from None


def download(address):
    """Return the calendar at a private address. Every redirect is checked like the address itself."""
    end, address = time.monotonic() + DOWNLOAD_LIMIT, re.sub(r"(?i)^webcal://", "https://", address).partition("#")[0]
    for _ in range(REDIRECTS + 1):
        status, address, data = request(address, end)
        if not address:
            break
    else:
        raise ValueError(f"The address leads on more than {REDIRECTS} times, so nothing was read.")
    if status != 200:
        raise ValueError(f"The server answered with the status {status} and no calendar. The address may be wrong, or it was reset.")
    if len(data) > FILE_LIMIT:
        raise ValueError("The calendar is too large, so nothing was read.")
    if not data.removeprefix(b"\xef\xbb\xbf").lstrip()[:15].upper() == b"BEGIN:VCALENDAR":
        raise ValueError("The server answered, but not with a calendar. Copy the private address in iCal format, not the address of a page.")
    return data


# ---- reading the file ----

def parse(data):
    """Return the VCALENDAR components as (name, properties, children). Raise ValueError for a broken file."""
    # Unfolded as bytes, because a fold may fall inside one letter.
    data = re.sub(rb"(?:\r\n|\n|\r)[ \t]", b"", data.removeprefix(b"\xef\xbb\xbf"))
    found, stack, count = [], [], 0
    for number, raw in enumerate(data.replace(b"\r\n", b"\n").replace(b"\r", b"\n").split(b"\n"), 1):
        try:
            line = raw.decode("utf-8")
        except UnicodeError:
            line, match = "?", None
        else:
            if not line.strip():
                continue
            match = LINE.fullmatch(line)
        if not match:
            if not stack:
                raise ValueError("This is not a calendar file, or it is not UTF-8 text.")
            # What an alarm or a time zone holds is read elsewhere or not at all.
            if stack[-1][0] == "VEVENT":
                stack[-1][1].append((BROKEN, {}, str(number)))
            continue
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
        self.known = {}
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
        if naive.year not in self.known:
            self.known[naive.year] = [(onset, offset) for start, offset, rule, until in self.parts
                                      for onset in self.onsets(start, rule, until, naive.year)]
        return max((x for x in self.known[naive.year] if x[0] <= naive), default=(None, self.parts[0][1]))[1]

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
        if isinstance(zones[name], tuple):
            # Read once, also when it cannot be used.
            node, zones[name] = zones[name], None
            if len(node[2]) <= ZONE_PARTS:
                zones[name] = FileZone(node)
        if zones[name] is None:
            raise Unsupported("unknown time zone") from None
        return when.replace(tzinfo=zones[name])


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
        days = list(dict.fromkeys(days))
        month_days = [int(v) for v in rule["BYMONTHDAY"].split(",")] if "BYMONTHDAY" in rule else []
        months = [int(v) for v in rule["BYMONTH"].split(",")] if "BYMONTH" in rule else []
        month_days, months = list(dict.fromkeys(month_days)), list(dict.fromkeys(months))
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


def length(node, zones):
    """Return how long an event lasts, from DTEND or DURATION."""
    params, value = first(node, "DTSTART")
    if not value:
        return timedelta()
    start = moment(params, value, zones)
    default = timedelta(days=0 if isinstance(start, datetime) else 1)
    params, value = first(node, "DTEND")
    if value:
        end = moment(params, value, zones)
        if isinstance(end, datetime) != isinstance(start, datetime):
            return default
        if isinstance(end, datetime) and not (end.tzinfo and start.tzinfo):
            end, start = end.replace(tzinfo=None), start.replace(tzinfo=None)
        found = instant(end) - instant(start)
    else:
        parts = DURATION.fullmatch(first(node, "DURATION")[1].strip().upper())
        if not parts:
            return default
        weeks, days, hours, minutes, seconds = (int(v or 0) for v in parts.groups())
        found = timedelta(weeks=weeks, days=days, hours=hours, minutes=minutes, seconds=seconds)
    return found if found > timedelta() else default


def ends(when, lasting, local):
    """Return the end on the clock of this computer. For a date it is the day after the last one."""
    if isinstance(when, datetime) and when.tzinfo:
        return (instant(when) + lasting).astimezone(local)
    return when + lasting


def last_day(when, lasting, local):
    start = day_of(local_time(when, local))
    if not lasting:
        return start
    step = timedelta(seconds=1) if isinstance(when, datetime) else timedelta(days=1)
    return max(start, day_of(ends(when, lasting, local) - step))


def sequence(node):
    found = first(node, "SEQUENCE")[1].strip()
    return int(found) if re.fullmatch(r"[0-9]{1,9}", found) else 0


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
        # One that began before the window may still run.
        back = timedelta(days=min(length(master, zones).days, LOOKBACK)) + margin
        starts = occurrences(start, text, low - back, high + margin, steps) if text else [start]
        found = {instant(w): (master, w) for w in starts}
        excluded = [(params, part) for name, params, value in master[1] if name == "EXDATE"
                    for part in value.split(",", EXCEPTION_LIMIT)]
        if len(excluded) > EXCEPTION_LIMIT:
            raise Unsupported("too many exceptions")
        gone = {instant(moment(params, part, zones)) for params, part in excluded}
        # An exception that is a date excludes what begins on that day.
        found = {k: v for k, v in found.items() if k not in gone and day_of(v[1]) not in gone}
    for node in changes:
        params, value = first(node, "RECURRENCE-ID")
        if params.get("RANGE"):
            raise Unsupported("repeat rule")
        key = instant(moment(params, value, zones))
        found.pop(key, None)
        if not cancelled(node):
            params, value = first(node, "DTSTART")
            found[key] = (node, moment(params, value, zones) if value else moment(*first(node, "RECURRENCE-ID"), zones))
    inside, lengths = [], {}
    for node, when in found.values():
        # Once for each event, because a series has many days and its event may have many lines.
        if id(node) not in lengths:
            lengths[id(node)] = length(node, zones)
        day, last = day_of(local_time(when, local)), last_day(when, lengths[id(node)], local)
        if day <= high and last >= low:
            inside.append((day, str(when), last, node, when))
    if not inside:
        return None
    inside.sort(key=lambda x: x[:2])
    day, _, last, node, when = next((x for x in inside if x[2] >= today), inside[-1])
    return node, when, day, last


def visible(value):
    return "".join(c for c in guard.seen(value) if c.isprintable() or c in "\n\t")


def filtered(value, dropped, title):
    # Google puts the meeting link and its codes in a block that begins like this.
    value, block, _ = value.partition("-::~:~")
    dropped["conference details"] += bool(block)
    dropped["links"] += len(LINK.findall(value))
    value = re.sub(r"(?i)<br\s*/?>|</(?:p|div|li|tr|h\d)>", "\n", value)
    value = visible(html.unescape(re.sub(r"<[^<>]*>", "", value)))
    kept, awaited = [], False
    for line in value.split("\n"):
        # A label alone on its line has its code on the next one.
        code = CODE_LINE.search(line) or awaited and re.search(r"\d", line) and len(line) <= 40
        awaited = bool(CODE_LINE.search(line) and re.search(r"(?:^\D*|[:=)]\s*)$", line) or awaited and not line.strip())
        if DIAL.search(line) or code or not title and LINK.search(line):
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
    lasting = length(node if first(node, "DTSTART")[1] or not master else master, zones)
    end = ends(when, lasting, local) if lasting else None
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
    if about := clean(first(node, "DESCRIPTION")[1], dropped, RAW_LIMIT):
        # A cut could leave a part of a secret that no pattern knows. Uncut, the whole event is refused.
        lines += ["", about if guard.find(about) else about[:DESCRIPTION_LIMIT]]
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

    def report_unsupported(node, reason, hidden=False):
        title = ""
        if len(unsupported) < SHOWN_LIMIT:
            title = " ".join(clean(first(node, "SUMMARY")[1], Counter(), title=True).split())
            hidden = hidden or not include_private and private(node)
        unsupported.append(dict(title=WITHHELD if hidden else shown_title(title), reason=reason, from_others=True))

    for uid, found in series.items():
        masters = [(n, c) for n, c in found if not first(n, "RECURRENCE-ID")[1]]
        changes = [n for n, _ in found if first(n, "RECURRENCE-ID")[1]]
        master, cancel = max(masters, key=lambda x: sequence(x[0]), default=(None, False))
        if broken := next((value for n, _ in found for name, _, value in n[1] if name == BROKEN), None):
            # The broken line may be the one that says the event is private.
            report_unsupported(found[0][0], f"broken line {broken}", not include_private)
            continue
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
                node, when, day, last = chosen
                items.append(dict(id=key, scope=SCOPE, day=day.isoformat(), past=last < today,
                                  event=(node, when, main)))
        except (Unsupported, OverflowError, ValueError) as error:
            reason = str(error) if isinstance(error, Unsupported) else "unreadable date"
            report_unsupported(found[0][0], reason, not include_private and any(private(n) for n, _ in found))
    # Running and coming events first, so that the limit drops the far and the past ones.
    items.sort(key=lambda i: (i["past"], i["day"], i["id"]))
    if len(items) > EVENT_LIMIT:
        left[f"over the limit of {EVENT_LIMIT}"] = len(items) - EVENT_LIMIT
    kept = []
    for item in items[:EVENT_LIMIT]:
        node, when, main = item["event"]
        lost = Counter()
        try:
            text = note_text(node, when, main, zones, local, lost)
        except (Unsupported, OverflowError, ValueError):
            report_unsupported(node, "unreadable date")
            continue
        for name, label in (("ATTENDEE", "attendees"), ("ORGANIZER", "organizers"), ("URL", "links"), ("ATTACH", "attachments"),
                            ("CONFERENCE", "conference details"), ("X-GOOGLE-CONFERENCE", "conference details")):
            lost[label] += sum(p[0] == name for p in node[1])
        lost["alarms"] += sum(c[0] == "VALARM" for c in node[2])
        dropped.update(lost)
        kept.append(dict(id=item["id"], scope=SCOPE, text=text, day=item["day"]))
    if len(unsupported) > SHOWN_LIMIT:
        left["more that are not supported"] = len(unsupported) - SHOWN_LIMIT
    return kept, gone, items, left, dropped, unsupported[:SHOWN_LIMIT]


def shown_title(text, row=None):
    """Return the first line, or a placeholder for a secret and for text that waits for review: an AI may read the report."""
    title = text.split("\n")[0]
    return WITHHELD if digest.waits(text, row) or guard.find(title) else title[:100]


def moved_here(row):
    """Tell whether the user changed the date of the note, which its text cannot show."""
    lines = row["text"].split("\n")
    return len(lines) < 2 or lines[1] != f"Date: {row.get('due')}"


@limits.bulk
def import_calendar(path, project="default", days=60, past=7, include_private=False, apply=False, today="", local=None, include_deleted=False, data=None):
    """Preview the notes that a calendar file would add, change or move to the trash. Write only with apply.

    A note that was edited here is left alone. An event that is not in the file or in the window keeps its note.
    An event whose note was deleted for good is only named, unless include_deleted is set.
    data: what download returned, in place of a file.
    """
    if not (0 <= days <= DAYS_LIMIT and 0 <= past <= DAYS_LIMIT):
        raise ValueError(f"--days and --past go from 0 to {DAYS_LIMIT}.")
    project = store.composed(project.strip())
    if not project:
        raise ValueError("Enter a project.")
    if data is None:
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
        lost = set() if include_deleted else store.gone(snapshot, [keys[i["id"]] for i in items])
        for item in [*items, *gone]:
            key = keys[item["id"]]
            row = changed.get(key) or snapshot.entries.get(key)
            alive = row and not row.get("deleted_at")
            into = row["project"] if row else project
            allowed = all(sources.allowed("import", p, rules) for p in (brain.projects_of(row) if row else [project]))
            if (row or not item.get("deleted")) and not allowed:
                counts, found = dict(refused=1), {}
            elif alive and row["text"] != item.get("text") and moved_here(row):
                counts, found = dict(conflicts=1), {}
            else:
                state = dict(scopes=[SCOPE], project=into)
                counts, found = sync.plan(snapshot, SOURCE, state, [item], changed, gone=lost)
            changed.update(found)
            after = found.get(key) or row
            title = shown_title(item.get("text") or (row["text"] if row else ""), after)
            shown = dict(date=item.get("day") or (row or {}).get("due"), from_others=True, title=title)
            for kind, name in (("added", "new"), ("updated", "updated"), ("trashed", "trashed"), ("unchanged", "unchanged"),
                               ("echoes", "unchanged"), ("conflicts", "conflicts"), ("held", "held"), ("refused", "refused")):
                if counts.get(kind):
                    # New and changed text is shown whole, so that names left in it are seen before --apply.
                    text = dict(text=item["text"]) if name in ("new", "updated") and title != WITHHELD else {}
                    if name == "refused" and not allowed:
                        text = dict(reason=sources.NOT_ALLOWED)
                    report[name].append(dict(shown, **text))
            if counts.get("deleted"):
                report.setdefault("deleted_before", []).append(shown)
        chosen = set(keys.values())
        report["not_in_selection"] = sorted(
            (dict(date=row.get("due"), from_others=True, title=shown_title(row["text"], row))
             for key, row in snapshot.entries.items()
             if key not in chosen and not row.get("deleted_at") and row.get("source", "").startswith(f"sync:{SOURCE}:")),
            key=lambda x: (x["date"] or "", x["title"]))
        return report, changed if apply else {}

    report = store.mutate(change, "Import calendar events", writer=store.OTHERS) if apply else change(store.load())[0]
    summary = ", ".join(f"{len(report[k])} {label}" for k, label in (
        ("new", "new"), ("updated", "updated"), ("trashed", "cancelled and moved to the trash"), ("unchanged", "unchanged"),
        ("conflicts", "edited here and left alone"), ("refused", "refused"), ("not_in_selection", "kept but not selected")))
    if "deleted_before" in report:
        summary += f", {len(report['deleted_before'])} deleted for good before and left out (--include-deleted saves them)"
    return dict(report, applied=apply, summary=summary, window=dict(
        first=(today - timedelta(days=past)).isoformat(), last=(today + timedelta(days=days)).isoformat()),
        fields=FIELDS, left_out=dict(left), unsupported=unsupported, dropped={k: v for k, v in dropped.items() if v})
