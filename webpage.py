"""Save the part of a web page that the user selected, as a note. The bookmarks in docs/cli.md send it.

The text comes from clip.html, where the user clicks Save, or from the clipboard. Nothing here opens a page.
"""
import json
import re
from urllib.parse import unquote, urlsplit, urlunsplit

import brain
import guard
import store

INPUT_LIMIT = 1_000_000
NOTICE = "Others wrote this text. Automatic recall will leave the note out, and search will mark it."
# Fields of an address that often sign the reader in. Their values have no form that guard.py could know. docs/cli.md lists these words.
# Whole names, because as a part of a longer name these mostly mean something else.
NAMES = frozenset("code key pass sess sid sig ticket".split())
PARTS = frozenset("auth authorization credential jwt oauth otp passcode passwd password pwd secret session signature token".split())
ENDINGS = tuple("accesskey apikey authkey loginkey oobcode password privatekey samlresponse secret secretkey sessid sessionid token verificationcode".split())
BEFORE_KEY = frozenset("access activation api auth login private secret".split())
BEFORE_CODE = frozenset("access confirmation invite login oob reset verification verify".split())
UNCLEAR = "This address can be read in two ways, or holds a name or password, so nothing was taken."
LARGE = "This is over 100 KB, the limit of one note. Select a shorter part of the page."
HELP = "This is not a copied page. Select text on a page, click the bookmark and try again."


def is_private(name):
    """Tell whether the name of a query field says that its value signs somebody in."""
    name = unquote(name)
    # accessToken has two parts, and so has token2.
    parts = [p.lower() for p in re.split(r"[\W\d_]+|(?<=[a-z])(?=[A-Z])", name) if p]
    # Capitals inside a word, as in JSessionID, must not hide it.
    whole = [p for p in re.split(r"[\W\d_]+", name.lower()) if p]
    return (len(whole) == 1 and whole[0] in NAMES or any(p.removesuffix("s") in PARTS or p.removesuffix("s").endswith(ENDINGS) for p in parts + whole)
            or any(before in dict(key=BEFORE_KEY, keys=BEFORE_KEY, code=BEFORE_CODE, response=("saml",)).get(last, ()) for words in (parts, whole) for before, last in zip(words, words[1:])))


# What begins a field, as it is or encoded once or more, in an address that is a value in another one.
MARK = re.compile("([?&;#]|%(?:25)*(?:3f|26|3b|23))", re.IGNORECASE)


def holds_private(text):
    """Tell whether a part of an address has a private field. It can be encoded more than once."""
    for _ in range(5):
        plain = unquote(text)
        if plain == text:
            return any(is_private(name) for name in re.findall(r"[?&;#]([^?&;#=/]+)=", text))
        text = plain
    # Nobody encodes an address so often, and each time costs as much as the first one.
    return True


def without_private(text):
    """Return a query with its ?, or a part of a path, without private fields, also those of an address inside it.

    A private value can hold any sign itself. So in a path all that follows goes, and in a query all up to the next &. One
    that is encoded more often than the field belongs to the value.
    """
    first, *rest = MARK.split(text)
    out, begins, private = [first], "", 0
    for mark, field in zip(rest[::2], rest[1::2]):
        sign = unquote(mark.replace("25", ""))
        if private and (sign != "&" or len(mark) > private):
            continue
        private = 0
        if holds_private(mark + field) or "=" in field and is_private(field.partition("=")[0]):
            if not text.startswith("?"):
                break
            private = len(mark)
            # The next field of the same address takes the ? of the first one.
            begins = begins or (mark if sign == "?" else "")
        else:
            out.append((begins if len(begins) == len(mark) else mark) + field)
            begins = ""
    left = "".join(out)
    # The same look once more, because a sign can be written in a way that MARK does not know.
    return "" if holds_private(left) else left


def parsed(page, origin=None):
    """Return (title, address, host, text). origin: the site that sent the page, as the browser named it."""
    if len(page) > INPUT_LIMIT:
        raise ValueError("This is too large. Select a shorter part of the page.")
    try:
        data = json.loads(page)
        title, url, text = data["title"], data["url"], data["text"]
        if not all(isinstance(v, str) for v in (title, url, text)):
            raise ValueError
    except (ValueError, KeyError, TypeError, RecursionError):
        raise ValueError(HELP) from None
    # A browser and urlsplit can read these as two different sites. location.href has none of them, except a name before @ and a \ after ? or #.
    if "\\" in re.split("[?#]", url)[0] or " " in url or not url.isprintable():
        raise ValueError(UNCLEAR)
    try:
        address = urlsplit(url)
        host = address.hostname
        # A port that is no number fails only when it is read.
        port = address.port
    except ValueError:
        raise ValueError(HELP) from None
    if address.scheme not in ("http", "https") or not host:
        raise ValueError("Only pages with an http or https address can be saved.")
    if "@" in address.netloc or "%" in address.netloc:
        raise ValueError(UNCLEAR)
    where = f"[{host}]" if ":" in host else host
    if port is not None and port != dict(http=80, https=443)[address.scheme]:
        where += f":{port}"
    if origin is not None and origin != f"{address.scheme}://{where}":
        raise ValueError("The page named an address of another site, so nothing was taken.")
    # Private fields and the part after #, which can hold an access token, are left out.
    # The whole name of a field first: a sign that is encoded in it does not end it.
    query = "&".join(f for f in address.query.split("&") if not is_private(f.partition("=")[0]))
    query = without_private("?" + query)[1:] if query else ""
    path = "/".join(map(without_private, address.path.split("/")))
    url = urlunsplit((address.scheme, where, path, query, ""))
    if holds_private(url):
        # The last look, at what is saved. Whatever the steps above missed goes with the whole query.
        url = urlunsplit((address.scheme, where, path, "", ""))
    return " ".join(title.split()), url, host, text.strip()


def save_page(page, project="default", apply=False, origin=None):
    """Preview a copied page, or save it with apply."""
    title, url, host, text = parsed(page, origin)
    content = "\n\n".join(p for p in (f"Web page: {title or host}", text) if p)
    # Before guard, which is slow on a long text that only looks like secrets.
    if len(f"{content}{url}".encode()) > store.NOTE_LIMIT:
        raise ValueError(LARGE)
    redacted = guard.find(f"{content}\n\nSource: {url}")
    if redacted:
        content, url = guard.redact(content), guard.redact(url)
    # Indented, a line of the page cannot pass for the address that ends the note. After redact, which changes spaces.
    content = re.sub(r"(^|[\n\v\f\r\x1c-\x1e\x85\u2028\u2029])(?=Source:)", r"\1  ", content) + f"\n\nSource: {url}"
    if len(content.encode()) > store.NOTE_LIMIT:
        raise ValueError(LARGE)
    if not apply:
        return dict(saved=False, redacted=redacted, text=content, note=NOTICE)
    saved = brain.save_approved(content, project, tags=["web"], source=f"web:{host}"[:200], from_others=True)
    return dict(saved, saved=saved["created"], redacted=redacted, **brain.digests.held_result(saved.get("held")))
