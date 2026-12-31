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
# Names of query fields that often sign the reader in. Their values have no form that guard.py could know.
PRIVATE = re.compile(r"(?i)token|secret|passw|pwd|auth(?!or)|credential|signature|sess(?:ion|id)|jwt|ticket|key$|^(?:sig|sid|code|otp)$")
HELP = "This is not a copied page. Select text on a page, click the bookmark and try again."


def parsed(page):
    if len(page) > INPUT_LIMIT:
        raise ValueError("This is too large. Select a shorter part of the page.")
    try:
        data = json.loads(page)
        title, url, text = data["title"], data["url"], data["text"]
        if not all(isinstance(v, str) for v in (title, url, text)):
            raise ValueError
        address = urlsplit(url)
        host = address.hostname
        # A port that is no number fails only when it is read.
        where = f"{host}:{address.port}" if address.port else host
    except (ValueError, KeyError, TypeError, RecursionError):
        raise ValueError(HELP) from None
    if address.scheme not in ("http", "https") or not host:
        raise ValueError("Only pages with an http or https address can be saved.")
    # A name and password in the address, private fields, and the part after #, which can hold an access token, are left out.
    query = "&".join(f for f in address.query.split("&") if not PRIVATE.search(unquote(f.split("=")[0])))
    return " ".join(title.split()), urlunsplit((address.scheme, where, address.path, query, "")), host, text.strip()


def save_page(page, project="default", apply=False):
    """Preview a copied page, or save it with apply."""
    title, url, host, text = parsed(page)
    content = "\n\n".join(p for p in (f"Web page: {title or host}", text) if p)
    redacted = guard.find(f"{content}\n\nSource: {url}")
    if redacted:
        content, url = guard.redact(content), guard.redact(url)
    # Indented, a line of the page cannot pass for the address that ends the note. After redact, which changes spaces.
    content = re.sub(r"(?m)^(?=Source:)", "  ", content) + f"\n\nSource: {url}"
    if len(content.encode()) > store.NOTE_LIMIT:
        raise ValueError("This is over 100 KB, the limit of one note. Select a shorter part of the page.")
    if not apply:
        return dict(saved=False, redacted=redacted, text=content, note=NOTICE)
    saved = brain.save_approved(content, project, tags=["web"], source=f"web:{host}"[:200], from_others=True)
    return dict(saved, saved=saved["created"], redacted=redacted, **brain.digests.held_result(saved.get("held")))
