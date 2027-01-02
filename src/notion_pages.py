"""Read chosen pages from Notion itself and save them as notes, as notion.py does with an export. Nothing is written there.

The token of the integration is asked for at each run, and only this process knows it.
"""
import contextlib
import getpass
import http.client
import json
import re
import socket
import sys
import tempfile
import threading
import time
import warnings
from collections import Counter
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

import brain
import digest
import guard
import notion
import obsidian
import portability
import sources
import store
import sync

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
        if not key:
            raise ValueError(ODD)
        return self.rows("GET", f"/v1/blocks/{key}/children", BLOCKS)


def page_id(value):
    """Return an ID as an export writes it, or None. Notion takes both forms, with hyphens and without."""
    value = value.replace("-", "").lower() if isinstance(value, str) else ""
    return value if re.fullmatch("[0-9a-f]{32}", value) else None


# ---- what a page holds, as Markdown ----

# Notion gives files an address that lets anybody in for an hour. A person can also have pasted one, from any service.
SECRET = re.compile(r"[?&;#](?:x-(?:amz|goog)-[\w-]*|[\w-]*(?:signature|token)|sig|expires|key-pair-id|googleaccessid|awsaccesskeyid)=")
# secure.notion-static.com is in the samples of the reference, the others are in Notion's list of its domains or in use.
FILE_HOST = re.compile(r"secure\.notion-static\.com|notionusercontent\.com|prod-files-secure|//file\.notion\.(?:so|com)")
# An address ends only at a space, so that no bracket or comma hides the rest of it. Words before it stay.
RUN = re.compile(r"https?(?::|%)\S*|(?:(?!https?(?::|%))\S)+", re.IGNORECASE)
LEFT_OUT = "[address left out]"


def secret(url):
    """Tell whether an address lets somebody in, or leads to a file that Notion keeps. Encoded letters and capitals do not matter."""
    url = guard.seen(url)
    for _ in range(5):
        url = unquote(url)
    # Nobody encodes an address that often, and each round of a made-up one costs time.
    if unquote(url) != url:
        return True
    url = re.sub(r"\s", "", url).lower()
    return bool(SECRET.search(url) or FILE_HOST.search(url))


def without_secrets(text):
    return RUN.sub(lambda run: LEFT_OUT if secret(run[0]) else run[0], text)


def cleaned(parts):
    """Return the plain text of each piece of rich text. An address can be split over pieces with different marks."""
    texts = [p.get("plain_text") or "" for p in parts]
    bad = [run.span() for run in RUN.finditer("".join(texts)) if secret(run[0])]
    start = 0
    for number, text in enumerate(texts):
        for first, last in reversed(bad):
            low, high = max(first - start, 0), min(last - start, len(text))
            if low < high:
                texts[number] = texts[number][:low] + LEFT_OUT * (first >= start) + texts[number][high:]
        start += len(text)
    return texts


AT_NOTION = re.compile(r"(?:https?://(?:[\w-]+\.)?notion\.(?:so|com|site))?/[^?#]*?([0-9a-f]{32})(?:[?#].*)?", re.IGNORECASE)


def address(url):
    """Return the target of a link, with one form for a page of Notion, or nothing for a link that is none."""
    url = url if isinstance(url, str) else ""
    if secret(url):
        return ""
    if page := AT_NOTION.fullmatch(url.replace("-", "") if url.startswith("/") else url):
        return f"https://www.notion.so/{page[1].lower()}"
    return re.sub(r"[\s()<>]", lambda m: quote(m[0], safe=""), url) if re.match(r"(?:https?://|mailto:)", url, re.IGNORECASE) else ""


def words(parts):
    """Return rich text as Markdown."""
    text = ""
    for part, plain in zip(parts or [], cleaned(parts or [])):
        look = part.get("annotations") or {}
        if part.get("type") == "equation":
            plain = without_secrets(f"${part['equation']['expression']}$")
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
    return " ".join(without_secrets(name).split())[:200] or "no name"


HEADINGS = {f"heading_{n}": "#" * n for n in range(1, 5)}
LISTS = {"bulleted_list_item", "numbered_list_item", "to_do", "toggle"}
FILES = {"image", "video", "audio", "pdf", "file"}
# Only what is in them counts.
AROUND = {"column_list", "column", "synced_block", "tab"}
# An export leaves these out too.
NOTHING = {"table_of_contents", "breadcrumb"}


def indented(text, start="    "):
    return "\n".join((start + line).rstrip() for line in text.split("\n"))


