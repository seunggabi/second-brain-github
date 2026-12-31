"""One request limit for every process that uses the same GitHub account, and one request for identical reads."""
import contextlib
import hashlib
import json
import os
import re
import tempfile
import threading
import time
from concurrent.futures import Future
from datetime import datetime
from pathlib import Path

import profiles

# A request waits this long at most, in total. A longer pause is reported instead, so nobody waits without knowing.
MAX_WAIT = 20
TRIES = 3
# GitHub resets its hourly limit within an hour, so a later time comes from a damaged file or a changed clock.
LONGEST = 3700

_lock = threading.Lock()
_running, _until, _writes = {}, {}, 0


class RateLimited(RuntimeError):
    """GitHub refused the request, so nothing was written. retry_at is the time in seconds since 1970."""

    def __init__(self, retry_at):
        self.retry_at = retry_at
        when = datetime.fromtimestamp(retry_at).astimezone().strftime("%Y-%m-%d %H:%M:%S %z")
        super().__init__(f"GitHub limits the requests of this account. Try again after {when}. Nothing was changed "
                         "by this request.")


def account(env):
    """Tell accounts apart without keeping their names or tokens."""
    return hashlib.sha256("\0".join(env.get(k) or "" for k in (
        "BRAIN_GH_USER", "GH_TOKEN", "GITHUB_TOKEN", "GH_CONFIG_DIR")).encode()).hexdigest()[:16]


def state_path(who):
    root = os.environ.get("BRAIN_CACHE_DIR") or Path.home() / ".cache" / "second-brain-github"
    return Path(root) / f"limit-{who}.json"


def paused_until(who):
    found = _until.get(who, 0)
    with contextlib.suppress(OSError, ValueError, TypeError, KeyError):
        found = max(found, float(json.loads(state_path(who).read_text("utf-8"))["until"]))
    return found if time.time() < found <= time.time() + LONGEST else 0


def pause(who, until):
    _until[who] = until
    if profiles.removed():
        return
    # Without the file, only this process knows about the pause.
    with contextlib.suppress(OSError):
        path = state_path(who)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        handle, temporary = tempfile.mkstemp(dir=path.parent)
        try:
            with os.fdopen(handle, "w") as file:
                json.dump(dict(until=until), file)
            os.replace(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)


def split(output):
    """Separate the headers that gh api --include prints from the body."""
    if not output.startswith(b"HTTP/"):
        return 0, {}, output
    head, _, body = output.replace(b"\r\n", b"\n", output.count(b"\r\n")).partition(b"\n\n")
    first, *lines = head.decode("latin-1").split("\n")
    fields = (line.partition(":") for line in lines)
    status = re.match(r"HTTP/\S+ (\d+)", first)
    return int(status[1]) if status else 0, {k.strip().lower(): v.strip() for k, _, v in fields}, body


def next_time(status, headers, body, failed):
    """Return when the account may ask again, or None, and whether the limit is why this request was refused."""
    def number(name):
        return int(headers[name]) if headers.get(name, "").isdecimal() else None

    spent = number("x-ratelimit-remaining") == 0
    refused = failed and (b'"RATE_LIMITED"' in body or status == 429 or status == 403 and (
        spent or number("retry-after") is not None or b"rate limit" in body.lower()))
    if not refused and not spent:
        return None, False
    if refused and number("retry-after") is not None:
        return time.time() + number("retry-after"), True
    if spent and number("x-ratelimit-reset"):
        return number("x-ratelimit-reset") + 1, refused
    # GitHub asks for at least a minute when it names no time.
    return (time.time() + 60 if refused else None), refused


def patient(who, send):
    """Call send() -> (answer, limited until or None, refused) and try again after a short pause."""
    waited = 0
    for attempt in range(TRIES):
        # No lock is held here: other requests of this process go on or report the pause themselves.
        while until := paused_until(who):
            wait = until - time.time()
            if waited + wait > MAX_WAIT:
                raise RateLimited(until)
            waited += max(wait, 0.01)
            time.sleep(max(wait, 0.01))
        answer, until, refused = send()
        if until:
            pause(who, until)
        if not refused:
            return answer
    raise RateLimited(until)


def shared(key, call):
    """Let identical reads that run at the same moment in this process use one request."""
    with _lock:
        # A read that started before a write must not answer one that started after it.
        key = (*key, _writes)
        waiting = _running.get(key)
        if not waiting:
            mine = _running[key] = Future()
    if waiting:
        return waiting.result()
    try:
        answer = call()
    except BaseException as error:
        # The deadline of one caller says nothing about the others.
        mine.set_exception(error if isinstance(error, Exception) else RuntimeError("The request was stopped. Retry."))
        raise
    else:
        mine.set_result(answer)
        return answer
    finally:
        with _lock:
            _running.pop(key, None)


def wrote():
    global _writes
    with _lock:
        _writes += 1
