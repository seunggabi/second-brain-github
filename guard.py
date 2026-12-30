"""Detects credentials and identity numbers, because Git history keeps every saved version."""
import re
import unicodedata

PATTERNS = {
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----(?:.*?-----END [A-Z ]*PRIVATE KEY-----|.*)",
    "provider token": r"\b(?:sk-[\w-]{16,}|gh[pousr]_\w{20,}|github_pat_\w{20,}|xox[abprs]-[\w-]{10,}"
                      r"|(?:AKIA|ASIA)[A-Z0-9]{16}|AIza[\w-]{30,}|npm_\w{30,}|glpat-[\w-]{16,}|hf_\w{20,}|[sr]k_(?:live|test)_\w{16,})",
    "JWT": r"(?<![\w-])eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}",
    "bearer token": r"(?i:\bbearer\s+)[\w.~+/=-]{16,}",
    "login header": r"(?i:authorization[\"']?\s{0,9}:\s{0,9}[\"']?basic\s{1,9})[\w+/=]{8,}",
    "webhook URL": r"hooks\.slack\.com/services/\w+/\w+/\w+",
    "URL password": r"(?<=://)[^\s/:@]*:[^\s/@]+(?=@)",
    "secret assignment": r"(?i:token|secret|password|passwd|api[_-]?key|private[_-]?key|access[_-]?key|aws_key"
                         r"|credentials)(?i:[_-]key)?\d{0,3}[\"']?\s{0,9}(?:=\s{0,9}(?:\"[^\"]+\"|'[^']+'|[^\s\"']\S*)"
                         r"|:\s{0,9}(?:\"[^\"]+\"|'[^']+'))",
    "password": r"(?i:password|passwd|passcode|\bpwd|api[ _-]?key|access[ _-]?key|secret|token|비밀번호|암호|패스워드)"
                r"[\"']?\s{0,9}(?:[:=]|(?i:\bis\b)|은|는)\s{0,9}(?=\S{0,200}\d)\S{4,}",
    "AWS secret key": r"(?<![\w/+-])(?=[\w/+]*\d)(?=[\w/+]*[a-z])(?=[\w/+]*[A-Z])(?=[\w/+]*[/+])[A-Za-z0-9/+]{40}(?![\w/+=-])",
    "random token": r"(?<![\w/+-])(?=[\w+-]*\d)(?=[\w+-]*[a-z])(?=[\w+-]*[A-Z])[\w+-]{32,}(?![\w/+-])",
    "resident number": r"(?<!\d)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])-[1-8]\d{6}(?!\d)",
}
COMPILED = {name: re.compile(p, re.DOTALL if name == "private key" else 0) for name, p in PATTERNS.items()}
CARD_SHAPE = re.compile(r"(?<!\d)(?:\d{13,19}|\d{4}([ -])\d{4}\1\d{4}\1\d{1,7}|\d{4}([ -])\d{6}\2\d{4,5})(?!\d)")
RESIDENT = re.compile(r"(?<!\d)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])[1-8]\d{6}(?!\d)")


def _is_card(text):
    digits = [int(c) for c in text if c.isdigit()]
    doubled = [sum(divmod(d * 2, 10)) for d in digits[-2::-2]]
    return digits[0] in (2, 3, 4, 5, 6) and (sum(digits[-1::-2]) + sum(doubled)) % 10 == 0


def _is_resident(text):
    digits = [int(c) for c in text]
    return (11 - sum(d * w for d, w in zip(digits, (2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5))) % 11) % 10 == digits[12]


def _hide_numbers(text):
    """Replace card numbers, and resident numbers without a hyphen, which need a checksum to tell apart."""
    at = 0
    while match := CARD_SHAPE.search(text, at):
        at = match.start() + 1  # Digits before a card can look like its first group, so try the next group too.
        if _is_card(match.group()):
            text = text[:match.start()] + "[redacted]" + text[match.end():]
    return RESIDENT.sub(lambda m: "[redacted]" if _is_resident(m.group()) else m.group(), text)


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
    return {_tidy(t) for t in (text, _visible(text, ""), _visible(text, " "))}


def find(text):
    """Return the kinds of sensitive data present. Never returns the values."""
    views = _views(text)
    kinds = [name for name, pattern in COMPILED.items() if any(pattern.search(v) for v in views)]
    if any(_hide_numbers(v) != v for v in views):
        kinds.append("card or resident number")
    return kinds


def redact(text):
    text = _tidy(_visible(text, ""))
    for pattern in COMPILED.values():
        text = pattern.sub("[redacted]", text)
    return _hide_numbers(text)


def check(*texts):
    kinds = sorted({kind for text in texts if text for kind in find(text)})
    if kinds:
        raise ValueError(f"Not saved: this looks like it contains a {', '.join(kinds)}. "
                         "Remove it first. Git history would keep it permanently.")