class Page:
    """The text of one page, the pages right below it, and how many blocks of each kind were left out."""

    def __init__(self, api):
        self.api, self.below, self.left_out, self.count = api, [], Counter(), 0

    def inside(self, key, depth=0):
        rows, more = self.api.children(page_id(key))
        self.count += len(rows)
        if more or self.count > BLOCKS:
            raise ValueError(f"more than {BLOCKS:,} blocks")
        text, before, number = "", None, 0
        for block in rows:
            kind = block.get("type") or ""
            data = block.get(kind) if isinstance(block.get(kind), dict) else {}
            number = (number + 1 if before == kind else data.get("list_start_index") or 1) if kind == "numbered_list_item" else 0
            part = "" if block.get("in_trash") or kind in NOTHING else self.block(kind, data, block, number, depth)
            if part:
                text += ("\n" if before in LISTS and kind in LISTS else "\n\n") * bool(text) + part
                before = kind
        return text

    def missed(self, kind):
        kind = re.sub("[^a-z0-9_]", "", kind)[:40] or "unknown"
        self.left_out[kind] += 1
        return f"[Left out: a block of the type {kind}]"

    def block(self, kind, data, block, number, depth):
        said, key = words(data.get("rich_text")), block.get("id")
        if kind in ("child_page", "child_database"):
            # Its own page. The rows of a database are pages too, and can be chosen like any other.
            if not (page := page_id(key)):
                return self.missed(kind)
            self.below += [page] * (kind == "child_page")
            self.left_out[kind] += kind == "child_database"
            return f"[{' '.join(without_secrets(data.get('title') or 'Untitled').split())}](https://www.notion.so/{page})"
        if kind == "link_to_page":
            page = page_id(data.get(data.get("type")))
            return f"[Page](https://www.notion.so/{page})" if page and data["type"] != "comment_id" else self.missed(kind)
        if kind in FILES:
            return f"[{kind}: {file_name(data)}] {words(data.get('caption'))}".strip()
        if kind in ("bookmark", "embed", "link_preview"):
            link = address(data.get("url"))
            return f"[{words(data.get('caption')) or link}]({link})" if link else self.missed(kind)
        if kind == "code":
            plain = "".join(cleaned(data.get("rich_text") or []))
            fence = "`" * max([3, *(len(run) + 1 for run in re.findall("`+", plain))])
            return f"{fence}{data.get('language') or ''}\n{plain}\n{fence}"
        if kind == "equation":
            return f"$$\n{data['expression']}\n$$"
        if kind == "divider":
            return "---"
        if kind == "table":
            rows, more = self.api.children(page_id(key))
            self.count += len(rows)
            cells = [[words(cell) for cell in r["table_row"]["cells"]] for r in rows if r.get("type") == "table_row"]
            return self.missed("table") if more or not cells else "\n".join(notion.grid(cells))
        if kind not in {"paragraph", "quote", "callout", *HEADINGS, *LISTS, *AROUND}:
            return self.missed(kind)
        below = ""
        if block.get("has_children"):
            try:
                below = self.inside(key, depth + 1) if depth < DEPTH else self.missed("nested")
            except Missing:
                # A copy of a block of a page that is not shared.
                below = self.missed(kind)
        return self.framed(kind, data, said, below, number)

    def framed(self, kind, data, said, below, number):
        if kind in AROUND:
            return below
        if kind in HEADINGS:
            return f"{HEADINGS[kind]} {' '.join(said.split())}" + f"\n\n{below}" * bool(below)
        if kind == "quote":
            return indented(said + f"\n\n{below}" * bool(below), "> ")
        if kind == "callout":
            icon = (data.get("icon") or {}).get("emoji") or ""
            return f"<aside>\n{f'{icon} {said}'.strip()}" + f"\n\n{below}" * bool(below) + "\n</aside>"
        if kind == "paragraph":
            return said + ("\n\n" * bool(said) + indented(below)) * bool(below)
        mark = f"{number}." if kind == "numbered_list_item" else "-" if kind != "to_do" else "- [x]" if data.get("checked") else "- [ ]"
        return f"{mark} {indented(said).strip()}" + f"\n{indented(below)}" * bool(below)


def value(data):
    """Return one field of a page as text, or nothing for one that has none."""
    kind = data.get("type") or ""
    found = data.get(kind)
    if found in (None, "", [], {}):
        return ""
    if kind == "rich_text":
        return words(found)
    if kind in ("select", "status", "created_by", "last_edited_by"):
        return found.get("name") or ""
    if kind in ("multi_select", "people"):
        return ", ".join(f.get("name") or "" for f in found)
    if kind == "files":
        return ", ".join(map(file_name, found))
    if kind == "date":
        return " → ".join(filter(None, (found.get("start"), found.get("end"))))
    if kind in ("checkbox", "boolean"):
        return "Yes" if found else "No"
    if kind == "relation":
        return " ".join(f"https://www.notion.so/{page}" for f in found if (page := page_id(f.get("id"))))
    if kind == "unique_id":
        return "-".join(str(p) for p in (found.get("prefix"), found.get("number")) if p is not None)
    if kind in ("formula", "rollup"):
        return value(found)
    if kind == "array":
        return ", ".join(filter(None, map(value, found)))
    return str(found) if isinstance(found, (str, int, float)) else ""


