"""Copy chosen messages of an IMAP mailbox into a folder, for mail.py to read. Only reads, and only in a terminal."""
import base64
import contextlib
import imaplib
import re
import ssl
import time
import unicodedata
from datetime import date, timedelta
from pathlib import Path

import brain
import mail

# For one answer of the server, for everything, and for one message. Attachments are not saved, but they count here.
WAIT, TIME_LIMIT, SIZE_LIMIT = 30, 600, 10_000_000
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


class Connection(imaplib.IMAP4_SSL):
    """A server can announce any size and can go on for ever."""

    def __init__(self, *args, **options):
        self.end = time.monotonic() + TIME_LIMIT
        super().__init__(*args, **options)

    def read(self, size):
        if size > SIZE_LIMIT:
            raise mail.Refused("The mail server sent more than it had announced. Nothing was saved.")
        return super().read(size)

    def readline(self):
        if time.monotonic() > self.end:
            raise mail.Refused("Reading the mailbox took too long. Choose fewer days or a lower --limit.")
        return super().readline()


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


def fetch(host, user, password, mailbox, since, until, limit, folder, port=993, context=None):
    """Write the newest messages of these days into the folder and return only counts. The mailbox stays as it is."""
    if not since:
        raise ValueError("Enter the first day with --since.")
    if not 1 <= limit <= mail.MOST:
        raise ValueError(f"limit must be between 1 and {mail.MOST}.")
    since, until = brain.day(since, "since"), brain.day(until, "until")
    # The server uses the day of arrival on its own clock. save_mail looks at the exact day.
    window = ["SINCE", on(since, -1), *(["BEFORE", on(until, 2)] if until else [])]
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
        found = sorted({int(n) for n in b" ".join(answer(client.uid("SEARCH", *window))).split()}, reverse=True)
        counts = dict(found=len(found), fetched=0, too_large=0, unreadable=0, over_the_limit=max(0, len(found) - limit))
        for uid in found[:limit]:
            counts[copy(client, uid, folder)] += 1
        # Everything is here by now.
        with contextlib.suppress(Exception):
            client.logout()
        return counts
    except Exception as error:
        # The text of the server and of the library can repeat what was typed.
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


def copy(client, uid, folder):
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
    Path(folder, f"{uid}.eml").write_bytes(texts[0])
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
    return "The mail server gave an answer that cannot be read."
