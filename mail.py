"""Save chosen mail from exported .eml and .mbox files as notes, one for each thread. Reads the files offline.

One note for a thread and not for a message: without the quoted history, an answer such as "Yes, Tuesday" says nothing
on its own. A later export adds the messages that are new to the note, and a message is known by its Message-ID.
"""
import email
import email.errors
import email.header
import email.parser
import email.utils
import os
import re
from collections import Counter
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

import brain
import guard
import obsidian
import portability
import privacy
import sources
import store
import sync

NOTICE = "Others wrote this text. Automatic recall will leave the notes out, and search will mark them."
CHOOSE = "Choose messages with --from, --subject, --label, --since or --until. Nothing is chosen without one of them."
CHANGED_HERE = "The note was changed here, so the new messages are not added to it."
# One line, the headers and one message. A mailbox of any size is read in pieces of these sizes.
LINE_LIMIT, HEAD_LIMIT, MESSAGE_LIMIT, HTML_LIMIT = 65_536, 262_144, 50_000_000, 1_000_000
MOST, SHOWN, EXCERPT = 200, 20, 200
# Text inside a message can hold a line that starts with "From ", so the time and the year of a real one are needed too.
SEPARATOR = re.compile(rb"From .*\d\d:\d\d.*\b\d{4}\s*$")
# These would come back from the bin. In an export by Google the names have the language of the account.
UNWANTED = {"spam", "trash", "스팸", "스팸함", "휴지통"}
# A message in a note starts with this line: the time, the sender and a short form of its Message-ID.
HEAD = re.compile(r"^(?P<at>\d{4}-\d\d-\d\d \d\d:\d\d [+-]\d{4}|No date) .* \[(?P<key>[a-p]{16})\]:$", re.MULTILINE)
# privacy.py looks for fewer forms, because there a wrong find is noise. Here it only hides a number.
PHONE = re.compile(r"(?<![\w.-])(?:\+\d{1,3}[ .-]?)?(?:\(?\d{2,4}\)[ .-]?|\d{2,4}[ .-])\d{3,4}[ .-]\d{4}(?![\w-])")

FORWARDED = re.compile(r"\s*(?:fwd?|wg|tr|전달)\s*:", re.IGNORECASE)
REPLY = re.compile(r"(?:\s*(?:re|aw|sv|회신|답장)\s*(?:\[\d+\])?\s*:)+\s*", re.IGNORECASE)
# With the start of the line first, because it can be wrapped before the address.
WROTE = [re.compile(start + r".*(?:wrote|schrieb|écrit|escribió|escreveu|ha scritto|작성|썼습니다)\s*:")
         for start in (r"(?:(?:On|Am|Le|El|Il|Em)\s|\d{4}\s?[년./-])", ".*@")]
ORIGINAL = re.compile(r"-{2,}\s*(?:original message|원본 메일|원본 메시지|ursprüngliche nachricht|message d'origine|mensaje original)\s*-{2,}",
                      re.IGNORECASE)
# Outlook quotes without a mark, below a copy of the headers.
OLD_FROM = re.compile(r"\*?(?:from|보낸 ?사람|von|de)\s*:", re.IGNORECASE)
OLD_SENT = re.compile(r"\*?(?:sent|date|보낸 ?날짜|날짜|gesendet|envoyé|enviado)\s*:", re.IGNORECASE)
SENT_FROM = re.compile(r"(?:sent from my .{1,40}|get outlook for .{1,20}|sent from (?:mail|outlook) for .{1,20}|나의 .{1,20}에서 보냄|.{1,20}에서 보냄)",
                       re.IGNORECASE)
SIGNATURE_LINES = 10

BLOCKS = {"address", "article", "blockquote", "br", "center", "div", "dl", "dt", "dd", "footer", "h1", "h2", "h3", "h4", "h5", "h6",
          "header", "hr", "li", "ol", "p", "pre", "section", "table", "tr", "ul"}
