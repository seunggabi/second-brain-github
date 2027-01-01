"""Detects credentials and identity numbers, because Git history keeps every saved version."""
import re
import unicodedata
from bisect import bisect
from pathlib import Path

# A token character, or a line break inside a token that was wrapped onto the next line.
_B = r"(?:[\w-]|\n(?=[\w-]{0,80}\d))"
# Dashes that editors substitute for a hyphen.
_DASH = "\\-\u2010-\u2015\u2212"
_BIRTH = r"\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])"

PATTERNS = {
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----"
                   r"(?:.*?-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----|.*)",
    "provider token": rf"\b(?:sk-{_B}{{16,}}|gh[pousr]_{_B}{{20,}}|github_pat_{_B}{{20,}}|xox[abprs]-{_B}{{10,}}"
                      rf"|(?:AKIA|ASIA)(?:\n?[A-Z0-9]){{16}}|AIza{_B}{{30,}}|npm_{_B}{{30,}}|glpat-{_B}{{16,}}"
                      rf"|hf_{_B}{{20,}}|[sr]k_(?:live|test)_{_B}{{16,}}|do[opr]_v1_(?:\n?[a-f0-9]){{64}}"
                      r"|dapi(?:\n?[a-f0-9]){32}(?:-\d)?|shp(?:at|ca|pa|ss)_(?:\n?[a-fA-F0-9]){32}"
                      r"|AGE-SECRET-KEY-1(?:\n?[0-9A-Z]){58})",
    "JWT": rf"(?<![\w-])eyJ{_B}{{8,}}\.\n?{_B}{{8,}}\.\n?{_B}{{8,}}",
    "bearer token": r"(?i:\bbearer\s+)[\w.~+/=-]{16,}",
    "login header": r"(?i:authorization[\"']?\s{0,9}:\s{0,9}[\"']?basic\s{1,9})[\w+/=]{8,}",
    "webhook URL": r"hooks\.slack\.com/services/\w+/\w+/\w+|discord(?:app)?\.com/api/webhooks/\d+/[\w-]{20,}",
    "URL password": r"(?<=://)[^\s/:@]*:[^\s/@]+(?=@)",
    "secret assignment": r"(?i:token|secret|password|passwd|api[_-]?key|private[_-]?key|access[_-]?key|aws_key"
                         r"|credentials)(?i:[_-](?!(?:(?:count(?:er|down)?|limit(?:er)?|budget|type|name|usage|size|length|url|ttl)s?|polic(?:y|ies)|expir(?:e|es|ed|y|ation|ing)|index(?:es)?)[\"']?\s{0,9}[=:]"
                         r"|enabled[\"']?\s{0,9}[=:]\s{0,9}(?:true|false|yes|no|on|off|[01])\b)[a-z0-9]{1,20}){0,4}\d{0,3}[\"']?\s{0,9}(?:=\s{0,9}(?:\"[^\"]+\"|'[^']+'|[^\s\"']\S*)"
                         r"|:\s{0,9}(?:\"[^\"]+\"|'[^']+'))",
    "password": r"(?i:password|passwd|passcode|\bpwd|api[ _-]?key|access[ _-]?key|secret|token|비밀번호|비번|암호|패스워드)"
                r"[\"']?\s{0,9}(?:[:=]|(?i:\bis\b)|은|는|이|가)\s{0,9}"
                # A short number with a unit is a rule, such as "every 90 days", unless the value goes on.
                r"(?P<v>(?!\d{1,4}\s?(?:일|년|월|개|자|회|번|시간|분|초|주|%)[가-힣]*(?:[.,\s]|$))(?=\S{0,200}\d)\S{4,})",
    "Korean password": r"(?:비밀번호|비번|패스워드|암호)\s{0,9}[:=]\s{0,9}(?P<v>(?!\d+[가-힣])[!-~]{4,})",
    "computed password": r"(?i:password|passwd|secret|token|api[_-]?key)[\"']?\s{0,9}:\s{0,9}"
                         r"(?P<v>(?:\$\(|\{\{|[A-Za-z_][\w.]*\()[^\n]*)",
    "compared password": r"(?i:password|passwd|secret|token|api[_-]?key)[\"']?\s{0,9}!==?\s{0,9}(?:\"[^\"\n]+\"|'[^'\n]+')",
    # A value such as "90일" must not hide a password written after it.
    "password after a number": r"(?:비밀번호|비번|패스워드|암호)\s{0,9}[:=]\s{0,9}\d+(?:일|년|월|개|자|회|번|시간|분|초|주|%)\S{0,9}"
                               r"[ \t]{1,9}(?=[!-~]{0,99}\d)(?=[!-~]{0,99}[A-Za-z])[!-~]{8,}",
    "short password assignment": r"(?i:[a-z0-9]_(?:pass|pw))[\"']?\s{0,9}(?:=|:(?=\s{0,9}[\"']))\s{0,9}"
                                 r"(?P<v>\"[^\"\n]+\"|'[^'\n]+'|[^\s\"']\S*)",
    "curl password": r"\bcurl\b[^\n]{0,200}?(?<=\s)(?:-u|--user)(?:\s{1,9}|=)?(?![가-힣])(?P<q>[\"']?)[^\s:\"']+:(?P<v>[^\s\"']+)",
    "database command password": r"\b(?:mysql|mysqldump|mysqladmin|mariadb)\b[^\n]{0,200}?(?<=\s)-p(?![가-힣])"
                                 r"(?P<v>\"[^\"\n]+\"|'[^'\n]+'|[^\s\"'-]\S*)",
    # A lone quote before a blank ends the word, because it closes one that opened before the option.
    # The value is one whole shell word, so nothing behind a quote, an escaped space or a command is left. _spans wants a digit in it.
    "option password": r"(?<!\S)--?(?i:[a-z0-9]{1,20}[_-]){0,4}(?i:password|passwd|secret|token|api[_-]?key|access[_-]?key)(?:[ \t]|\\\n){1,9}"
                       r"(?P<v>(?!-)(?:\"(?:\\.|[^\"\\\n])*\"|'[^'\n]*'|`[^`\n]*`|\$\((?:[^()\n]|\([^()\n]*\))*\)?|\\.|[^\s\"'`\\]|[\"'`](?!\s|$)[^\n]*)+)",
    "password element": r"<(?P<tag>(?i:password|passwd|secret|token|api[._-]?key|access[._-]?key))(?:\s[^<>\n]{0,200})?>"
                        r"\s{0,9}(?P<v>(?=[^<\n]{0,200}\d)[^<\s][^<\n]{3,200})(?=\s{0,9}</(?P=tag))",
    "AWS secret key": r"(?<![\w/+-])(?=[\w/+]*\d)(?=[\w/+]*[a-z])(?=[\w/+]*[A-Z])(?=[\w/+]*[/+])[A-Za-z0-9/+]{40}(?![\w/+=-])",
    "random token": r"(?<![\w/+-])(?=[\w+-]*\d)(?=[\w+-]*[a-z])(?=[\w+-]*[A-Z])[\w+-]{32,}(?![\w/+-])",
    "resident number": # A dot also follows decimals, so only that form is skipped after "digit.", which a list number looks like.
                       rf"(?<!\d){_BIRTH}(?: ?[{_DASH} ·] ?|(?<!\d\.\d{{6}}) ?\. ?)[1-8]\d{{6}}(?!\d)",
    # Numbers issued since October 2020 have no checksum, so a label is the only sign when there is no separator.
    "labelled resident number": rf"(?:주민(?:등록)?\s?번호|외국인\s?등록\s?번호|(?i:\brrn\b))[^\d\n]{{0,10}}{_BIRTH}[1-8]\d{{6}}(?!\d)",
}
# ASCII, because Korean puts a particle right after a word, and as a letter it would hide where a token ends.
COMPILED = {name: re.compile(p, re.ASCII | (re.DOTALL if name == "private key" else 0)) for name, p in PATTERNS.items()}
# Kinds whose value may be a reference to a secret instead of the secret.
WITH_VALUE = {"URL password", "secret assignment", "password", "Korean password", "short password assignment",
              "curl password", "database command password"}
