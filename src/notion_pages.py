"""Read chosen pages from Notion itself and save them as notes, as notion.py does with an export. Nothing is written there.

The token of the integration is asked for at each run, and only this process knows it.
"""
import contextlib
import http.client
import json
import re
import socket
import threading
import time
from collections import Counter
from urllib.parse import quote, unquote, urlsplit

import notion

# The version that the official reference named on 2027-01-02.
HOST, VERSION = "api.notion.com", "2026-12-01"
# One answer in bytes, one request in seconds and the whole run in seconds.
ANSWER_LIMIT, WAIT, TIME_LIMIT = 20_000_000, 30, 900
# What one run reads at most: pages in the list, chosen pages with those below them, blocks of a page, and blocks inside blocks.
LISTED, PAGES, BLOCKS, DEPTH = 1_000, 200, 5_000, 20
NEWEST = dict(filter=dict(property="object", value="page"), sort=dict(timestamp="last_edited_time", direction="descending"), page_size=100)
ODD = "Notion sent an answer that cannot be read."
LATE = f"Notion did not send everything within {TIME_LIMIT // 60} minutes. Choose fewer pages. Nothing was saved."


class Missing(ValueError):
    """The page is gone, or it is not shared with the integration. Notion does not say which."""


def connect():
    return http.client.HTTPSConnection(HOST, timeout=WAIT)


class Notion:
    """The three calls that read. An error that ends the run is a RuntimeError, and a ValueError is about one page.

    No error repeats what Notion or http.client said, because that could hold the token or words of others.
    """

    def __init__(self, token):
        # http.client would repeat a token with another character in its error.
        if not re.fullmatch(r"[A-Za-z0-9_-]{20,300}", token):
            raise ValueError("This is not a token of an integration.")
        self.headers = {"Authorization": f"Bearer {token}", "Notion-Version": VERSION, "Content-Type": "application/json"}
        self.end = time.monotonic() + TIME_LIMIT

    def left(self):
        left = self.end - time.monotonic()
        if left <= 0:
            raise RuntimeError(LATE)
        return left

    def once(self, method, path, body):
        """Return (status, Retry-After, data) of one request. http.client follows no redirect."""
        connection = connect()

        def stop():
            with contextlib.suppress(OSError):
                raw.shutdown(socket.SHUT_RDWR)

        try:
            connection.connect()
            raw = connection.sock
            # The limit of a connection starts again with each byte, so a slow server could hold this for ever.
            timer = threading.Timer(min(WAIT, self.left()), stop)
            timer.start()
            try:
                connection.request(method, path, body and json.dumps(body), self.headers)
                answer = connection.getresponse()
                return answer.status, answer.headers.get("Retry-After", ""), answer.read(ANSWER_LIMIT + 1)
            finally:
                timer.cancel()
        except (OSError, http.client.HTTPException):
            self.left()
            raise RuntimeError("Notion cannot be reached, or the connection broke. Nothing was saved.") from None
        finally:
            connection.close()

    def call(self, method, path, body=None):
        while True:
            status, later, data = self.once(method, path, body)
            if status not in (429, 529):
                break
            wait = max(1, int(later[:9])) if later[:9].isdecimal() else 1
            if wait >= self.left():
                raise RuntimeError(f"Notion limits requests. Try again in {wait} seconds. Nothing was saved.")
            time.sleep(wait)
        if status == 401:
            raise RuntimeError("Notion does not accept this token. Nothing was saved.")
        if status == 404:
            raise Missing("gone, or not shared with the integration")
        if status == 403:
            raise ValueError("Notion does not let the integration read this. It needs the capability Read content.")
        if status != 200:
            raise ValueError(f"Notion answered with the status {status}.")
        if len(data) > ANSWER_LIMIT:
            raise ValueError("Notion sent an answer that is too large.")
        try:
            found = json.loads(data)
        except (ValueError, RecursionError):
            raise ValueError(ODD) from None
        if not isinstance(found, dict):
            raise ValueError(ODD)
        return found

    def rows(self, method, path, most):
        """Return (all rows of a list, whether there are more than `most`). Each answer names where the next one starts."""
        rows, seen, cursor = [], set(), None
        while True:
            if method == "POST":
                found = self.call(method, path, {**NEWEST, **(dict(start_cursor=cursor) if cursor else {})})
            else:
                found = self.call(method, f"{path}?page_size=100" + (f"&start_cursor={quote(cursor, safe='')}" if cursor else ""))
            if not isinstance(found.get("results"), list):
                raise ValueError(ODD)
            rows += [r for r in found["results"] if isinstance(r, dict)]
            if not found.get("has_more") or len(rows) > most:
                return rows[:most], len(rows) > most
            cursor = found.get("next_cursor")
            if not isinstance(cursor, str) or cursor in seen:
                raise ValueError(ODD)
            seen.add(cursor)

    def search(self):
        # A POST by its form only: it sends what to look for and changes nothing.
        return self.rows("POST", "/v1/search", LISTED)

    def page(self, key):
        return self.call("GET", f"/v1/pages/{key}")

    def children(self, key):
        return self.rows("GET", f"/v1/blocks/{key}/children", BLOCKS)


def page_id(value):
    """Return an ID as an export writes it, or None. Notion takes both forms, with hyphens and without."""
    value = value.replace("-", "").lower() if isinstance(value, str) else ""
    return value if re.fullmatch("[0-9a-f]{32}", value) else None


# ---- what a page holds, as Markdown ----

# Notion gives files an address that lets anybody in for an hour. A person can also have pasted one.
SIGNED = re.compile(r"https?://[^\s()<>]*(?:X-Amz-|[?&]Signature=|[?&]sig=)[^\s()<>]*", re.IGNORECASE)
AT_NOTION = re.compile(r"(?:https?://(?:[\w-]+\.)?notion\.(?:so|com|site))?/[^?#]*?([0-9a-f]{32})(?:[?#].*)?", re.IGNORECASE)


def address(url):
    """Return the target of a link, with one form for a page of Notion, or nothing for a link that is none."""
    url = url if isinstance(url, str) else ""
    if page := AT_NOTION.fullmatch(url.replace("-", "") if url.startswith("/") else url):
        return f"https://www.notion.so/{page[1].lower()}"
    return re.sub(r"[\s()<>]", lambda m: quote(m[0], safe=""), url) if re.match(r"(?:https?://|mailto:)", url, re.IGNORECASE) else ""


def words(parts):
    """Return rich text as Markdown."""
    text = ""
    for part in parts or []:
        plain, look = part.get("plain_text") or "", part.get("annotations") or {}
        if part.get("type") == "equation":
            plain = f"${part['equation']['expression']}$"
        said = plain.strip()
        link = address(part.get("href"))
        if said:
            marked = said
            for name, mark in (("code", "`"), ("bold", "**"), ("italic", "*"), ("strikethrough", "~~")):
                marked = f"{mark}{marked}{mark}" if look.get(name) else marked
            marked = f"[{marked}]({link})" if link and link != said else marked
            plain = plain.replace(said, marked, 1)
        text += plain
    return text


def file_name(file):
    """Return only the name of a file, because its address is a secret for a time."""
    name = file.get("name") or ""
    if not name or "://" in name:
        with contextlib.suppress(ValueError):
            name = unquote(urlsplit(name or (file.get(file.get("type")) or {}).get("url") or "").path).rsplit("/", 1)[-1]
    return " ".join(name.split())[:200] or "no name"
