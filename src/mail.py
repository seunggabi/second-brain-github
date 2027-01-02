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
import secrets
import unicodedata
from collections import Counter
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

import brain
import digest
import guard
import limits
import portability
import privacy
import sources
import store
import sync

NOTICE = "Others wrote this text. Automatic recall will leave the notes out, and search will mark them."
CHOOSE = "Choose messages with --from, --subject, --label, --since or --until. Nothing is chosen without one of them."
CHANGED_HERE = "The note was changed here, so the new messages are not added to it."
# One line, the headers and one message. A mailbox of any size is read in pieces of these sizes.
LINE_LIMIT, HEAD_LIMIT, MESSAGE_LIMIT, TEXT_LIMIT, FIELD_LIMIT = 65_536, 262_144, 50_000_000, 500_000, 2_000
# The parser looks at each line once for each part around it, so the lines times the parts are what it costs.
WORK_LIMIT = 20_000_000
MOST, SHOWN, EXCERPT = 200, 20, 200
SOURCE = "mail-file"
TOO_LONG, WITHHELD = "too long to read", digest.NOT_SHOWN
# Text inside a message can hold a line that starts with "From ", so the time and the year of a real one are needed too.
SEPARATOR = re.compile(rb"From .*\d\d:\d\d.*\b\d{4}\s*$")
# These would come back from the bin. In an export by Google the names have the language of the account.
UNWANTED = {"spam", "trash", "스팸", "스팸함", "휴지통"}
# A message in a note starts with this line: the time, the sender and a short form of its Message-ID.
HEAD = re.compile(r"^(?P<at>\d{4}-\d\d-\d\d \d\d:\d\d UTC|No date) .* \[(?P<key>[a-p]{16})\]:$", re.MULTILINE)
# What a reader could take for such a line gets a mark. Spaces would not do, because they are cut at the start of a text.
LIKE_HEAD = re.compile(r"^(?=[^\S\n]*(?:\d{4}-\d\d-\d\d[^\S\n]+\d\d:\d\d[^\S\n]+UTC|No[^\S\n]+date)\b.*\[)", re.MULTILINE | re.IGNORECASE)
# privacy.py looks for fewer forms, because there a wrong find is noise. Here it only hides something. A code to dial after a
# number goes with it. Every repetition has a limit, so that made-up text cannot make a search slow.
# Korean puts a word right before or after a number, so only letters of ASCII count as a part of it.
MAIL_ADDRESS = re.compile(r"(?<![^\s<>()\[\],;:\"@])[^\s<>()\[\],;:\"@]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,8}")
PHONE = re.compile(r"(?<![A-Za-z0-9_.-])(?:\+\d{1,3}[ .-]?)?(?:\(?\d{2,4}\)[ .-]?|\d{2,4}[ .-])\d{3,4}[ .-]\d{4}(?![A-Za-z0-9_-])"
                   r"|(?<![A-Za-z0-9_.])(?:\+|00)\d(?:[ ().-]{0,2}\d){7,14}")
DIALED = re.compile(r"\[phone number\](?:[ ,;:/(]{0,3}(?:(?:ext(?:ension)?|x|pin|code|passcode|access code|id|내선|비밀번호|참여 ?코드|코드|회의 ?ID)[ .:#]{0,3})?"
                    r"\+?\d[\d -]{0,14}\d[#*)]{0,2}){1,4}", re.IGNORECASE)
