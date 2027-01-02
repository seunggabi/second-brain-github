"""Read an export of one note per line a line at a time, so that a large one is checked without being in memory as a whole."""
import contextlib
import hashlib
import io
import json
import re
from pathlib import Path

import portability


class Broken(ValueError):
    """The file is no valid JSON, or no text. line: where."""

    def __init__(self, line, text=True):
        super().__init__("This file is not valid JSON.")
        self.line, self.text = line, text


def opened(source):
    return contextlib.nullcontext(io.BytesIO(source)) if isinstance(source, bytes) else Path(source).open("rb")


def header(source):
    """Return the header line of such a file, or None for any other file."""
    with opened(source) as file:
        try:
            found = json.loads(file.readline().decode("utf-8-sig"))
        except (ValueError, RecursionError):
            return None
    return found if isinstance(found, dict) and found.get("format") == portability.KIND and "notes" not in found else None


def rows(source):
    """Yield (line number, note). A line that is no JSON is reported after the last line, because text that cannot be read counts first."""
    broken = None
    with opened(source) as file:
        file.readline()
        for number, line in enumerate(file, 2):
            try:
                text = line.decode("utf-8")
            except UnicodeDecodeError:
                raise Broken(number, text=False) from None
            if broken or not text.strip():
                continue
            try:
                row = json.loads(text)
            except (ValueError, RecursionError):
                broken = number
                continue
            yield number, row
    if broken:
        raise Broken(broken)


def summed(source, keep=None):
    """Return (count, checksum) of the notes, as portability.canonical orders them. keep: a list that gets every note.

    The checksum is None when the lines are in another order than an export writes them, or nested too deeply for one.
    """
    checksum, last, count = hashlib.sha256(b"["), "", 0
    for _, row in rows(source):
        if keep is not None:
            keep.append(row)
        key = portability.note_order(row)
        if checksum and key < last:
            checksum = None
        if checksum:
            try:
                checksum.update(b"," * bool(count) + json.dumps(row, sort_keys=True, separators=(",", ":")).encode())
            except RecursionError:
                checksum = None
        last, count = key, count + 1
    if checksum:
        checksum.update(b"]")
    return count, checksum and checksum.hexdigest()


def judged(numbered):
    """Yield (line, position, note, its ID in the report or None, why it is refused or None, whether a well-formed note has its ID)."""
    seen = {}
    for position, (line, row) in enumerate(numbered, 1):
        key = row.get("id") if isinstance(row, dict) else None
        if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key) or key in seen:
            yield line, position, row, None, "missing, invalid or repeated id", isinstance(key, str) and seen.get(key, False)
            continue
        reason = portability.note_problem(row)
        seen[key] = not reason
        yield line, position, row, key, reason or portability.refusal(row), not reason
