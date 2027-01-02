"""Tell the browsers that the user turned on that something is due, with a push message.

The message travels through the push service of the browser's maker, so it holds one word and never anything about a note.
The private key and the addresses of the browsers stay in one file of this computer, for all profiles, because the page
has one address for all of them. An address lets its reader send messages to that browser, so no error names one.
"""
import base64
import contextlib
import http.client
import ipaddress
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import threading
from pathlib import Path
from urllib.parse import urlsplit

import maintenance
import profiles
import store

# Both have three letters, so that the length of a message does not tell them apart.
DUE, TEST = "due", "try"
# For a connection, and once more for the whole answer.
LIMIT = 10
# After a day a reminder that no browser took is dropped.
KEEP = 86400
BROWSERS = 10
# Only a name, whose last part starts with a letter, so no address of a computer in any spelling, no user name and no other port. What the name leads to is checked too.
ENDPOINT = re.compile(r"https://(?=[^/]{1,253}(?::443)?/)([A-Za-z0-9-]+\.)+[A-Za-z][A-Za-z0-9-]*(:443)?/[\w.~!$&'()*+,;=:@%/?-]{1,2000}", re.ASCII)
WRONG = "This browser gave no address of a push service that can be used, so nothing was turned on."


def path():
    return profiles.base() / "push.json"


def usable(state):
    try:
        return (isinstance(state["key"], dict) and isinstance(state["public"], str) and isinstance(state["node"], str)
                and state["failed"] in ("", DUE, TEST) and all(set(b) == {"endpoint", "p256dh", "auth"} and ENDPOINT.fullmatch(b["endpoint"]) for b in state["browsers"]))
    except (KeyError, TypeError):
        return False


