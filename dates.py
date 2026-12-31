"""Dates that a text names, as proposals for a due date. The user picks one, and nothing is set without a yes.

Also the past days that a question names, which limit a recall.
"""
import re
from datetime import date, timedelta

LIMIT = 5
TEXT_LIMIT = 20_000
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
KOREAN = "월화수목금토일"
NEAR = {"today": 0, "tomorrow": 1, "오늘": 0, "내일": 1, "모레": 2}
PATTERN = re.compile(rf"""
    (?<![\w./-])(?:
      (?P<year>\d{{4}})[-./](?P<month>\d{{1,2}})[-./](?P<day>\d{{1,2}})(?![\d/-])
    | (?P<name>{MONTH})\ (?P<nameday>\d{{1,2}})(?:st|nd|rd|th)?(?:,?\ (?P<nameyear>\d{{4}}))?\b
    | (?P<dayfirst>\d{{1,2}})(?:st|nd|rd|th)?\ (?:of\ )?(?P<nameafter>{MONTH})(?:,?\ (?P<yearafter>\d{{4}}))?\b
    | (?P<a>\d{{1,2}})/(?P<b>\d{{1,2}})(?:/(?P<slashyear>\d{{4}}))?(?![\d/])
    | in\ (?P<days>\d{{1,3}})\ days?\b
    | (?P<near>today|tomorrow)\b
    | (?:(?P<which>next|this)\ )?(?P<weekday>{'|'.join(WEEKDAYS)})\b
    )
    | (?<!\d)(?:(?P<koyear>\d{{4}})년\ ?)?(?P<komonth>\d{{1,2}})월\ ?(?P<koday>\d{{1,2}})일
    | (?<!\d)(?P<kodays>\d{{1,3}})일\ ?(?:뒤|후)
    | (?P<konear>오늘|내일|모레)
    | (?:(?P<kowhich>다음|이번)\ ?주\ ?)?(?P<koweekday>[{KOREAN}])요일
    """, re.VERBOSE | re.IGNORECASE)
WRITTEN = re.compile(r"\[(\d{4}-\d\d-\d\d)\] ")


def on_day(year, month, day, base):
    """Return the date, or the next one from the base when the text names no year."""
    # Eight years always hold a 29 February.
    for y in [int(year)] if year else range(base.year, base.year + 9):
        try:
            found = date(y, int(month), int(day))
        except ValueError:
            continue
        if year or found >= base:
            return [found]
    return []


def meant(m, base):
    """Return every day that the words can mean."""
    month = lambda name: MONTHS.index(name[:3].lower()) + 1
    if m["year"]:
        return on_day(m["year"], m["month"], m["day"], base)
    if m["name"]:
        return on_day(m["nameyear"], month(m["name"]), m["nameday"], base)
    if m["dayfirst"]:
        return on_day(m["yearafter"], month(m["nameafter"]), m["dayfirst"], base)
    if m["komonth"]:
        return on_day(m["koyear"], m["komonth"], m["koday"], base)
    if m["a"]:
        # 3/4 is a day in March or in April, depending on the country.
        return on_day(m["slashyear"], m["a"], m["b"], base) + on_day(m["slashyear"], m["b"], m["a"], base)
    if m["days"] or m["kodays"]:
        return [base + timedelta(days=int(m["days"] or m["kodays"]))]
    if m["near"] or m["konear"]:
        return [base + timedelta(days=NEAR[(m["near"] or m["konear"]).lower()])]
    wanted = WEEKDAYS.index(m["weekday"].lower()) if m["weekday"] else KOREAN.index(m["koweekday"])
    this_week = base + timedelta(days=wanted - base.weekday())
    if m["kowhich"]:
        return [this_week + timedelta(days=7 * (m["kowhich"] == "다음"))]
    coming = base + timedelta(days=(wanted - base.weekday()) % 7)
    if (m["which"] or "").lower() == "this":
        return [this_week]
    # "Next Friday" is the coming one for some people and the one after it for others. The same goes for today's name.
    return [coming, coming + timedelta(days=7)] if m["which"] or coming == base else [coming]


