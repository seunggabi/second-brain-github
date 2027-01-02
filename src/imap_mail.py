"""Copy chosen messages of an IMAP mailbox into a folder, for mail.py to read. Only reads, and only in a terminal."""
import base64
import contextlib
import imaplib
import re
import socket
import ssl
import threading
import unicodedata
from datetime import date, timedelta
from pathlib import Path

import brain
import mail

# Seconds for one sign of life and for everything.
WAIT, TIME_LIMIT = 30, 600
# Bytes of one message, of an answer around it, and of everything. Attachments are not saved, but they count here.
SIZE_LIMIT, ALLOWANCE, TOTAL_LIMIT = 10_000_000, 100_000, 200_000_000
LATE = "Reading the mailbox took too long. Choose fewer days or a lower --limit."
# A shorter password is also a part of dates and words, and would leave out every message.
SEARCHED = 8
NOT_SEARCHED = f"not searched, because the password is under {SEARCHED} characters. Look for it in the preview"
UNREADABLE = "The mail server gave an answer that cannot be read."
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


class Connection(imaplib.IMAP4_SSL):
    """A server can announce any size, go on for ever, or send a byte now and then so that no single wait ends."""

    def __init__(self, *args, **options):
        self.used = self.total = 0
        self.late, self.wire = False, None
        self.timer = threading.Timer(TIME_LIMIT, self.stop)
        self.timer.daemon = True
        self.timer.start()
        try:
            super().__init__(*args, **options)
        except BaseException:
            self.timer.cancel()
            if self.wire:
                self.wire.close()
            if self.late:
                raise mail.Refused(LATE) from None
            raise

    def _create_socket(self, timeout):
        plain = imaplib.IMAP4._create_socket(self, timeout)
        # The handshake comes after, so that stop can end it too.
        self.wire = self.ssl_context.wrap_socket(plain, server_hostname=self.host, do_handshake_on_connect=False)
        if self.late:
            raise mail.Refused(LATE)
        self.wire.do_handshake()
        return self.wire

    def stop(self):
        self.late = True
        if self.wire:
            with contextlib.suppress(OSError):
                # Not the method of the TLS socket, which would go on without TLS.
                socket.socket.shutdown(self.wire, socket.SHUT_RDWR)

    def shutdown(self):
        self.timer.cancel()
        super().shutdown()

    def send(self, data):
        # Each command is sent at once, and its answer is counted from here.
        self.used = 0
        super().send(data)

    def count(self, size):
        self.used += size
        self.total += size
        if self.used > SIZE_LIMIT + ALLOWANCE:
            raise mail.Refused("The mail server sent too much in one answer. Nothing was saved.")

    def read(self, size):
        self.count(size)
        return super().read(size)

    def readline(self):
        line = super().readline()
        self.count(len(line))
        return line