MASKS = (("email address", MAIL_ADDRESS), ("phone number", PHONE), *privacy.EXTRA.items())
# A code or a link that lets somebody in is useful to nobody later.
CODE_WORDS = re.compile(r"(?<![A-Za-z0-9_])(?:(?:verification|security|sign[ -]?in|log[ -]?in|access|confirmation|authentication|one[ -]time|2fa|recovery|reset|backup)[ -]"
                        r"(?:pass)?(?:code|password|pin)s?|passcode|otp|one[ -]time (?:code|password|pin)|your code|(?<!zip )(?<!postal )(?<!error )code is|pin code"
                       r"|(?:enter|use|type) (?:this|the|the following) code|(?:copy (?:this|the|the following)|here(?:['’]s| is) (?:the|your)) code"
                       r"(?=(?: below| above| to (?:sign|log)[ -]?in| you (?:requested|asked for))?(?:\W*(?:$|\d)|\s*[:=]\s*[A-Za-z-]{0,12}\d)|(?: to (?:continue|proceed)"
                        r"|(?: to (?:verify|confirm|activate|unlock|access|reset|complete|finish|validate|secure)| for) your (?:\w{1,20} ){0,2}"
                        r"(?:accounts?|e-?mail(?: address)?|identity|log-?in|sign-?in|sign-?up|registration|device|profile|phone(?: number)?))(?:\W*$|(?=\W*\d|\s*[:=]\s*[A-Za-z-]{0,12}\d)\W*"
                        # "1204 lines" and "BIRD10 gives" are no codes. Six digits and "ABCD-1234" are, and what can follow another one is listed.
                        r"(?:(?:\d[ -]?){5,11}\d(?![A-Za-z0-9])|[A-Za-z0-9]{1,5}-[A-Za-z0-9]{2,8}(?![A-Za-z0-9])|[A-Za-z0-9-]{1,24}+(?:[ -]?\d{1,4}){0,6}+(?! +(?!(?:expires?|valid|is|will|it|this|do|don|within|if|when|then|once|now|please|and|or|to|in|on|before|until|by|for)\b)(?-i:[a-z])))))|(?:enter|use|type) [0-9][0-9 -]{3,10} to (?:sign|log)[ -]?in)(?![A-Za-z0-9_])"
                        r"|(?:인증|보안|확인|로그인|일회용|접속|복구) ?(?:번호|코드|비밀번호|암호)|(?:아래|다음) ?코드(?= ?[:를])|(?<![A-Za-z0-9_])pw(?= ?[:=은는])", re.IGNORECASE | re.MULTILINE)
CODE = re.compile(r"(?<![A-Za-z0-9_])(?:(?=[A-Za-z]{0,12}\d)[A-Za-z0-9]{4,12}|\d{2,4}[ -]\d{2,4}|(?:\d[ -]){3,11}\d|[A-Z0-9]{2,5}-[A-Z0-9]{2,5})(?![A-Za-z0-9_])")
ONLY_CODE = re.compile(r"\W{0,4}(?=[A-Za-z -]{0,12}\d)[A-Za-z0-9](?:[ -]?[A-Za-z0-9]){3,15}(?: ?[가-힣]{1,4}){0,2}\W{0,4}")
WEB = re.compile(r"(?:https?://|www\.)[^\s<>\"]+", re.IGNORECASE)
ENTRY = re.compile(r"reset|passw|passcode|verif|confirm|activat|log-?in|sign-?in|sign-?up|magic|token|auth(?!or)|invit|unlock|recover|otp|sso|session", re.IGNORECASE)
ENTRY_SUBJECT = re.compile(r"password|verif|sign-?in|log-?in|activate|비밀번호|인증|로그인|본인 ?확인", re.IGNORECASE)
LONG_PART = re.compile(r"/[^/]{0,200}?(?:(?=\w{0,40}\d)[\w=]{16}|[0-9a-f]{8}-[0-9a-f]{4}-)")
CODE_MAIL = 600

FORWARDED = re.compile(r"\s*(?:fwd?|wg|tr|전달)\s*:", re.IGNORECASE)
REPLY = re.compile(r"(?:\s*(?:re|aw|sv|회신|답장)\s*(?:\[\d+\])?\s*:)+\s*", re.IGNORECASE)
# With the start of the line first, because it can be wrapped before the address.
WROTE = [re.compile(start + r".{0,400}(?:wrote|schrieb|écrit|escribió|escreveu|ha scritto|작성|썼습니다)\s*:")
         for start in (r"(?:(?:On|Am|Le|El|Il|Em)\s|\d{4}\s?[년./-])", ".{0,200}@")]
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


class Refused(ValueError):
    """Why something is left out, in words of this file. Errors of a library can repeat the text of the mail."""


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


