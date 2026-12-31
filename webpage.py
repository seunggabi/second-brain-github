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
# Fields of an address that often sign the reader in. Their values have no form that guard.py could know. docs/cli.md lists them.
PRIVATE = frozenset("""access_token api_key apikey auth auth_token authorization client_secret code id_token jsessionid jwt key otp passwd password
    phpsessid pwd refresh_token secret session session_id sessionid sid sig signature ticket token x_amz_credential x_amz_security_token
    x_amz_signature x_goog_credential x_goog_signature""".split())
UNCLEAR = "This address can be read in two ways, or holds a name or password, so nothing was taken."
HELP = "This is not a copied page. Select text on a page, click the bookmark and try again."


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
    # A browser and urlsplit can read these as two different sites. location.href has none of them, except a name before @.
    if "\\" in url or " " in url or not url.isprintable():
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
    query = "&".join(f for f in address.query.split("&") if unquote(f.split("=")[0]).lower().replace("-", "_") not in PRIVATE)
    return " ".join(title.split()), urlunsplit((address.scheme, where, address.path, query, "")), host, text.strip()


def save_page(page, project="default", apply=False, origin=None):
    """Preview a copied page, or save it with apply."""
    title, url, host, text = parsed(page, origin)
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