WITH_VALUE |= {"computed password", "option password", "password element"}

# A value is exempt only when all of it is a reference or a placeholder. Anything unsure stays refused.
_NAME = r"(?:[A-Z]+(?:_[A-Z0-9]+)*|[a-z]+(?:_[a-z]+)*)"
_DOTTED = r"[A-Za-z_]+(?:\.[A-Za-z_]+)*"
_VARIABLE = r"[a-z_]+(?:\.[a-z_]+)*"
_PLACEHOLDER = (
    rf"(?:\$\{{{_NAME}\}}|\$[A-Z]+(?:_[A-Z0-9]+)*"
    # Shell substitution only for commands that read a secret from somewhere else.
    r"|\$\((?:cat (?:~|\.{1,2})?/[\w./-]+|pass show [\w./-]+|gh auth token)\)"
    rf"|\{{\{{ ?{_DOTTED} ?\}}\}}"
    r"|<(?=[^<>\n]{0,40}(?i:password|passwd|token|key|secret|your|비밀번호|토큰))[A-Za-z가-힣_ -]{2,40}>"
    # Calls that read the value: no default and no literal other than the name of a setting.
    rf"|(?:os\.)?(?:getenv|environ\.get)\((?:\"{_NAME}\"|'{_NAME}')\)"
    rf"|(?:os\.)?environ\[(?:\"{_NAME}\"|'{_NAME}')\]"
    rf"|{_DOTTED}\(\)"
    r"|\*{3,}|x{3,}|\[redacted\]|None|null|nil|undefined|[Tt]rue|[Ff]alse)")