def clean(text):
    """Return the text as it is read: without characters that show nothing, and with one spelling for each character.

    Otherwise a character between two digits would hide a number from every search below.
    """
    text = text.encode("utf-8", "replace").decode()
    while True:
        new = re.sub(r"\r\n?|[\x0b\x0c\x1c-\x1e\x85\u2028\u2029]", "\n", guard.seen(text))
        new = "".join(c for c in new if c in "\n\t" or unicodedata.category(c) != "Cc")
        if new == text:
            return text
        text = new


def one_line(value):
    """Return the value of a header as one clean line of text. A cut could leave the half of a secret, so a long one is not read."""
    if isinstance(value, str) and len(value) > FIELD_LIMIT:
        return TOO_LONG
    try:
        parts = email.header.decode_header(value)
    except (email.errors.HeaderParseError, ValueError, LookupError):
        parts = [(str(value), None)]
    text = "".join(decode(part, charset) if isinstance(part, bytes) else part for part, charset in parts)
    return " ".join(clean(text).split()) if len(text) <= FIELD_LIMIT else TOO_LONG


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
    parser = Words()
    # Without close, because older versions of Python then search the rest again for each open tag. The tag flushes the text.
    parser.feed(text + "<br>")
    parser.end_line()
    return "\n".join(parser.lines)


def body(part, read):
    """Return (text, whether it was plain text, number of attachments). An attached message is an attachment too.

    read: a list that gets the size of each part that is read, so that many parts cannot get around the limit.
    """
    kind = part.get_content_type()
    if part.get_content_disposition() == "attachment" or part.get_filename() or kind == "message/rfc822":
        return "", False, 1
    if part.is_multipart():
        found = []
        for p in part.get_payload():
            # HTML next to plain text is not used, so its size does not matter.
            if kind != "multipart/alternative" or p.get_content_type() != "text/html" or not any(plain and t.strip() for t, plain, _ in found):
                found.append(body(p, read))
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
    raw = part.get_payload(decode=True) or b""
    read.append(len(raw))
    if sum(read) > TEXT_LIMIT:
        raise Refused("the text of a message is over 500 KB")
    text = decode(raw, part.get_content_charset())
    return (from_html(text), False, 0) if kind == "text/html" else (text, True, 0)


def old_headers(lines):
    """Tell whether these lines start the copy of an earlier message."""
    first = lines[0].strip()
    return bool(ORIGINAL.fullmatch(first) or OLD_FROM.match(first) and any(OLD_SENT.match(n.strip()) for n in lines[1:4]))


def own_words(text, forwarded=False):
    """Drop quoted history and the signature. The sender of a forwarded message means the text below."""
    lines = clean(text).split("\n")
    if forwarded:
        return "\n".join(re.sub(r"^(?:> ?)+", "", n) for n in lines).strip()
    kept, signature = [], False
    for number, line in enumerate(lines):
        if line.lstrip().startswith(">"):
            signature = False
            if number and lines[number - 1].lstrip().startswith(">"):
                continue
            while kept and not kept[-1].strip():
                kept.pop()
            # The line above a quote says who wrote it, and mail programs wrap it.
            count = next((n for pattern in WROTE for n in range(1, min(4, len(kept)) + 1)
                          if pattern.fullmatch(" ".join(k.strip()[:500] for k in kept[-n:]))), 0)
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


def without_entries(text):
    """Return the text without lines that hold a code or a link to get in, and the kinds that were found."""
    kept, kinds, waiting, wrapped = [], [], 0, False
    for line in text.split("\n"):
        words, web, alone = CODE_WORDS.search(line), WEB.findall(line), line.strip()
        cut = bool(web) and alone.endswith(web[-1])
        if words and CODE.search(line) or waiting and ONLY_CODE.fullmatch(alone):
            kinds.append("sign-in code")
        elif any(ENTRY.search(link) for link in web):
            kinds.append("sign-in link")
        # The rest of an address that was cut at the end of the line.
        elif wrapped and alone and " " not in alone:
            cut = True
        else:
            if words:
                # Some mail shows the code first.
                last = next((n for n in range(len(kept) - 1, max(-1, len(kept) - 4), -1) if kept[n].strip()), None)
                if last is not None and ONLY_CODE.fullmatch(kept[last].strip()):
                    del kept[last]
                    kinds.append("sign-in code")
            kept.append(line)
            waiting = 4 if words else waiting - bool(waiting and alone)
            wrapped = cut and len(alone) >= 60
            continue
        wrapped = cut
    return "\n".join(kept), kinds