# These have no end tag, so hiding one would hide the rest of the message.
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
UNSEEN = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?![.\d])", re.IGNORECASE)


# ---- words of a message ----

def decode(raw, charset):
    """Read bytes in the named charset, or in the one that fits when the name is missing or wrong."""
    # Korean programs name the smaller set and write characters of the larger one.
    named = {"euc-kr": "cp949", "ks_c_5601-1987": "cp949"}.get(str(charset or "").lower(), charset)
    for name in (named, "utf-8", "cp949"):
        try:
            return raw.decode(str(name))
        except (LookupError, ValueError):
            pass
    return raw.decode("utf-8", "replace")


def one_line(value):
    """Return the value of a header as one line of text."""
    try:
        parts = email.header.decode_header(value)
    except (email.errors.HeaderParseError, ValueError, LookupError):
        parts = [(str(value), None)]
    text = "".join(decode(part, charset) if isinstance(part, bytes) else part for part, charset in parts)
    return " ".join(text.encode("utf-8", "replace").decode().split())


class Words(HTMLParser):
    """Turn HTML into lines of text. Nothing is loaded, addresses of links are dropped, and quoted mail gets a >."""

    def __init__(self):
        super().__init__()
        self.lines, self.line, self.hidden, self.depth, self.quotes = [], "", "", 0, []

    def end_line(self):
        self.lines.append(("> " if any(self.quotes) else "") + " ".join(self.line.split()))
        self.line = ""

    def handle_starttag(self, tag, attrs):
        if self.hidden:
            self.depth += tag == self.hidden
            return
        given = {k: v or "" for k, v in attrs}
        # Text that a mail program does not show can be meant for an AI.
        if tag in ("script", "style", "title", "template") or tag not in VOID and ("hidden" in given or UNSEEN.search(given.get("style", ""))):
            self.hidden, self.depth = tag, 1
            return
        if tag in BLOCKS:
            self.end_line()
        elif tag in ("td", "th"):
            self.line += " "
        if tag == "li":
            self.line = "- "
        elif tag == "blockquote":
            self.quotes.append(given.get("type") == "cite" or "quote" in given.get("class", ""))

    def handle_endtag(self, tag):
        if self.hidden:
            self.depth -= tag == self.hidden
            if not self.depth:
                self.hidden = ""
            return
        if tag in BLOCKS:
            self.end_line()
        if tag == "blockquote" and self.quotes:
            self.quotes.pop()

    def handle_data(self, data):
        if not self.hidden:
            self.line += data


def from_html(text):
    if len(text) > HTML_LIMIT:
        raise ValueError("the HTML of a message is over 1 MB")
    parser = Words()
    parser.feed(text)
    parser.close()
    parser.end_line()
    return "\n".join(parser.lines)


def body(part):
    """Return (text, whether it was plain text, number of attachments). An attached message is an attachment too."""
    kind = part.get_content_type()
    if part.get_content_disposition() == "attachment" or part.get_filename() or kind == "message/rfc822":
        return "", False, 1
    if part.is_multipart():
        found = []
        for p in part.get_payload():
            # HTML next to plain text is not used, so its size does not matter.
            if kind != "multipart/alternative" or p.get_content_type() != "text/html" or not any(plain and t.strip() for t, plain, _ in found):
                found.append(body(p))
        attached = sum(n for _, _, n in found)
        if kind == "multipart/alternative":
            text, plain = next(((t, True) for t, plain, _ in found if plain and t.strip()),
                               next(((t, False) for t, _, _ in found if t.strip()), ("", False)))
            return text, plain, attached
        return "\n\n".join(t for t, _, _ in found if t.strip()), any(p for _, p, _ in found), attached
    # Without its boundary, the parts of a broken message cannot be told apart.
    kind = "text/plain" if kind.startswith("multipart/") else kind
    if kind not in ("text/plain", "text/html"):
        return "", False, 1
    text = decode(part.get_payload(decode=True) or b"", part.get_content_charset())
    return (from_html(text), False, 0) if kind == "text/html" else (text, True, 0)