def read():
    """Return {key, public, node, failed, browsers}, or None while it is off. A damaged file counts as off."""
    try:
        state = json.loads(path().read_text("utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    return state if usable(state) else None


def expected(out, work):
    """Say whether an answer has the form that push_seal.cjs gives. Another program can stand at a remembered path."""
    def texts(row, *names):
        return isinstance(row, dict) and all(isinstance(row.get(n), str) for n in names)
    if "key" in work:
        return isinstance(out, list) and len(out) == len(work["browsers"]) and all(m is None or texts(m, "body", "authorization") for m in out)
    return texts(out, "public") and isinstance(out.get("key"), dict)


def node(state, **work):
    """Run push_seal.cjs. state can name the program, because a scheduler starts with a short PATH."""
    known = (state or {}).get("node", "")
    program = known if os.path.isfile(known) else shutil.which("node")
    try:
        if not program:
            raise OSError
        done = subprocess.run([program, str(Path(__file__).with_name("push_seal.cjs"))], input=json.dumps(work).encode(),
                              capture_output=True, timeout=30, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out = json.loads(done.stdout)
        if not expected(out, work):
            raise ValueError
        return os.path.abspath(program), out
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):  # RecursionError is a RuntimeError.
        # The cause could repeat the input, which holds the private key. The demo refuses every program with a RuntimeError.
        raise ValueError("Node.js 18.3 or newer did not answer, and push messages need it. Install it, then try again.") from None


def public(host):
    """Return the addresses of a server, or raise when one of them belongs to this computer or to a private network."""
    found = [ipaddress.ip_address(row[4][0]) for row in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]
    for ip in found:
        # The rest of IPv6 and 6to4 can hold an address of a private network inside.
        inside = ip.version == 6 and (ip not in ipaddress.ip_network("2000::/3") or ip.sixtofour)
        if inside or not ip.is_global or ip.is_multicast:
            raise ValueError(WRONG)
    return [str(ip) for ip in found]


def connect(host):
    """Connect to an address that was checked. The name is not looked up again, because it could lead elsewhere by then."""
    connection = http.client.HTTPSConnection(host, timeout=LIMIT)
    connection.auto_open = False
    addresses = public(host)[:3]
    for address in addresses:
        try:
            raw = socket.create_connection((address, 443), LIMIT)
            break
        except OSError:
            if address == addresses[-1]:
                raise
    try:
        connection.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
    except BaseException:
        raw.close()
        raise
    return connection


def post(endpoint, message):
    """Send one message and return the status of the answer. http.client follows no redirect."""
    if not ENDPOINT.fullmatch(endpoint):
        raise ValueError(WRONG)
    address = urlsplit(endpoint)
    connection = connect(address.hostname)
    # The limit of a connection starts again with each byte, so a slow server could hold this for ever.
    stop = threading.Timer(LIMIT, connection.sock.shutdown, [socket.SHUT_RDWR])
    stop.start()
    try:
        connection.request("POST", address.path + f"?{address.query}" * bool(address.query), base64.urlsafe_b64decode(message["body"] + "=="), {
            "Authorization": message["authorization"], "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "TTL": str(KEEP)})
        return connection.getresponse().status
    finally:
        stop.cancel()
        connection.close()


def send(word, only=None):
    """Tell the browsers that are on, or only one. Return how many push services took it. A failure is never raised.

    0 leaves the reminder to the notification of the system, which also covers an answer that was lost.
    """
    state = read()
    browsers = [b for b in state["browsers"] if only in (None, b["endpoint"])] if state else []
    taken, gone, program = 0, [], ""
    if browsers:
        try:
            program, messages = node(state, key=state["key"], public=state["public"], browsers=browsers, text=word)
        except ValueError:
            messages = []
        for browser, message in zip(browsers, messages):
            with contextlib.suppress(OSError, ValueError, http.client.HTTPException):
                status = message and post(browser["endpoint"], message)
                taken += status in range(200, 300)
                gone += [browser] * (status in (404, 410))
        # A reminder that was shown must not come again because this file cannot be written.
        with contextlib.suppress(OSError), store.locked(path()):
            # It may have been turned off, or on again with other keys, in the meantime.
            if now := read():
                # Node may have moved. The hourly run cannot find it by itself, so a test on the page repairs that.
                keep(dict(now, node=program or now["node"], failed="" if taken else word, browsers=[b for b in now["browsers"] if b not in gone]))
    return taken


def keep(state):
    """Save what is left. Without a browser the key goes too."""
    if state["browsers"]:
        maintenance.save(path(), state)
    else:
        path().unlink(missing_ok=True)


# ---- what the page asks for ----

def page(endpoint):
    """Say whether this browser is on and how many others are. failed: the word of the last message, when no service took it."""
    state = read() or dict(browsers=[], failed="")
    here = sum(b["endpoint"] == endpoint for b in state["browsers"])
    return dict(on=bool(here), others=len(state["browsers"]) - here, failed=state["failed"])


def key():
    """Return the public key. The first click makes the pair."""
    with store.locked(path()):
        state = read()
        if not state:
            program, made = node(None)
            state = dict(made, node=program, failed="", browsers=[])
            maintenance.save(path(), state)
    return dict(key=state["public"])


def on(given, made_with):
    """Turn on a browser. given: its subscription. made_with: the public key that it was made with."""
    try:
        browser = dict(endpoint=given["endpoint"], **{name: given["keys"][name].rstrip("=") for name in ("p256dh", "auth")})
        if not (ENDPOINT.fullmatch(browser["endpoint"]) and re.fullmatch(r"B[\w-]{86}", browser["p256dh"], re.ASCII) and re.fullmatch(r"[\w-]{22}", browser["auth"], re.ASCII)):
            raise ValueError
    except (KeyError, TypeError, AttributeError, ValueError):
        raise ValueError(WRONG) from None
    try:
        public(urlsplit(browser["endpoint"]).hostname)
    except OSError:
        raise ValueError("The push service of this browser was not found, so nothing was turned on. Check your connection, then try again.") from None
    with store.locked(path()):
        state = read()
        if not state or state["public"] != made_with:
            raise ValueError("Reminders were turned off in the meantime. Turn them on again.")
        others = [b for b in state["browsers"] if b["endpoint"] != browser["endpoint"]]
        if len(others) >= BROWSERS:
            raise ValueError("Ten browsers get reminders already. Turn them off everywhere, then turn on those that you use.")
        keep(dict(state, browsers=[*others, browser]))
    return page(browser["endpoint"])


def test(endpoint):
    """Send a test to this browser only."""
    if not send(TEST, endpoint):
        raise ValueError("The push service did not take the test. Until it takes a message, your system shows the notifications.")
    return page(endpoint)


def off(endpoint="", everywhere=False):
    """Turn off this browser, or all of them. The key goes with the last one."""
    with store.locked(path()):
        state = read() or dict(browsers=[])
        keep(dict(state, browsers=[b for b in state["browsers"] if not everywhere and b["endpoint"] != endpoint]))
    return page(endpoint)