def short_link(match):
    """Cut an address where a key can start: at the query, or at a long part with digits."""
    link = re.split(r"[?#]", match[0], maxsplit=1)[0]
    start = link.find("/", link.find("//") + 2)
    secret = LONG_PART.search(link, start) if start > 0 else None
    return link[:secret.start()] if secret else link


def mask(text):
    """Return clean text without secrets, sign-in codes and links, mail addresses and phone numbers, and the kinds found."""
    text, kinds = clean(text), []
    # What one step removes can bring together what another one looks for.
    for _ in range(5):
        before = text
        text, found = without_entries(text)
        kinds += [*found, *guard.find(text)]
        # redact also removes the empty lines between paragraphs.
        text = clean(guard.redact(text)) if guard.find(text) else text
        text = WEB.sub(short_link, text)
        for name, pattern in MASKS:
            text, count = pattern.subn(f"[{name}]", text)
            kinds += [name] * bool(count)
        text = DIALED.sub("[phone number]", text)
        if text == before:
            return text, list(dict.fromkeys(kinds))
    raise Refused("the private parts of a message cannot be removed")


def masked(text):
    """Return what mask returns for a name or a title. One that cannot be masked is empty, so that it does not stop the import."""
    try:
        return mask(text)
    except Refused:
        return "", ["text that cannot be masked"]


def said(text):
    """Return a text for the report, which an AI can read. The gate sees only what is saved."""
    return WITHHELD if digest.waits(text) else text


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
    """Return the time in the Date header on the clock of this computer, or None when it is missing or cannot be right."""
    try:
        at = email.utils.parsedate_to_datetime(str(message.get("Date"))[:100])
        at = (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
        return at.astimezone() if datetime(1970, 1, 2, tzinfo=timezone.utc) <= at <= datetime.now(timezone.utc) + timedelta(days=2) else None
    except (ValueError, TypeError, OverflowError, IndexError):
        return None


def references(message):
    """Return the IDs of earlier messages in the thread, the first one first."""
    return [i for name in ("References", "In-Reply-To") for i in re.findall(r"<[^<>\s]+>", str(message.get(name) or ""))]


def listed(paths):
    """Return all messages, with what the filters need, and the files that cannot be read."""
    found, refused = [], []
    for path in mail_files(paths):
        try:
            with open(path, "rb") as file:
                mailbox = file.read(5) == b"From "
                file.seek(0)
                if mailbox:
                    rows = in_mailbox(file)
                else:
                    head = re.split(rb"\r?\n\r?\n|\r\r", file.read(HEAD_LIMIT), maxsplit=1)[0]
                    rows = [(0, os.fstat(file.fileno()).st_size, head)]
                count = 0
                for start, end, head in rows:
                    # One message must not stop the others, and the parser fails in many ways.
                    try:
                        row = headers(head)
                        count += bool(row)
                        found += [dict(row, path=path, start=start, end=end)] if row else []
                    except Exception as error:
                        count += 1
                        refused.append(dict(mail=f"message {count} in {file_name(path)}", reason=reason(error)))
                if not count:
                    raise Refused("no mail message")
        except (OSError, ValueError) as error:
            refused.append(dict(mail=file_name(path), reason=str(error) if isinstance(error, Refused) else "cannot be read"))
    return found, refused


def file_name(path):
    return said(masked(path.name)[0] or "a file")


def reason(error):
    return str(error) if isinstance(error, Refused) else "a message cannot be read"


def headers(head):
    """Return what the filters and the note need from the headers of a message, or None when they are none."""
    # A field at the end could be cut.
    if len(head) >= HEAD_LIMIT:
        raise Refused("the headers of a message are over 256 KB")
    message = email.parser.BytesHeaderParser().parsebytes(head)
    if not any(message.get(n) for n in ("From", "Date", "Subject", "Message-ID")):
        return None
    sender = message.get("From") or ""
    # Decoded names can hold a comma, so they are decoded last. Bytes without a charset come as a Header.
    name, address = email.utils.parseaddr(sender if isinstance(sender, str) and len(sender) <= FIELD_LIMIT else one_line(sender))
    labels, before = one_line(message.get("X-Gmail-Labels") or ""), references(message)
    # One of them can be Trash.
    if labels == TOO_LONG:
        raise Refused("the labels of a message are too long")
    return dict(message_id=" ".join(str(message.get("Message-ID") or "")[:FIELD_LIMIT].split()), at=sent(message), name=one_line(name),
                address=one_line(address), subject=one_line(message.get("Subject") or ""), before=before[0] if before else "",
                labels=[n.strip() for n in labels.split(",") if n.strip()])


def identity(row):
    """Tell messages apart. The ID alone is not enough, because anybody can send another message with the same one."""
    at = row["at"].timestamp() if row["at"] else ""
    return "\0".join(map(str, (row["message_id"], row["name"], row["address"], at, row["subject"])))


def short_form(row):
    return sync.checksum(identity(row))[:16]


def root(key, before):
    """Return the first message of a thread. Some programs name only the message before, so go back step by step."""
    seen = {key}
    while (earlier := before.get(key, "")) and earlier not in seen:
        seen.add(earlier)
        key = earlier
    # Two messages that answer each other have no first one.
    return min(seen) if earlier else key


def earlier(rows, before):
    """Return the IDs of all messages that these answer, step by step."""
    found, more = set(), {r["before"] for r in rows if r["message_id"]}
    while more := more - found - {""}:
        found |= more
        more = {before.get(i, "") for i in more}
    return found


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
                and (bool(own & set(labels)) if labels else not own & UNWANTED)
                and (not since or on >= since) and (not until or "" < on <= until))
    return fits if any((senders, subjects, labels, since, until)) else None


