"""Detects credentials and identity numbers, because Git history keeps every saved version."""
import re
import unicodedata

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
                         r"|credentials)(?i:[_-](?!(?:count|polic|limit|budget|type|name|usage|size|length|expir|ttl|index|url)[a-z]{0,9}[\"']?\s{0,9}[=:]"
                         r"|enabled[\"']?\s{0,9}[=:]\s{0,9}(?:true|false|yes|no|on|off|[01])\b)[a-z0-9]{1,20}){0,4}\d{0,3}[\"']?\s{0,9}(?:=\s{0,9}(?:\"[^\"]+\"|'[^']+'|[^\s\"']\S*)"
                         r"|:\s{0,9}(?:\"[^\"]+\"|'[^']+'))",
    "password": r"(?i:password|passwd|passcode|\bpwd|api[ _-]?key|access[ _-]?key|secret|token|비밀번호|비번|암호|패스워드)"
                r"[\"']?\s{0,9}(?:[:=]|(?i:\bis\b)|은|는|이|가)\s{0,9}"
                # A number followed by a Korean unit is a rule, such as "every 90 days".
                r"(?P<v>(?!\d[\d,.]{0,12}\s?(?:일|년|월|개|자|회|번|시간|분|초|주|%))(?=\S{0,200}\d)\S{4,})",
    "Korean password": r"(?:비밀번호|비번|패스워드|암호)\s{0,9}[:=]\s{0,9}(?P<v>(?!\d+[가-힣])[!-~]{4,})",
    "short password assignment": r"(?i:[a-z0-9]_(?:pass|pw))[\"']?\s{0,9}(?:=|:(?=\s{0,9}[\"']))\s{0,9}"
                                 r"(?P<v>\"[^\"\n]+\"|'[^'\n]+'|[^\s\"']\S*)",
    "curl password": r"\bcurl\b[^\n]{0,200}?(?<=\s)(?:-u|--user)(?:\s{1,9}|=)?[\"']?[^\s:\"']+:(?P<v>[^\s\"']+)",
    "database command password": r"\b(?:mysql|mysqldump|mysqladmin|mariadb)\b[^\n]{0,200}?(?<=\s)-p"
                                 r"(?P<v>\"[^\"\n]+\"|'[^'\n]+'|[^\s\"'-]\S*)",
    "AWS secret key": r"(?<![\w/+-])(?=[\w/+]*\d)(?=[\w/+]*[a-z])(?=[\w/+]*[A-Z])(?=[\w/+]*[/+])[A-Za-z0-9/+]{40}(?![\w/+=-])",
    "random token": r"(?<![\w/+-])(?=[\w+-]*\d)(?=[\w+-]*[a-z])(?=[\w+-]*[A-Z])[\w+-]{32,}(?![\w/+-])",
    "resident number": rf"(?<!\d)(?<!\d\.){_BIRTH} ?[{_DASH}. ·] ?[1-8]\d{{6}}(?!\d)",
    # Numbers issued since October 2020 have no checksum, so a label is the only sign when there is no separator.
    "labelled resident number": rf"(?:주민(?:등록)?\s?번호|외국인\s?등록\s?번호|(?i:\brrn\b))[^\d\n]{{0,10}}{_BIRTH}[1-8]\d{{6}}(?!\d)",
}
COMPILED = {name: re.compile(p, re.DOTALL if name == "private key" else 0) for name, p in PATTERNS.items()}
# Kinds whose value may be a reference to a secret instead of the secret.
WITH_VALUE = {"URL password", "secret assignment", "password", "Korean password", "short password assignment",
              "curl password", "database command password"}
_PLACEHOLDER = (r"(?:\$\{\w+\}|\$[A-Z_][A-Z0-9_]*|\$\([^)\n]*\)|<[A-Za-z가-힣_ -]+>|\{\{[^}\n]*\}\}|\*{3,}|x{3,}"
                r"|\[redacted\]|None|null|nil|undefined|[Tt]rue|[Ff]alse)")