def title_of(page):
    fields = (page.get("properties") or {}).values()
    title = next(("".join(cleaned(f.get("title") or [])) for f in fields if f.get("type") == "title"), "")
    return " ".join(title.encode("utf-8", "replace").decode().split()) or "Untitled"


def page_text(page, body):
    """Put the title and the fields where an export has them, so that obsidian.py finds the tags."""
    fields = [f"{' '.join(name.replace(':', ' ').split())}: {' '.join(said.split())}" for name, f in page["properties"].items()
              if f.get("type") != "title" and (said := value(f))]
    text = "\n\n".join(filter(None, [f"# {title_of(page)}", "\n".join(fields), body]))
    # Names of fields and choices are plain text that nothing above looked at.
    return without_secrets(text).encode("utf-8", "replace").decode()


def read(api, chosen, with_children):
    """Return {ID: (title, text)} of the pages, what the report says about the rest, the refused ones and the IDs of those read only in part."""
    partial = set()
    pages, left_out, missing, refused, queue = {}, Counter(), [], [], list(chosen)
    # Grows while it runs. A page can lie below two chosen ones.
    for key in queue:
        if len(pages) == PAGES:
            break
        try:
            found = api.page(key)
            if found.get("in_trash") or found.get("is_archived"):
                raise Missing("in the trash of Notion")
        except Missing as error:
            missing.append(dict(page=key, reason=str(error)))
            continue
        except ValueError as error:
            refused.append(dict(path=key, reason=str(error)))
            continue
        page = Page(api)
        try:
            pages[key] = title_of(found), page_text(found, page.inside(key))
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
            refused.append(dict(path=key, reason=str(error) if type(error) in (ValueError, Missing) else ODD))
            continue
        # Notion sends only the first entries of a long relation.
        if cut := sum(bool(f.get("has_more")) for f in found["properties"].values()):
            page.left_out["field"] = cut
        left_out += page.left_out
        if page.left_out.total():
            partial.add(key)
        if with_children:
            queue += [p for p in dict.fromkeys(page.below) if p not in queue]
    unread = len(queue) - len(pages) - len(missing) - len(refused)
    return pages, dict(missing=missing, left_out=dict(left_out), **(dict(over_the_limit=unread) if unread else {})), refused, partial


# ---- the notes ----

CHANGED = ("The page has another text, and the note was or may have been edited or approved here, or it is no longer in use. "
           "Nothing is overwritten.")


PARTS = "The page has parts that could not be read; the note stays as it is."


def untouched(row):
    """Tell whether surely nobody changed the text here. Without a checksum nobody knows: a history is cut, and a backup may have none.

    An edit that was taken back, and an undo, count as edits too, as far as the history reaches.
    """
    known = row.get("source_checksum")
    same = known and all(sync.checksum(v["text"]) == known for v in portability.states(row) if v.get("source_checksum") == known)
    undone = any(h["action"] == "undo" for h in row["history"])
    return bool(same and not undone and not sync.trusted(row) and row["status"] != "deprecated" and not row.get("deleted_at"))


def renew(revised, apply):
    """Bring the new text of a page to its note, by the rule of sync.py. Return {ID: the note}."""
    rules, done = sources.rules(), {}

    def change(snapshot):
        changed = {}
        for key, (_, text, _) in revised.items():
            row = snapshot.entries.get(key)
            if key not in done and row and row["text"] != text and untouched(row) and all(
                    sources.allowed("import", p, rules) for p in brain.projects_of(row)):
                changed[key] = store.admit(store.revise(row, "update", text=text, source_checksum=sync.checksum(text)), row, snapshot, store.OTHERS)
        batch = portability.first_batch(changed) if apply else changed
        return batch, batch if apply else {}

    if not apply:
        return change(store.load())[0]
    while batch := store.mutate(change, "Sync notes", writer=store.OTHERS):
        done.update(batch)
    return done


def ids(values):
    found = [page_id(v) for v in values]
    # The value is not repeated: somebody may have pasted the token here.
    if None in found:
        raise ValueError("A page ID has 32 characters, 0 to 9 and a to f, with or without hyphens. Nothing was read.")
    if len(set(found)) > PAGES:
        raise ValueError(f"Choose up to {PAGES} pages at a time.")
    return list(dict.fromkeys(found))


def tell(text):
    print(text, file=sys.stderr, flush=True)


def ask(question):
    """Ask on standard error, so that standard output holds only the report."""
    print(question, end="", file=sys.stderr, flush=True)
    try:
        return input().strip()
    except EOFError:
        return ""