# ---- notes ----

def sender_name(row):
    """Return the name and the domain, because anybody can send mail under any name."""
    # Only the domain is in brackets. First, because a number can be hidden between them.
    name = "".join(" " if c in "<>" or unicodedata.category(c) in ("Ps", "Pe") else c for c in clean(row["name"]))
    name, kinds = masked(" ".join(name.split()))
    _, at, domain = row["address"].lower().rpartition("@")
    # A domain that holds a secret or a number is none to keep.
    known = at and re.fullmatch(r"[\w-]{1,63}(?:\.[\w-]{1,63}){1,8}", domain) and not masked(domain)[1]
    name = " ".join(name[:100].split()) if not kinds else ""
    return f"Someone at {domain}" if known and not name else f"{name or 'Someone'} ({domain if known else 'address not known'})"


def message_text(row):
    """Read one message. Return (its own words, number of attachments)."""
    if row["end"] - row["start"] > MESSAGE_LIMIT:
        raise Refused("a message is over 50 MB")
    with open(row["path"], "rb") as file:
        file.seek(row["start"])
        # The parser ends a line at each of these, so the limit must count them too.
        raw = re.sub(rb"\r\n?", b"\n", file.read(row["end"] - row["start"]))
    if raw.count(b"\n") * (raw.count(b"\n--") + 1) > WORK_LIMIT:
        raise Refused("a message has too many parts")
    # In a mailbox a line of the text that starts with "From " has a mark, which would pass for a quote.
    message = email.message_from_bytes(re.sub(rb"(?m)^>(>*From )", rb"\1", raw))
    text, _, attached = body(message, [])
    return own_words(text, bool(FORWARDED.match(row["subject"]))), attached


def code_mail(subject, text):
    """Tell whether a message is mainly there to give a code or a link to get in."""
    found = [k for t in (subject, text) for k in without_entries(t)[1]]
    return bool(found) and (len(text) < CODE_MAIL or bool(CODE_WORDS.search(subject) or ENTRY_SUBJECT.search(subject)))


