"""Dates that a text names, as proposals for a due date. The user picks one, and nothing is set without a yes."""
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