_QUOTABLE = rf"\s{{0,9}}(?P<quote>[\"']?){_PLACEHOLDER}(?P=quote)"
# After an assigned value only closing punctuation or a Korean particle may follow on the line.
ASSIGNED = re.compile(
    rf"(?:{_QUOTABLE}|={{1,2}}\s{{1,9}}{_VARIABLE})"
    r"[\"'.,;:)\]}]*(?: ?(?:로|를|을|은|는|이|가|에|의|입니다)\.?)?[ \t]*(?=\n|$)")
# A shell word or URL part ends at a space, a closing quote or the @ before the host.
WORD = re.compile(rf"{_QUOTABLE}(?=[\"']?(?:\s|$)|@)")
WORD_KINDS = {"URL password", "curl password", "database command password", "option password"}
# A refused value that starts like code is hidden to the end of its line, so no argument is left behind.
CODE = re.compile(r"\s{0,9}[\"']?(?:[$<*=\[]|\{\{|[A-Za-z_][\w.]*[\(\[]|(?:None|null|nil|undefined|[Tt]rue|[Ff]alse|xxx)\b)")
COMPARED = re.compile(r"={1,2}\s{0,9}(?:\"[^\"\n]*\"|'[^'\n]*')")
YEARS = re.compile(rf"(?:19|20)\d\d(?:[ .\n{_DASH}]{{1,3}}(?:19|20)\d\d)*")
DIGIT_GROUPS = re.compile(rf"\d+(?:[ {_DASH}]\d+)*")
# Dots and line breaks are accepted only in the usual card groupings, or lists of numbers would be refused.
_GAP = rf"[ .\n·{_DASH}]{{1,3}}"
SPLIT_CARD = re.compile(rf"(?<!\d)(?=((?:\d{{4}}{_GAP}){{3}}\d{{4}}(?!\d)|\d{{4}}{_GAP}\d{{6}}{_GAP}\d{{4,5}}(?!\d)))")
RESIDENT = re.compile(rf"(?<!\d){_BIRTH}[1-8]\d{{6}}(?!\d)")
# A note ID, commit, checksum or UUID, whose digits pass for a card number about once in a thousand. This is a way past
# the check, so the whole word must have exactly that form and hold a letter other than D and F. The data of a
# card's stripe is digits with a D, filled up with F.
ID = re.compile(r"(?<!\w)(?:(?=[0-9df]*[abce])(?:[0-9a-f]{64}|[0-9a-f]{40}|[0-9a-f]{32})"
                r"|(?=[0-9df-]{0,35}[abce])[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})(?!\w)", re.IGNORECASE)

# Words of ordinary names. Words that announce a secret, such as key or password, are left out on purpose.
NAME_WORDS = frozenset(Path(__file__).with_name("words.txt").read_text("utf-8").split())
# Words that hold a title together. A passphrase from a generator is a row of words without them.
JOINING = frozenset("a all an and are as at be before by for from how in is it of on or the to what why with you your "
                    "con como de del el en la las los para por que un una y".split())