def token():
    with warnings.catch_warnings():
        # Without a terminal that can hide it, getpass would show what is typed.
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass("Token of the integration (not shown, not saved): ").strip()
        except (EOFError, getpass.GetPassWarning):
            raise ValueError("This terminal cannot hide the token, so it was not asked for.") from None


def shown(title):
    """Return a title for the terminal. An order must not hide behind a letter that nobody sees, so each form is looked at."""
    forms = [title, guard.seen(title), "".join(c for c in title if c.isprintable()), "".join(c if c.isprintable() else " " for c in title)]
    return digest.NOT_SHOWN if any(map(digest.waits, forms)) else "[name withheld]" if any(map(guard.find, forms)) else forms[-1]


def listing(api):
    """Show the pages that the integration may see. Others wrote the titles."""
    rows, more = api.search()
    for row in rows:
        if key := page_id(row.get("id")):
            edited = re.sub("[^0-9T:-]", "", str(row.get("last_edited_time")))[:16]
            tell(f"{key}  {edited:16}  {shown(title_of(row))[:80]}")
    tell(f"{len(rows)} pages{', the newest ones. Name an older one with --page' if more else ''}.")


def saved(folder, apply, refused, about, partial, **options):
    """Preview or save the pages in the folder. A page whose note has another text brings that to the note, if nobody changed it here.

    partial: IDs of pages with parts that were not read. Their text would take words out of a note, so they renew none.
    """
    revised = {}
    before = obsidian.import_vault(folder, notion=True, refused_before=refused, revised=revised, **options)
    kept = {key: revised.pop(key)[0] for key, (_, _, source) in [*revised.items()] if source.removeprefix(obsidian.NOTION) in partial}
    new = renew(revised, apply)
    report = obsidian.import_vault(folder, notion=True, refused_before=refused, apply=True, **options) if apply else before
    updated, changed = ([name for key, (name, *_) in revised.items() if (key in new) == there] for there in (True, False))
    for name in updated:
        # The second look finds the new text in the note.
        if apply and name in report["unchanged"]:
            report["unchanged"].remove(name)
    held = [name for key, (name, *_) in revised.items() if digest.is_held(new.get(key) or {})]
    report.pop("missing"), report.pop("changed_reason", None)
    summary = ", ".join(f"{len(found)} {word}" for found, word in (
        (report["new"], "new"), (updated, "updated"), (report["unchanged"], "unchanged"), (changed, "changed here and left alone"), (kept, "not read whole, their notes stay as they are"),
        (about["missing"], "gone or not shared, their notes stay"), (report["refused"], "refused"), (report["skipped"], "skipped"),
        (report.get("deleted_before", ()), "deleted for good before and left out (--include-deleted saves them)")) if found or word == "new")
    return dict(report, updated=updated, changed=changed, **(dict(changed_reason=CHANGED) if changed else {}),
                **(dict(not_read_whole=[*kept.values()], not_read_whole_reason=PARTS) if kept else {}), **about, summary=summary,
                **(dict(held=[*report.get("held", ()), *held]) if held or report.get("held") else {}),
                status="done" if apply else "preview, nothing was saved", note=store.FROM_OTHERS)


def notion_pages(pages=None, with_children=False, project="default", include_deleted=False, show=tell):
    """Ask for the token, let the person choose pages, show what would be saved and save it after a yes."""
    # An AI client can run a command, but it has no terminal. The token and the yes come from a person.
    if not sys.stdin.isatty():
        raise ValueError("Run this at a terminal yourself. It asks for a token and for a yes.")
    chosen = ids(pages or [])
    api = Notion(token())
    if not chosen:
        listing(api)
        chosen = ids(re.split(r"[\s,]+", given) if (given := ask("IDs of the pages to read, with spaces between them: ")) else [])
        # The time to choose does not count.
        api.end = time.monotonic() + TIME_LIMIT
    if not chosen:
        return dict(status="nothing was chosen, nothing was saved")
    found, about, refused, partial = read(api, chosen, with_children)
    del api
    with tempfile.TemporaryDirectory() as folder:
        for key, (title, text) in found.items():
            # A cut could leave the half of a secret.
            # The report shows this name, so it is looked at whole and as it came.
            name = "" if shown(title).startswith("[") and shown(title) != title else re.sub(r"[/\\:]", " ", shown(title))[:50].strip(" .")
            Path(folder, f"{name} {key}.md".strip()).write_text(text, encoding="utf-8")
        options = dict(project=project, include_deleted=include_deleted)
        preview = saved(folder, False, refused, about, partial, **options)
        show(preview)
        if not preview["new"] and not preview["updated"]:
            return preview
        if ask("Save this? [y/N] ").lower() != "y":
            return dict(status="nothing was saved")
        return saved(folder, True, refused, about, partial, **options)