def quoted(value, what, encode=str):
    """Return a value as IMAP text. A line break in it would start a command of its own."""
    if not value or any(unicodedata.category(c) in ("Cc", "Cs") for c in value):
        raise ValueError(f"Enter a {what} without line breaks or control characters.")
    return '"' + encode(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def encoded(name):
    """Return a mailbox name in the modified UTF-7 of IMAP."""
    def shifted(match):
        return "&" + base64.b64encode(match[0].encode("utf-16-be"), b"+,").decode().rstrip("=") + "-"
    return re.sub(r"[^ -~]+", shifted, name.replace("&", "&-"))


def on(day, days):
    # Not strftime, which writes the month in the language of the computer.
    day = date.fromisoformat(day) + timedelta(days=days)
    return f"{day.day:02}-{MONTHS[day.month - 1]}-{day.year:04}"


def window(since, until):
    """Return the days as the server is asked for them. Call it before the password is typed, because it refuses wrong days."""
    if not since:
        raise ValueError("Enter the first day with --since.")
    since, until = brain.day(since, "since"), brain.day(until, "until")
    try:
        # The server uses the day of arrival on its own clock. save_mail looks at the exact day.
        return ["SINCE", on(since, -1), *(["BEFORE", on(until, 2)] if until else [])]
    except OverflowError:
        raise ValueError("since and until must be days that a mailbox can have.") from None


def fetch(host, user, password, mailbox, since, until, limit, folder, port=993, context=None):
    """Write the newest messages of these days into the folder and return only counts. The mailbox stays as it is."""
    days = window(since, until)
    if not 1 <= limit <= mail.MOST:
        raise ValueError(f"limit must be between 1 and {mail.MOST}.")
    name, login = quoted(mailbox, "mailbox name", encoded), (quoted(user, "user"), password)
    quoted(password, "password")
    client, step = None, "connect"
    try:
        client = Connection(host, port, ssl_context=context or ssl.create_default_context(), timeout=WAIT)
        step = "sign in"
        client.login(*login)
        step = "read"
        if client.select(name, readonly=True)[0] != "OK":
            raise mail.Refused("The mail server did not open this mailbox. Check its name.")
        uids = b" ".join(answer(client.uid("SEARCH", *days))).split()
        # int would also read "+1" and "1_0".
        if not all(re.fullmatch(rb"[0-9]{1,10}", n) for n in uids):
            raise mail.Refused(UNREADABLE)
        found = sorted({*map(int, uids)}, reverse=True)
        searched = len(squeezed(password)) >= SEARCHED
        counts = dict(found=len(found), fetched=0, too_large=0, unreadable=0, with_the_password=0 if searched else NOT_SEARCHED, over_the_limit=max(0, len(found) - limit))
        for done, uid in enumerate(found[:limit]):
            # The next one could be as large as allowed.
            if client.total > TOTAL_LIMIT - SIZE_LIMIT:
                counts["over_the_limit"] = len(found) - done
                break
            counts[copy(client, uid, folder, password if searched else None)] += 1
        # Everything is here by now.
        with contextlib.suppress(Exception):
            client.logout()
        return counts
    except Exception as error:
        # The text of the server and of the library can repeat what was typed.
        if client and client.late:
            raise mail.Refused(LATE) from None
        raise mail.Refused(str(error) if isinstance(error, mail.Refused) else why(error, step)) from None
    finally:
        if client:
            # Closed already after a logout.
            with contextlib.suppress(OSError):
                client.shutdown()


def answer(result):
    if result[0] != "OK":
        raise mail.Refused("The mail server refused to read the mailbox.")
    return [row or b"" for row in result[1]] or [b""]


def squeezed(text):
    # Some providers show an app password in groups with spaces, and it works with and without them.
    return "".join(text.split())


def holds(path, password):
    """Tell whether the file, or what a note would take from it, has the password in it."""
    password = squeezed(password)
    if password.encode("utf-8", "replace") in b"".join(path.read_bytes().split()):
        return True
    for row in mail.listed([path])[0]:
        # A message that cannot be read is not saved either.
        with contextlib.suppress(Exception):
            if any(password in squeezed(t) for t in (row["subject"], row["name"], mail.message_text(row)[0])):
                return True
    return False


def copy(client, uid, folder, password):
    """Save one message and return how to count it."""
    size = re.search(rb"RFC822\.SIZE (\d{1,20})", b" ".join(r for r in answer(client.uid("FETCH", str(uid), "(RFC822.SIZE)")) if isinstance(r, bytes)))
    if not size:
        return "unreadable"
    if int(size[1]) > SIZE_LIMIT:
        return "too_large"
    # PEEK leaves the message unread.
    texts = [row[1] for row in answer(client.uid("FETCH", str(uid), "(BODY.PEEK[])")) if isinstance(row, tuple)]
    if len(texts) != 1:
        return "unreadable"
    if len(texts[0]) > SIZE_LIMIT:
        return "too_large"
    path = Path(folder, f"{uid}.eml")
    try:
        path.write_bytes(texts[0])
        if password and holds(path, password):
            path.unlink()
            return "with_the_password"
    except OSError:
        raise mail.Refused("The messages could not be written to the temporary folder. Check the free space. Nothing was saved.") from None
    return "fetched"


def why(error, step):
    if isinstance(error, ssl.SSLCertVerificationError):
        return "The certificate of the mail server is not valid for this address. The password was not sent."
    if isinstance(error, UnicodeError) and step == "sign in":
        return "The user or password has letters that cannot be sent. Use an app password."
    if isinstance(error, TimeoutError):
        return "The mail server did not answer in time."
    if step == "connect":
        return "No secure connection to the mail server. Check the host and the port."
    if isinstance(error, (OSError, imaplib.IMAP4.abort)):
        return "The connection to the mail server broke off."
    if step == "sign in":
        return "The mail server refused the sign-in. Check the user and the app password."
    return UNREADABLE