NOT_SECRET = re.compile(
    # A comparison with a variable. A comparison with a quoted text stays refused.
    r"={1,2}\s{1,9}(?![\"'=\s])"
    rf"|\s{{0,9}}(?:\"{_PLACEHOLDER}\"|'{_PLACEHOLDER}'|[\"']?{_PLACEHOLDER}[\"']?(?=[.,;:)\]}}\"']*(?:$|\s)|@))"
    # Code that reads or makes the value.
    r"|\s{0,9}(?:[A-Za-z_]\w*(?:\.\w+)+[\(\[]|[A-Za-z_]\w*\((?=\s?[)\"'])|[a-z]+(?:_[a-z]+)+\()")
COMPARED = re.compile(r"={1,2}\s{0,9}(?:\"[^\"\n]*\"|'[^'\n]*')")
YEARS = re.compile(rf"(?:19|20)\d\d(?:[ .\n{_DASH}]{{1,3}}(?:19|20)\d\d)*")
DIGIT_GROUPS = re.compile(rf"\d+(?:[ {_DASH}]\d+)*")
# Dots and line breaks are accepted only in the usual card groupings, or lists of numbers would be refused.
_GAP = rf"[ .\n·{_DASH}]{{1,3}}"
SPLIT_CARD = re.compile(rf"(?<!\d)(?=((?:\d{{4}}{_GAP}){{3}}\d{{4}}(?!\d)|\d{{4}}{_GAP}\d{{6}}{_GAP}\d{{4,5}}(?!\d)))")
RESIDENT = re.compile(rf"(?<!\d){_BIRTH}[1-8]\d{{6}}(?!\d)")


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


def _wordy(token):
    """Whether a long name reads as words, such as a note title, and not as random characters."""
    words = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", token)
    return (len(words) >= 3 and sum(map(len, words)) / len(words) >= 4
            and len(re.findall(r"\d+", token)) <= 3)


def _spans(name, text):
    """Yield where one kind of secret appears. find and redact both use this, so they cannot disagree."""
    if name == "card or resident number":
        yield from _cards(text)
        for match in SPLIT_CARD.finditer(text):
            if _is_card(match[1]) and not YEARS.fullmatch(match[1]):
                yield match.span(1)
        for match in RESIDENT.finditer(text):
            if _is_resident(match.group()):
                yield match.span()
        return
    for match in COMPILED[name].finditer(text):
        end = match.end()
        if name in WITH_VALUE:
            if "v" in match.re.groupindex:
                value = match.start("v")
            else:
                value = match.start() + re.search("[=:]", match.group()).end()
            if NOT_SECRET.match(text, value):
                continue
            # The pattern stops at the second = of a comparison, so take in the quoted value behind it.
            compared = COMPARED.match(text, value)
            end = max(end, compared.end() if compared else 0)
        if name == "random token" and _wordy(match.group()):
            continue
        yield match.start(), end


KINDS = (*COMPILED, "card or resident number")


# Characters that render as nothing. Format characters are matched by category as well.
INVISIBLE = {0x034F, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x3164, 0xFFA0, *range(0x180B, 0x1810), *range(0xFE00, 0xFE10),
             *range(0xE0100, 0xE01F0)}


def _visible(text, blank):
    return "".join(blank if ord(c) in INVISIBLE or unicodedata.category(c) == "Cf" else c for c in text)


def _tidy(text):
    """Shorten blank runs, so the bounded gaps in the patterns stay fast without being a way around them."""
    return re.sub(r"\s{2,}", lambda m: "\n" if "\n" in m.group() else " ", unicodedata.normalize("NFKC", text))


def _views(text):
    """Read the text as shown, and with invisible characters as either nothing or a gap."""
    return list(dict.fromkeys(_tidy(t) for t in (_visible(text, ""), _visible(text, " "), text)))


def find(text):
    """Return the kinds of sensitive data present. Never returns the values."""
    views = _views(text)
    return [name for name in KINDS if any(next(_spans(name, v), None) for v in views)]


def redact(text):
    views = _views(text)
    # With invisible characters a finding in one view has no known place in another, so hide everything.
    if len(views) > 1 and find(text):
        return "[redacted]"
    text = views[0]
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