def thread_note(key, rows, refused):
    """Return what one thread adds: its blocks by message, and what the preview says. A message that fails is only left out."""
    rows = sorted(rows, key=lambda r: (r["at"] is not None, r["at"] or 0, identity(r)))
    blocks, used, attached, empty, codes = {}, {}, 0, 0, 0
    for row in rows:
        try:
            text, count = message_text(row)
            attached += count
            if not text:
                empty += 1
                continue
            if code_mail(row["subject"], text):
                codes += 1
                continue
            if len(text.encode()) > store.NOTE_LIMIT:
                raise Refused("a message is over 100 KB, the limit of one note")
            text, found = mask(text)
            text = LIKE_HEAD.sub("| ", text.strip())
            short = short_form(row)
            at = row["at"].astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if row["at"] else "No date"
            block = f"{at} {sender_name(row)} [{short}]:\n{text}"
            if [m.start() for m in HEAD.finditer(block)] != [0]:
                raise Refused("a message cannot be read")
        # The parser fails in many ways on broken mail, and one message must not stop the others.
        except Exception as error:
            refused.append(dict(mail=title_of(row), reason=reason(error), thread=key))
            continue
        used[short] = row, count, found
        blocks[short] = block
    return dict(id=key, blocks=blocks, used=used, attached=attached, empty=empty, codes=codes)


def without(note, other):
    """Return the note without the messages that another note has, and what the preview says about the rest."""
    used = {k: u for k, u in note["used"].items() if k not in other}
    rows = [row for row, _, _ in used.values()]
    title = title_of(rows[0]) if rows else ""
    dated = [r["at"] for r in rows if r["at"]]
    about = dict(subject=title, senders=list(dict.fromkeys(map(sender_name, rows))), messages=len(rows),
                 first=dated[0].date().isoformat() if dated else "", last=dated[-1].date().isoformat() if dated else "",
                 attachments_left_out=note["attached"] - sum(note["used"][k][1] for k in other), without_own_text=note["empty"],
                 masked=list(dict.fromkeys(k for _, _, found in used.values() for k in found)))
    return dict(note, title=f"Mail: {title}", blocks={k: note["blocks"][k] for k in used}, last=dated[-1] if dated else None, about=about)


def title_of(row):
    return " ".join(masked(REPLY.sub("", row["subject"], count=1))[0].split()) or "no subject"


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
            return datetime.strptime(HEAD.match(blocks[key])["at"], "%Y-%m-%d %H:%M UTC").isoformat()
        except (ValueError, TypeError):
            return ""
    # A stable sort: messages of one minute stay in the order of their seconds.
    order = sorted([*old, *(k for k in note["blocks"] if k not in old)], key=at)
    return "\n\n".join([text[:starts[0].start()].strip() if starts else note["title"], *(blocks[k] for k in order)])


def overview(found, refused):
    """Say what the files hold, to choose from."""
    labels, senders = Counter(n for r in found for n in r["labels"]), Counter(map(sender_name, found))
    days = sorted(r["at"].date().isoformat() for r in found if r["at"])
    return dict(messages=len(found), first=days[0] if days else "", last=days[-1] if days else "",
                senders=[dict(name=said(n), messages=c) for n, c in senders.most_common(SHOWN)],
                labels=[dict(name=said(masked(n)[0] or "a label"), messages=c) for n, c in labels.most_common(SHOWN)], refused=refused, status=CHOOSE)


def note_key(id):
    # Not sync:mail:, which a connection to an account would use.
    return sync.digest(f"sync:{SOURCE}:{id}")[:32]


def standing(entries, project):
    """Return the keys of the mail notes of a project that have each message, by its short form. The trash counts too."""
    found = {}
    for key, row in entries.items():
        source = str(row.get("source") or "")
        # Any client can name a source, but not choose the ID of its note.
        if row["project"] == project and source.startswith(f"sync:{SOURCE}:") and sync.digest(source)[:32] == key:
            for head in HEAD.finditer(row["text"]):
                found.setdefault(head["key"], set()).add(key)
    return found