# Words that programs and people put around the name of a file or a task.
AROUND = frozenset("copy cropped draft edited feature final fix img pxl rev reviewed scan screenshot signed version vid".split())
# A full date, and a time of day behind it. Pixel phones add the milliseconds.
DATED = re.compile(r"(?<=PXL_)20\d{6}_\d{9}(?![A-Za-z\d])|(?<!\d)(?:19|20)\d\d([-_.]?)(?:0[1-9]|1[0-2])\1(?:0[1-9]|[12]\d|3[01])"
                   r"(?:[-_](?:[01]\d|2[0-3])([-_.]?)[0-5]\d\2[0-5]\d)?(?![A-Za-z\d])")


def _is_name(text, start, end):
    """Whether a long run is a name of known words, dates and short numbers, such as "Notes-For-The-Trip-2026-12-30".

    Anything unsure is no name, because a hidden secret is worse than a refused note.
    """
    # What a dot joins to the run belongs to the name, so a secret there counts too.
    whole = re.search(r"[\w.+-]{0,80}\Z", text[max(0, start - 80):start], re.ASCII)[0] + text[start:end]
    whole += re.match(r"[\w.+-]{0,80}", text[end:end + 80], re.ASCII)[0]
    whole = re.sub(r"\.(?:docx|jpe?g|pdf|png|pptx|xlsx)\Z", "", whole)
    whole, dates = DATED.subn("-/-", whole)
    digits = odd = row = joining = 0
    for part in re.split(r"[-_.]+", whole):
        words = re.fullmatch(r"([A-Z]?[a-z]+|[A-Z]+)([A-Z][a-z]+|[A-Z]+)?(\d{0,2})", part)
        if part in ("", "/"):
            row = 0 if part else row
        elif part.isdigit():
            digits += 0 if re.fullmatch(r"(?:19|20)\d\d", part) else len(part)
        elif words and all({w.lower(), w.lower().removesuffix("s")} & NAME_WORDS for w in words.groups()[:2] if w):
            odd += bool(words[3])
            word = part.rstrip("0123456789").lower()
            joining += word in JOINING
            row = 0 if word in JOINING | AROUND else row + 1 + bool(words[2])
        elif re.fullmatch(r"[A-Za-z]\d{0,2}|m4a|\d{1,2}(?:st|nd|rd|th|[a-z])|(?:19|20)\d0s|(?:DSC|GOPR|WA|arXiv)\d{4,5}|\d{5}v\d", part):
            odd += 1
        else:
            return False
        if row > 3 or digits > 6 or odd > 3:
            return False
    return bool(dates or joining)


def _is_card(text):
    digits = [int(c) for c in text if c.isdigit()]
    doubled = [sum(divmod(d * 2, 10)) for d in digits[-2::-2]]
    return digits[0] in (2, 3, 4, 5, 6) and (sum(digits[-1::-2]) + sum(doubled)) % 10 == 0


def _is_resident(text):
    digits = [int(c) for c in text]
    return (11 - sum(d * w for d, w in zip(digits, (2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5))) % 11) % 10 == digits[12]


def _cards(text):
    """Yield the span of each card number, trying every run of whole digit groups."""
    for run in DIGIT_GROUPS.finditer(text):
        groups = [(m.start() + run.start(), m.end() + run.start()) for m in re.finditer(r"\d+", run.group())]
        done = 0
        for i, (start, _) in enumerate(groups):
            size, found = 0, None
            for first, end in groups[i:i + 5]:
                size += end - first
                if size > 19:
                    break
                if size >= 13 and _is_card(text[start:end]) and not YEARS.fullmatch(text[start:end]):
                    found = end
                if end - first < 4:  # Only the last group of a card is shorter. This also skips dates.
                    break
            if found and start >= done:
                done = found
                yield start, found


def _numbers(text):
    """Yield the span of each card or resident number."""
    yield from _cards(text)
    for match in SPLIT_CARD.finditer(text):
        if _is_card(match[1]) and not YEARS.fullmatch(match[1]):
            yield match.span(1)
    for match in RESIDENT.finditer(text):
        if _is_resident(match.group()):
            yield match.span()


