"""Detects credentials and identity numbers, because Git history keeps every saved version."""
import re
import unicodedata

PATTERNS = {
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----(?:.*?-----END [A-Z ]*PRIVATE KEY-----|.*)",
    "provider token": r"\b(?:sk-[\w-]{16,}|gh[pousr]_\w{20,}|github_pat_\w{20,}|xox[abprs]-[\w-]{10,}"
                      r"|(?:AKIA|ASIA)[A-Z0-9]{16}|AIza[\w-]{30,}|npm_\w{30,}|hf_\w{20,}|[sr]k_live_\w{16,})",
    "JWT": r"\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}",
    "bearer token": r"(?i:\bbearer\s+)[\w.~+/=-]{16,}",
    "URL password": r"(?<=://)[^\s/:@]*:[^\s/@]+(?=@)",
    "secret assignment": r"(?i:token|secret|password|passwd|api[_-]?key|private[_-]?key|access[_-]?key|aws_key"
                         r"|credentials)[\w-]{0,64}[\"']?\s{0,9}(?:=\s{0,9}(?:\"[^\"]+\"|'[^']+'|[^\s\"']\S*)"
                         r"|:\s{0,9}(?:\"[^\"]+\"|'[^']+'))",
    "password": r"(?i:password|passwd|passcode|\bpwd|api[ _-]?key|access[ _-]?key|secret|token|비밀번호|암호|패스워드)"
                r"[\"']?\s{0,9}(?:[:=]|(?i:\bis\b)|은|는)\s{0,9}(?=\S{0,200}\d)\S{4,}",
    "AWS secret key": r"(?<![\w/+-])(?=[\w/+]*\d)(?=[\w/+]*[a-z])(?=[\w/+]*[A-Z])(?=[\w/+]*[/+])[A-Za-z0-9/+]{40}(?![\w/+=-])",
    "random token": r"(?<![\w/+-])(?=[\w+-]*\d)(?=[\w+-]*[a-z])(?=[\w+-]*[A-Z])[\w+-]{32,}(?![\w/+-])",
    "resident number": r"(?<!\d)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])-[1-8]\d{6}(?!\d)",
}
COMPILED = {name: re.compile(p, re.DOTALL if name == "private key" else 0) for name, p in PATTERNS.items()}
CARD = re.compile(r"(?<![\d-])\d(?:[ -]?\d){12,18}(?![\d-])")


def _is_card(match):
    digits = [int(c) for c in match.group() if c.isdigit()]
    doubled = [sum(divmod(d * 2, 10)) for d in digits[-2::-2]]
    return digits[0] in (2, 3, 4, 5, 6) and (sum(digits[-1::-2]) + sum(doubled)) % 10 == 0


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
    if any(_is_card(m) for v in views for m in CARD.finditer(v)):
        kinds.append("card number")
    return kinds


def redact(text):
    text = _tidy(_visible(text, ""))
    for pattern in COMPILED.values():
        text = pattern.sub("[redacted]", text)
    return CARD.sub(lambda m: "[redacted]" if _is_card(m) else m.group(), text)


def check(*texts):
    kinds = sorted({kind for text in texts if text for kind in find(text)})
    if kinds:
        raise ValueError(f"Not saved: this looks like it contains a {', '.join(kinds)}. "
                         "Remove it first. Git history would keep it permanently.")