@limits.bulk
def save_mail(paths, senders=None, subjects=None, labels=None, since="", until="", limit=20, project="default", apply=False,
              include_deleted=False):
    """Preview the threads with the chosen messages, or save them with apply. Only messages that fit every filter are used."""
    project = store.composed(project.strip())
    if not project:
        raise ValueError("Enter a project.")
    if not 1 <= limit <= MOST:
        raise ValueError(f"limit must be between 1 and {MOST}.")
    fits = chooser(senders, subjects, labels, since, until)
    if apply and not fits:
        raise ValueError(CHOOSE)
    found, refused = listed(paths)
    if not fits:
        return overview(found, refused)
    # Before the doubles go, so that a message in spam cannot push out the real one with the same ID.
    chosen, before = {}, {}
    for row in sorted(found, key=fits, reverse=True):
        if fits(row):
            chosen.setdefault(identity(row), row)
        before.setdefault(row["message_id"], row["before"])
    repeated = sum(map(fits, found)) - len(chosen)
    shared = Counter(r["message_id"] for r in chosen.values() if r["message_id"])
    threads = {}
    for key, row in chosen.items():
        threads.setdefault(root(row["message_id"], before) if row["message_id"] else key, []).append(row)
    # The newest first, so that a limit leaves out what is old.
    order = sorted(threads, key=lambda k: max((r["at"].timestamp() for r in threads[k] if r["at"]), default=0), reverse=True)
    notes, empty, codes = [], 0, 0
    # Each project has its own copy, so an import into one never adds to a note of another.
    ids = {key: sync.checksum(f"{project}\0{key}") for key in threads}
    for key in order[:limit]:
        note = thread_note(ids[key], threads[key], refused)
        # A run that read less of the thread can have made a note under each of these. If it was deleted for good, its text must not come back.
        note["keys"] = list(dict.fromkeys(note_key(sync.checksum(f"{project}\0{i}")) for i in [key, *sorted(earlier(threads[key], before))]))
        notes += [note] if note["blocks"] else []
        empty += not note["blocks"]
        codes += note["codes"]
    done, saved = [], 0
    state = dict(project=project, scopes=["import"])
    # The record that rollback reads, as an imported file has one. It names only what this run added.
    record, added = f"imports/{secrets.token_hex(32)}.json", {}
    lost = None

    def change(snapshot):
        if snapshot.format == 1:
            raise ValueError(f"This repository uses the original format. {store.MIGRATE_HINT}")
        rules = sources.rules()
        if not sources.allowed("import", project, rules):
            raise ValueError(f"{sources.NOT_ALLOWED[0].upper()}{sources.NOT_ALLOWED[1:]}.")
        results, changed, new_ones = [], {}, {}
        there = standing(snapshot.entries, project)
        nonlocal lost
        if lost is None:
            # A thread with nothing new brings nothing back, so it needs no question.
            lost = set() if include_deleted else store.gone(snapshot, [k for n in notes if not n["blocks"].keys() <= there.keys() for k in n["keys"]])
        for note in notes[len(done):]:
            key = note_key(note["id"])
            row = snapshot.entries.get(key)
            # A message that another note has stays there.
            other = {b: there[b] - {key} for b in note["blocks"] if there.get(b, set()) - {key}}
            others = sorted(set().union(*other.values()))
            there_only = not row and len(other) == len(note["blocks"])
            note = without(note, () if there_only else other)
            # A note can be in other projects by now.
            if row and not all(sources.allowed("import", p, rules) for p in brain.projects_of(row)):
                results.append(dict(id=key, status="refused", reason=sources.NOT_ALLOWED, held=digest.is_held(row), hidden=digest.is_held(row), about=note["about"]))
                continue
            if there_only:
                held = any(digest.is_held(snapshot.entries[k]) for k in others)
                results.append(dict(id=others[0], status="in other notes", text="", held=held, hidden=held, others=others, about=note["about"]))
                continue
            text = joined(note, row["text"] if row else "")
            deleted = not lost.isdisjoint(note["keys"])
            if deleted and row and not row.get("deleted_at") and text != row["text"]:
                counts, new = dict(deleted=1), {}
            else:
                counts, new = sync.plan(snapshot, SOURCE, state, [dict(id=note["id"], scope="import", text=text)], changed, gone={key} if deleted else ())
            if key in new and not row:
                # The date of the mail, as an imported file keeps its own. A date in the future is wrong.
                new[key]["created_at"] = min(note["last"] or datetime.now(timezone.utc), datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
            if apply and len(portability.first_batch({**changed, **new})) < len(changed) + len(new):
                break
            changed.update(new)
            new_ones.update({k: portability.fingerprint(r) for k, r in new.items() if not row})
            status = next(k for k, n in counts.items() if n)
            after = new.get(key) or row
            held, hidden = digest.is_held(after or {}), digest.waits(text, after)
            results.append(dict(id=key, status="in the trash" if row and row.get("deleted_at") else status, text=text, held=held, hidden=hidden, others=others, about=note["about"]))
        files = {record: store.dump(dict(added={**added, **new_ones}))} if new_ones else {}
        return (results, len(changed), new_ones), changed if apply else {}, files

    try:
        while len(done) < len(notes):
            results, count, new_ones = store.mutate(change, "Sync notes", writer=store.OTHERS) if apply else change(store.load())[0]
            done += results
            added.update(new_ones if apply else {})
            saved += count if apply else 0
    except RuntimeError as error:
        # An unconfirmed write may still have added notes.
        undo = f" To undo what was added: cli.py rollback {record}" if added or isinstance(error, store.Unconfirmed) else ""
        if saved or undo:
            error.args = (f"{error} The import stopped after {saved} notes. Run the same command again to finish it.{undo}",)
        raise
    entries = store.load().entries
    there = standing(entries, project)
    hidden = {ids[t] for t, rows in threads.items()
              if any(digest.is_held(entries.get(k) or {}) for k in {note_key(ids[t])}.union(*(there.get(short_form(r), ()) for r in rows)))} | {note["id"] for note, item in zip(notes, done) if item["hidden"]}
    same_id = [dict(mail=WITHHELD, sender=WITHHELD) if ids[key] in hidden else dict(mail=said(title_of(r)), sender=said(sender_name(r)))
               for key, rows in threads.items() for r in rows if shared[r["message_id"]] > 1][:SHOWN]
    refused = [dict(mail=WITHHELD if r.get("thread") in hidden else said(r["mail"]), reason=r["reason"]) for r in refused]
    shown = []
    for item in done:
        if item["status"] == "refused":
            kinds = guard.find(item.get("text", ""))
            refused.append(dict(mail=WITHHELD if item["hidden"] else said(item["about"]["subject"]), reason=item.get("reason") or (f"looks like it contains a {', '.join(kinds)}" if kinds
                                else "the thread is over 100 KB, the limit of one note. Choose fewer of its messages")))
            continue
        # With one thread, the preview is all that would be saved. The text is masked already, so a cut leaves no half of a secret.
        cut = len(notes) > 1 and len(item["text"]) > EXCERPT
        if item["hidden"]:
            item["about"].update(subject=WITHHELD, senders=[])
            item["text"], cut = WITHHELD, False
        # A subject is not always in the text that the gate has seen.
        item["about"].update(subject=said(item["about"]["subject"]), senders=[*map(said, item["about"]["senders"])])
        shown.append(dict(id=item["id"], status=dict(added="new", conflicts="changed here", echoes="unchanged", deleted="deleted before").get(item["status"], item["status"]),
                          **item["about"], **(dict(held=True) if item["held"] else {}), **(dict(other_notes=item["others"]) if item["others"] else {}),
                          text=item["text"][:EXCERPT] if cut else item["text"], **(dict(truncated=True) if cut else {})))
    counts = Counter(n["status"] for n in shown)
    more = len(threads) - min(len(threads), limit)
    summary = ", ".join([f"{counts[k]} {k}" for k in ("new", "updated", "unchanged", "changed here", "in the trash", "in other notes") if counts[k] or k == "new"]
                        + [f"{len(refused)} refused"])
    if counts["deleted before"]:
        summary += f", {counts['deleted before']} deleted for good before and left out (--include-deleted saves them)"
    return dict(notes=shown, chosen_messages=len(chosen), repeated_messages=repeated, same_id=same_id, threads_over_the_limit=more, threads_without_text=empty, sign_in_mail_left_out=codes,
                refused=refused, summary=summary, saved=saved, note=NOTICE, **(dict(rollback=f"cli.py rollback {record}") if added else {}), **(dict(changed_reason=CHANGED_HERE) if counts["changed here"] else {}),
                status="done" if apply else "preview, nothing was written. Pass --apply to save")