def old_headers(lines):
    """Tell whether these lines start the copy of an earlier message."""
    first = lines[0].strip()
    return bool(ORIGINAL.fullmatch(first) or OLD_FROM.match(first) and any(OLD_SENT.match(n.strip()) for n in lines[1:4]))


def own_words(text, forwarded=False):
    """Drop quoted history and the signature. The sender of a forwarded message means the text below."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if forwarded:
        return "\n".join(re.sub(r"^(?:> ?)+", "", n) for n in lines).strip()
    kept, signature = [], False
    for number, line in enumerate(lines):
        if line.lstrip().startswith(">"):
            signature = False
            while kept and not kept[-1].strip():
                kept.pop()
            # The line above a quote says who wrote it, and mail programs wrap it.
            count = next((n for pattern in WROTE for n in range(1, min(4, len(kept)) + 1)
                          if pattern.fullmatch(" ".join(k.strip() for k in kept[-n:]))), 0)
            del kept[len(kept) - count:]
        elif signature:
            continue
        # Without the space that belongs to it, the mark could also part two sections.
        elif line == "-- " or line.strip() == "--" and len(lines) - number - 1 <= SIGNATURE_LINES:
            signature = True
        elif old_headers(lines[number:number + 4]):
            break
        else:
            kept.append(line.rstrip())
    while kept and (not kept[-1].strip("_- ") or SENT_FROM.fullmatch(kept[-1].strip())):
        kept.pop()
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()


def mask(text):
    """Return the text without secrets, mail addresses and phone numbers, and the kinds that were found."""
    kinds = privacy.kinds(text)
    # redact also removes the empty lines between paragraphs.
    text = guard.redact(text) if guard.find(text) else text
    for name, pattern in (*privacy.EXTRA.items(), ("phone number", PHONE)):
        text, count = pattern.subn(f"[{name}]", text)
        if count and name not in kinds:
            kinds.append(name)
    return text, kinds


# ---- messages in files ----

def in_mailbox(file):
    """Yield (start, end, headers) of each message of an mbox without holding more than the headers of one."""
    start, at, head, size, reading, blank = None, 0, [], 0, False, True
    while line := file.readline(LINE_LIMIT):
        empty = line in (b"\n", b"\r\n")
        if blank and line.startswith(b"From ") and SEPARATOR.match(line):
            if start is not None:
                yield start, at, b"".join(head)
            start, head, size, reading = at + len(line), [], 0, True
        elif reading and empty:
            reading = False
        elif reading and size < HEAD_LIMIT:
            head.append(line)
            size += len(line)
        blank = empty
        at += len(line)
    if start is not None:
        yield start, at, b"".join(head)


def mail_files(paths):
    """Return the files to read. In a folder, those are the ones that mail programs write."""
    found = []
    for path in map(Path, paths):
        if path.is_dir():
            found += sorted(p for p in path.iterdir() if p.is_file() and not p.is_symlink()
                            and (p.suffix.lower() in (".eml", ".mbox") or p.name == "mbox"))
        elif path.is_file():
            found.append(path)
        else:
            raise ValueError("A chosen file does not exist.")
    if not found:
        raise ValueError("There is no .eml or .mbox file.")
    return found


def sent(message):
    """Return the time in the Date header on the clock of this computer, or None."""
    try:
        at = email.utils.parsedate_to_datetime(str(message.get("Date")))
        return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone()
    except (ValueError, TypeError, OverflowError, IndexError):
        return None


def references(message):
    """Return the IDs of earlier messages in the thread, the first one first."""
    return [i for name in ("References", "In-Reply-To") for i in re.findall(r"<[^<>\s]+>", str(message.get(name) or ""))]


def listed(paths):
    """Return every message once, with what the filters need, and the files that cannot be read."""
    found, refused, repeated = {}, [], 0
    for path in mail_files(paths):
        try:
            with open(path, "rb") as file:
                mailbox = file.read(5) == b"From "
                file.seek(0)
                if mailbox:
                    rows = in_mailbox(file)
                else:
                    head = re.split(rb"\r?\n\r?\n", file.read(HEAD_LIMIT), maxsplit=1)[0]
                    rows = [(0, os.fstat(file.fileno()).st_size, head)]
                count = 0
                for start, end, head in rows:
                    message = email.parser.BytesHeaderParser().parsebytes(head)
                    if not any(message.get(n) for n in ("From", "Date", "Subject", "Message-ID")):
                        continue
                    count += 1
                    sender = message.get("From") or ""
                    # Decoded names can hold a comma, so they are decoded last. Bytes without a charset come as a Header.
                    name, address = email.utils.parseaddr(sender if isinstance(sender, str) else one_line(sender))
                    # shortcut: without a Message-ID, two messages of one sender in one second with one subject count as one.
                    key = " ".join(str(message.get("Message-ID") or "").split()) or "\0".join(str(message.get(n)) for n in ("Date", "From", "Subject"))
                    if key in found:
                        repeated += 1
                        continue
                    before = references(message)
                    found[key] = dict(key=key, path=path, start=start, end=end, at=sent(message), name=one_line(name), address=address,
                                      subject=one_line(message.get("Subject") or ""), before=before[0] if before else "",
                                      labels=[n.strip() for n in one_line(message.get("X-Gmail-Labels") or "").split(",") if n.strip()])
                if not count:
                    raise ValueError("no mail message")
        except (OSError, ValueError) as error:
            refused.append(dict(mail=obsidian.shown(path.name), reason=str(error) if type(error) is ValueError else "cannot be read"))
    return found, refused, repeated


def root(key, found):
    """Return the first message of a thread. Some programs name only the message before, so go back step by step."""
    seen = {key}
    while (before := found[key]["before"] if key in found else "") and before not in seen:
        seen.add(before)
        key = before
    # Two messages that answer each other have no first one.
    return min(seen) if before else key


def chooser(senders, subjects, labels, since, until):
    """Return the test for a message. Values of one option are alternatives, and every option given must fit."""
    since, until = brain.day(since, "since"), brain.day(until, "until")
    senders, subjects, labels = ([" ".join(v.casefold().split()) for v in values or []] for values in (senders, subjects, labels))
    if not all([*senders, *subjects, *labels]):
        raise ValueError("A filter cannot be empty.")

    def fits(row):
        who, subject, own = f"{row['name']} <{row['address']}>".casefold(), row["subject"].casefold(), {n.casefold() for n in row["labels"]}
        on = row["at"].date().isoformat() if row["at"] else ""
        return ((not senders or any(s in who for s in senders))
                and (not subjects or any(all(w in subject for w in s.split()) for s in subjects))
                and (own & set(labels) if labels else not own & UNWANTED)
                and (not since or on >= since) and (not until or "" < on <= until))
    return fits if any((senders, subjects, labels, since, until)) else None


# ---- notes ----

def sender_name(row):
    name, kinds = mask(row["name"])
    domain = row["address"].rpartition("@")[2]
    return name if name and not kinds else f"Someone at {domain}" if domain and not guard.find(domain) else "Someone"


def message_text(row):
    """Read one message. Return (its own words, number of attachments)."""
    if row["end"] - row["start"] > MESSAGE_LIMIT:
        raise ValueError("a message is over 50 MB")
    with open(row["path"], "rb") as file:
        file.seek(row["start"])
        raw = file.read(row["end"] - row["start"])
    # In a mailbox a line of the text that starts with "From " has a mark, which would pass for a quote.
    message = email.message_from_bytes(re.sub(rb"(?m)^>(>*From )", rb"\1", raw))
    text, _, attached = body(message)
    return own_words(text, bool(FORWARDED.match(row["subject"]))), attached


def thread_note(key, rows):
    """Return what one thread adds: its blocks by message, and what the preview says."""
    rows = sorted(rows, key=lambda r: (r["at"] is not None, r["at"] or 0, r["key"]))
    blocks, kinds, attached, empty = {}, [], 0, 0
    title, found = mask(REPLY.sub("", rows[0]["subject"], count=1) or "no subject")
    kinds += found
    for row in rows:
        text, count = message_text(row)
        attached += count
        if not text:
            empty += 1
            continue
        text, found = mask(text)
        kinds += found
        # Indented, a line of the text cannot pass for the start of another message.
        text = HEAD.sub(lambda m: "  " + m[0], text)
        short = sync.checksum(row["key"])[:16]
        at = row["at"].strftime("%Y-%m-%d %H:%M %z") if row["at"] else "No date"
        blocks[short] = f"{at} {sender_name(row)} [{short}]:\n{text}"
    last = rows[-1]["at"]
    about = dict(subject=title, senders=list(dict.fromkeys(map(sender_name, rows))), messages=len(blocks),
                 first=rows[0]["at"].date().isoformat() if rows[0]["at"] else "", last=last.date().isoformat() if last else "",
                 attachments_left_out=attached, without_own_text=empty, masked=list(dict.fromkeys(kinds)))
    return dict(id=key, title=f"Mail: {title}", blocks=blocks, last=last, about=about)


def joined(note, text=""):
    """Add the messages that the text of the note does not have yet, in the order of their times."""
    starts = list(HEAD.finditer(text))
    ends = [*(m.start() for m in starts[1:]), len(text)]
    old = {m["key"]: text[m.start():end].strip() for m, end in zip(starts, ends)}
    if not set(note["blocks"]) - set(old):
        return text
    # What is there stays as it was saved, so a repeated message changes nothing.
    blocks = {**note["blocks"], **old}

    def at(key):
        try:
            return datetime.strptime(HEAD.match(blocks[key])["at"], "%Y-%m-%d %H:%M %z").timestamp()
        except ValueError:
            return 0
    # A stable sort: messages of one minute stay in the order of their seconds.
    order = sorted([*old, *(k for k in note["blocks"] if k not in old)], key=at)
    return "\n\n".join([text[:starts[0].start()].strip() if starts else note["title"], *(blocks[k] for k in order)])


def overview(found, refused):
    """Say what the files hold, to choose from."""
    labels, senders = Counter(n for r in found.values() for n in r["labels"]), Counter(map(sender_name, found.values()))
    days = sorted(r["at"].date().isoformat() for r in found.values() if r["at"])
    return dict(messages=len(found), first=days[0] if days else "", last=days[-1] if days else "",
                senders=[dict(name=n, messages=c) for n, c in senders.most_common(SHOWN)],
                labels=[dict(name=mask(n)[0], messages=c) for n, c in labels.most_common(SHOWN)], refused=refused, status=CHOOSE)


def save_mail(paths, senders=None, subjects=None, labels=None, since="", until="", limit=20, project="default", apply=False):
    """Preview the threads with the chosen messages, or save them with apply. Only messages that fit every filter are used."""
    project = store.composed(project.strip())
    if not project:
        raise ValueError("Enter a project.")
    if not 1 <= limit <= MOST:
        raise ValueError(f"limit must be between 1 and {MOST}.")
    fits = chooser(senders, subjects, labels, since, until)
    if apply and not fits:
        raise ValueError(CHOOSE)
    found, refused, repeated = listed(paths)
    if not fits:
        return overview(found, refused)
    threads = {}
    for key, row in found.items():
        if fits(row):
            threads.setdefault(root(key, found), []).append(row)
    chosen = sum(map(len, threads.values()))
    # The newest first, so that a limit leaves out what is old.
    order = sorted(threads, key=lambda k: max((r["at"].timestamp() for r in threads[k] if r["at"]), default=0), reverse=True)
    notes, empty = [], 0
    for key in order[:limit]:
        try:
            # Each project has its own copy, so an import into one never adds to a note of another.
            note = thread_note(sync.checksum(f"{project}\0{key}"), threads[key])
        # The parser fails in many ways on broken mail, and one message must not stop the others.
        except Exception as error:
            reason = str(error) if type(error) is ValueError else "a message cannot be read"
            refused.append(dict(mail=mask(threads[key][0]["subject"])[0], reason=reason))
            continue
        notes += [note] if note["blocks"] else []
        empty += not note["blocks"]
    done, saved = [], 0
    state = dict(project=project, scopes=["file"])

    def change(snapshot):
        if snapshot.format == 1:
            raise ValueError(f"This repository uses the original format. {store.MIGRATE_HINT}")
        if not sources.allowed("import", project, sources.rules()):
            raise ValueError(f"{sources.NOT_ALLOWED[0].upper()}{sources.NOT_ALLOWED[1:]}.")
        said, changed = [], {}
        for note in notes[len(done):]:
            key = sync.digest(f"sync:mail:{note['id']}")[:32]
            row = snapshot.entries.get(key)
            text = joined(note, row["text"] if row else "")
            counts, new = sync.plan(snapshot, "mail", state, [dict(id=note["id"], scope="file", text=text)], changed)
            if key in new and not row:
                # The date of the mail, as an imported file keeps its own. A date in the future is wrong.
                new[key]["created_at"] = min(note["last"] or datetime.now(timezone.utc), datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
            if apply and len(portability.first_batch({**changed, **new})) < len(changed) + len(new):
                break
            changed.update(new)
            status = next(k for k, n in counts.items() if n)
            said.append(dict(id=key, status="in the trash" if row and row.get("deleted_at") else status, text=text, held=bool(counts["held"])))
        return (said, len(changed)), changed if apply else {}

    try:
        while len(done) < len(notes):
            said, count = store.mutate(change, "Sync notes", writer=store.OTHERS) if apply else change(store.load())[0]
            done += said
            saved += count if apply else 0
    except RuntimeError as error:
        if saved:
            error.args = (f"{error} The import stopped after {saved} notes. Run the same command again to finish it.",)
        raise
    shown = []
    for note, item in zip(notes, done):
        if item["status"] == "refused":
            kinds = guard.find(item["text"])
            refused.append(dict(mail=note["about"]["subject"], reason=f"looks like it contains a {', '.join(kinds)}" if kinds
                                else "the thread is over 100 KB, the limit of one note. Choose fewer of its messages"))
            continue
        # With one thread, the preview is all that would be saved. The text is masked already, so a cut leaves no half of a secret.
        cut = len(notes) > 1 and len(item["text"]) > EXCERPT
        shown.append(dict(id=item["id"], status=dict(added="new", conflicts="changed here", echoes="unchanged").get(item["status"], item["status"]),
                          **note["about"], **(dict(held=True) if item["held"] else {}),
                          text=item["text"][:EXCERPT] if cut else item["text"], **(dict(truncated=True) if cut else {})))
    counts = Counter(n["status"] for n in shown)
    more = len(threads) - min(len(threads), limit)
    summary = ", ".join([f"{counts[k]} {k}" for k in ("new", "updated", "unchanged", "changed here", "in the trash") if counts[k] or k == "new"]
                        + [f"{len(refused)} refused"])
    return dict(notes=shown, chosen_messages=chosen, repeated_messages=repeated, threads_over_the_limit=more, threads_without_text=empty,
                refused=refused, summary=summary, saved=saved, note=NOTICE, **(dict(changed_reason=CHANGED_HERE) if counts["changed here"] else {}),
                status="done" if apply else "preview, nothing was written. Pass --apply to save")
