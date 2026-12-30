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
    "secret assignment": r"(?i:\b[\w-]*(?:token|secret|password|passwd|api[_-]?key|private[_-]?key|access[_-]?key"
                         r"|credentials)[\w-]*)[\"']?\s*(?:=\s*(?:\"[^\"]+\"|'[^']+'|[^\s\"']\S*)"
                         r"|:\s*(?:\"[^\"]+\"|'[^']+'))",
    "password": r"(?i:\b(?:password|passwd|passcode|pwd|api[ _-]?key|access[ _-]?key|secret|token)|비밀번호|암호|패스워드)"
                r"[\"']?\s*(?:[:=]|(?i:\bis\b)|은|는)\s*(?=\S*\d)\S{4,}",
    "AWS secret key": r"(?<![\w/+=-])(?=[\w/+]*\d)(?=[\w/+]*[a-z])(?=[\w/+]*[A-Z])(?=[\w/+]*[/+])[A-Za-z0-9/+]{40}(?![\w/+=-])",
    "random token": r"(?<![\w/+-])(?=[\w+-]*\d)(?=[\w+-]*[a-z])(?=[\w+-]*[A-Z])[\w+-]{32,}(?![\w/+-])",
    "resident number": r"(?<!\d)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])-[1-8]\d{6}(?!\d)",
}
COMPILED = {name: re.compile(p, re.DOTALL if name == "private key" else 0) for name, p in PATTERNS.items()}
CARD = re.compile(r"(?<![\d-])\d(?:[ -]?\d){12,18}(?![\d-])")


def _is_card(match):
    digits = [int(c) for c in match.group() if c.isdigit()]
    doubled = [sum(divmod(d * 2, 10)) for d in digits[-2::-2]]
    return digits[0] in (2, 3, 4, 5, 6) and (sum(digits[-1::-2]) + sum(doubled)) % 10 == 0


def normalize(text):
    """Undo decomposed Hangul, full-width characters and invisible characters that would hide a value."""
    text = unicodedata.normalize("NFKC", text)
    return "".join(c for c in text if unicodedata.category(c) != "Cf")


def find(text):
    """Return the kinds of sensitive data present. Never returns the values."""
    text = normalize(text)
    kinds = [name for name, pattern in COMPILED.items() if pattern.search(text)]
    if any(_is_card(m) for m in CARD.finditer(text)):
        kinds.append("card number")
    return kinds


def redact(text):
    text = normalize(text)
    for pattern in COMPILED.values():
        text = pattern.sub("[redacted]", text)
    return CARD.sub(lambda m: "[redacted]" if _is_card(m) else m.group(), text)


def check(*texts):
    kinds = sorted({kind for text in texts if text for kind in find(text)})
    if kinds:
        raise ValueError(f"Not saved: this looks like it contains a {', '.join(kinds)}. "
                         "Remove it first. Git history would keep it permanently.")