def proposed(text, written, on):
    """Return [{words, days}] for days from on. written: the day of the text, which "tomorrow" counts from."""
    out, seen, today = [], set(), date.fromisoformat(on)
    for part in text[:TEXT_LIMIT].split("\n"):
        if stamp := WRITTEN.match(part):
            # An added line has its own date.
            written, part = stamp[1], part[stamp.end():]
        for m in PATTERN.finditer(part):
            try:
                days = sorted({d.isoformat() for d in meant(m, date.fromisoformat(written)) if d >= today})
            except (ValueError, OverflowError):
                continue
            if days and tuple(days) not in seen:
                seen.add(tuple(days))
                around = part[max(0, m.start() - 30):m.end() + 30].strip()
                out.append(dict(words=m[0].strip(), around=around, days=days))
                if len(out) == LIMIT:
                    return out
    return out


# ---- days in a question ----

# Only words that mean one period. "Before yesterday", "since last week", "the last week of March" and "than last month"
# mean another one, and "지난 3일" is also the 3rd. A Korean word must end after its particle: "오늘의집" is a name.
ASKED = re.compile(r"""
    (?<![\w-])(?<!before\ )(?<!since\ )(?<!until\ )(?<!till\ )(?<!by\ )(?<!from\ )(?<!after\ )(?<!as\ of\ )(?<!than\ )(?<!to\ )(?<!vs\ )(?<!with\ )
    (?:
      (?P<day>yesterday|today)
    | (?<!the\ )(?P<which>last|this)\ (?P<unit>week|month)
    | (?:last|past)\ (?P<count>[1-9]\d?)\ (?P<units>day|week)s?
    )(?:['’]s)?(?![\w-]|\ of\b)
    | (?<!\w)(?:
      (?P<koday>어제|오늘)
    | (?P<kowhich>지난|저번|이번)\ ?(?P<kounit>주|달)
    | 최근\ ?(?P<kocount>[1-9]\d?)(?P<kounits>일|주)(?:간|\ ?동안)?
    )(?:에는|에도|에|엔|의|은|는|도)?(?!\w|\ (?:이후|이전|전|부터|까지|보다|대비))
    """, re.VERBOSE | re.IGNORECASE)
ENGLISH = {"어제": "yesterday", "오늘": "today", "지난": "last", "저번": "last", "이번": "this", "주": "week", "달": "month", "일": "day"}


def asked(question, on):
    """Return dict(words, after, before, rest) for the past days that a question names, or None.

    after is the first day and before the one after the last. rest: the question without the words. on: today.
    """
    # Words in quotes are to be found as written.
    found = list(ASKED.finditer(re.sub(r'"[^"]*"', lambda m: " " * len(m[0]), question)))
    if len(found) != 1:
        return None
    m, today = found[0], date.fromisoformat(on)
    rest = re.sub(r"\s+([?!.,])", r"\1", " ".join((question[:m.start()] + " " + question[m.end():]).split()))
    if not re.search(r"\w", rest):
        return None
    word = lambda *names: next((ENGLISH.get(m[n], m[n].lower()) for n in names if m[n]), None)
    end = today + timedelta(days=1)
    if name := word("day", "koday"):
        start, end = (today, end) if name == "today" else (today - timedelta(days=1), today)
    elif count := word("count", "kocount"):
        # The first of these days began before this hour, so it counts too.
        start = today - timedelta(days=int(count) * (7 if word("units", "kounits") == "week" else 1))
    elif word("unit", "kounit") == "week":
        start = today - timedelta(days=today.weekday() + 7 * (word("which", "kowhich") == "last"))
        # In English "last week" can also mean the last seven days. 지난주 does not.
        end = end if (m["which"] or "").lower() == "last" else start + timedelta(days=7)
    else:
        first = today.replace(day=1)
        start, end = first, (first + timedelta(days=31)).replace(day=1)
        if word("which", "kowhich") == "last":
            start, end = (first - timedelta(days=1)).replace(day=1), first
    return dict(words=question[m.start():m.end()], after=start.isoformat(), before=end.isoformat(), rest=rest)
