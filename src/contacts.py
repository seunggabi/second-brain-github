"""Keep email addresses and phone numbers out of what an AI client gets. The notes, Git and the screens of the user stay as they are.

Off until the user turns it on, for each profile. It reads shapes of text, so an address written in words passes. A program
that runs as the user can still read the files and GitHub itself: this covers the answers of this program only.
"""
import contextlib
import contextvars
import json
import re

import profiles

# One number for each contact in an answer: {(kind, value): number}. None while nobody masks.
TABLE = contextvars.ContextVar("contacts", default=None)
# With any brackets or none, because a client may write it in another way.
MARK = re.compile(r"masked[ _-]+(?:email|phone)[ _-]+\d+", re.IGNORECASE)
# Full-width letters, digits and signs as the usual ones. Each stays one character.
WIDE = {0xFF01 + n: 0x21 + n for n in range(94)}
BACK = ("This text holds a placeholder such as [masked email 1] in the place of an address or number that you were not shown, so nothing "
        "was saved. Leave the text as it is, add to it with append, or ask the user to edit the note.")
UNREADABLE = "contacts.json cannot be read, so nobody knows whether to mask contact details, and nothing is given out. Set mask_contacts again in the settings."
_S = r"[ \u00a0.\-\u2010-\u2015\u2212/)·]"
# ASCII first, so that a Korean particle after an address is no part of it. A clone address of GitHub is no contact.
EMAILS = (re.compile(r"(?<![A-Za-z0-9._%+'-])(?!git@)[A-Za-z0-9._%+'-]+[@＠][A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"),
          re.compile(r"(?<![\w.+-])(?!git@)[\w.+-]+[@＠][\w-]+(?:\.[\w-]+)+"))
# Not inside a word, a longer number, a date, a version or an ID with hyphens.
_START = r"(?<![A-Za-z0-9])(?<!\d[.:\-])(?<![0-9a-f]{4}-)"
_END = r"(?!\d)(?![0-9a-f]{4})"
_area = lambda digits: rf"(?:\({digits}\)|{digits})"
# The first part of a number, with or without parentheses.
_KOREAN, _SHORT, _LONG, _AMERICAN = map(_area, (r"0(?:1[016-9]|2|[3-6]\d|70|80|50\d)", r"0\d{1,4}", r"0\d{2,4}", r"[2-9]\d{2}"))
PHONE = re.compile(rf"""{_START}(?:
    (?:\+|00)82{_S}{{0,2}}(?:\(0{_S})?0?(?:10|1[16-9]|2|[3-6]\d|70|80|50\d){_S}{{0,2}}\d{{3,4}}{_S}{{0,2}}\d{{4}}
    |\+1{_S}{{0,2}}\(?\d{{3}}{_S}{{0,2}}\d{{3}}{_S}{{0,2}}\d{{4}}
    |(?:\+|00)[1-9](?:[ \u00a0.\-\u2010-\u2015/()]{{0,3}}\d){{7,14}}
    |{_KOREAN}{_S}{{0,2}}\d{{3,4}}{_S}{{0,2}}\d{{4}}
    |{_SHORT}{_S}{{1,2}}\d{{2,4}}{_S}\d{{4}}
    |{_LONG}{_S}{{1,2}}\d{{5,8}}
    |0\d(?:{_S}\d{{2}}){{4}}
    |1[568]\d\d-(?!(?:1[5-9]|20)\d\d(?!\d))\d{{4}}
    |(?:1{_S})?{_AMERICAN}{_S}{{1,2}}[2-9]\d{{2}}{_S}\d{{4}}
    ){_END}""", re.VERBOSE)
DAY = re.compile(r"\d{1,2}([ ./\-])\d{1,2}\1(?:19|20)\d\d")


def file():
    return profiles.home() / "contacts.json"


def on():
    """Tell whether the user turned this on. A file that cannot be read stops the answer, because nobody knows then."""
    try:
        found = json.loads(file().read_text("utf-8"))["mask"]
    except FileNotFoundError:
        return False
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        found = None
    if type(found) is not bool:
        raise RuntimeError(UNREADABLE)
    return found


def switch(value):
    import hook

    hook.replace(file(), json.dumps(dict(mask=value)) + "\n")


def found(text):
    """Yield (start, end, (kind, value)) for each contact in a text. Two spellings of one number have one value."""
    text, taken = text.translate(WIDE), []
    for pattern in (*EMAILS, PHONE):
        for match in pattern.finditer(text):
            if any(match.start() < end and start < match.end() for start, end, _ in taken):
                continue
            if pattern is PHONE:
                if DAY.match(match[0]):
                    continue
                digits = "".join(str(int(c)) for c in match[0] if c.isdecimal())
                plus = match[0][0] == "+"
                digits = digits if plus or not digits.startswith("00") else digits[2:]
                home = digits.startswith("82") and (plus or match[0].startswith("00"))
                value = "phone", "0" + digits[2:].lstrip("0") if home else digits
            else:
                value = "email", match[0].replace("＠", "@").casefold()
            taken.append((*match.span(), value))
    return sorted(taken)


def mask(text):
    """Return a text with its contacts replaced while an answer to an AI client is made. Call it before a text is cut."""
    if (table := TABLE.get()) is None:
        return text
    out, last = [], 0
    for start, end, value in found(text):
        number = table.setdefault(value, 1 + sum(kind == value[0] for kind, _ in table))
        out += [text[last:start], f"[masked {value[0]} {number}]"]
        last = end
    return "".join([*out, text[last:]])


def masked(value):
    """Return an answer with the contacts in all of its strings and names replaced."""
    if TABLE.get() is None:
        return value
    if isinstance(value, str):
        return mask(value)
    if isinstance(value, dict):
        return {masked(k): masked(v) for k, v in value.items()}
    return [masked(v) for v in value] if isinstance(value, (list, tuple)) else value


@contextlib.contextmanager
def answer(wanted=None):
    """Mask in this block if the user wants it, with the same placeholder for the same contact. wanted False: never in this block."""
    token = TABLE.set({} if (on() if wanted is None else wanted) else None)
    try:
        yield
    finally:
        TABLE.reset(token)


def cleaned(value):
    """Return an answer that was made before, such as one that is repeated, as it may be given out now."""
    with answer():
        return masked(value)


def block(text, change):
    """Change the text of a content block, which mostly holds JSON."""
    import pydantic_core

    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, (dict, list)):
        return change(text)
    new = change(data)
    # An escaped line break before a number would hide it in the JSON itself.
    return text if new == data else pydantic_core.to_json(new, indent=2).decode()


def result(given, change=masked):
    """Return the answer of a tool, in each shape that it can have, with change made to its text and its data."""
    if hasattr(given, "structuredContent"):
        return given.model_copy(update=dict(content=result(given.content, change), structuredContent=change(given.structuredContent)))
    if isinstance(given, tuple):
        return result(given[0], change), change(given[1])
    # Anything but text has no mask, so it fails here instead of passing.
    return [c.model_copy(update=dict(text=block(c.text, change))) for c in given]


def refuse_back(new, old, written):
    """Refuse a change by an AI client that would put a placeholder where a contact is.

    While masking is off a placeholder is only refused when the note loses a contact, as after a switch in the middle of a session.
    """
    marks = {m for text in written for m in MARK.findall(text)}
    if not marks:
        return
    held = lambda texts: {value for text in texts for _, _, value in found(text)}
    if held(old) - held(new) or on() and marks - {m for text in old for m in MARK.findall(text)}:
        raise ValueError(BACK)