def _spans(name, text):
    """Yield where one kind of secret appears. find and redact both use this, so they cannot disagree."""
    if name == "card or resident number":
        ids = [m.span() for m in ID.finditer(text)]
        for start, end in _numbers(text):
            before = bisect(ids, (start, len(text)))
            # A number that starts or ends outside the ID is still found.
            if not before or end > ids[before - 1][1]:
                yield start, end
        return
    covered = 0
    for match in COMPILED[name].finditer(text):
        end = match.end()
        # Already hidden. Looking again would read the rest of a long line once per match.
        if end <= covered or name == "random token" and _is_name(text, match.start(), end):
            continue
        if name in WITH_VALUE:
            if "v" in match.re.groupindex:
                value = match.start("v")
            else:
                value = match.start() + re.search("[=:]", match.group()).end()
            harmless = (WORD if name in WORD_KINDS else ASSIGNED).match(text, value)
            if name == "option password":
                # Like "password", a short word or one without a digit is no value. docs/hooks.md says so.
                if len(match["v"]) < 4 or not re.search(r"\d", match["v"]):
                    continue
                # A reference is exempt only as the whole word.
                if harmless and harmless.end() < end:
                    harmless = None
            # A quoted curl user must close the quote right after the password, or the password goes on.
            if harmless and (not match.groupdict().get("q") or text.startswith(match["q"], harmless.end())):
                continue
            # The pattern stops at the second = of a comparison, so take in the quoted value behind it.
            compared = COMPARED.match(text, value)
            end = max(end, compared.end() if compared else 0)
            quote = match.groupdict().get("q")
            if quote:
                closing = text.find(quote, value)
                end = max(end, closing + 1)
            if name not in WORD_KINDS and CODE.match(text, value):
                line = text.find("\n", value)
                line = len(text) if line < 0 else line
                # Brackets inside quoted text do not close a call.
                code = re.sub(r"\"[^\"]*\"|'[^']*'", "", text[value:line])
                # Count what stays open, so a stray closer earlier on the line cannot offset a later opener.
                opened = 0
                for bracket in re.findall(r"[()\[\]{}]", code):
                    opened = opened + 1 if bracket in "([{" else max(opened - 1, 0)
                end = max(end, len(text) if opened else line)
        covered = max(covered, end)
        yield match.start(), end


KINDS = (*COMPILED, "card or resident number")


# Characters that render as nothing. Format characters are matched by category as well.
INVISIBLE = {0x034F, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x3164, 0xFFA0, *range(0x180B, 0x1810), *range(0xFE00, 0xFE10),
             *range(0xE0100, 0xE01F0)}


def unseen(char):
    return ord(char) in INVISIBLE or unicodedata.category(char) == "Cf"


def _visible(text, blank):
    return "".join(blank if unseen(c) else c for c in text)


def seen(text, blank=""):
    """Return the text as a reader sees it, for finding only: NFKC, and invisible characters as blank.

    Positions in the result do not belong to the original.
    """
    return unicodedata.normalize("NFKC", _visible(text, blank))


def _tidy(text):
    """Shorten blank runs, so the bounded gaps in the patterns stay fast without being a way around them.

    Other kinds of blanks become a space, because the patterns know the ASCII ones only.
    """
    return re.sub(r"\s{2,}|[^\S \t\n]", lambda m: "\n" if "\n" in m.group() else " ", unicodedata.normalize("NFKC", text))


def _views(text):
    """Read the text as shown, and with invisible characters as either nothing or a gap."""
    return list(dict.fromkeys(_tidy(t) for t in (seen(text), seen(text, " "), text)))


def find(text):
    """Return the kinds of sensitive data present. Never returns the values."""
    found = _views(text)
    return [name for name in KINDS if any(next(_spans(name, v), None) for v in found)]


def redact(text):
    found = _views(text)
    # With invisible characters a finding in one view has no known place in another, so hide everything.
    if len(found) > 1 and find(text):
        return "[redacted]"
    text = found[0]
    parts, end = [], 0
    for start, stop in sorted(span for name in KINDS for span in _spans(name, text)):
        if start >= end:
            parts += [text[end:start], "[redacted]"]
        end = max(end, stop)
    result = "".join([*parts, text[end:]])
    return "[redacted]" if find(result) else result


def check(*texts):
    kinds = sorted({kind for text in texts if text for kind in find(text)})
    if kinds:
        raise ValueError(f"Not saved: this looks like it contains a {', '.join(kinds)}. "
                         "Remove it first. Git history would keep it permanently.")
