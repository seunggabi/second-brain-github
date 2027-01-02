"""Write the notes of chosen projects to one encrypted page that a phone can search without a network. Only for a person at a terminal.

Nothing is sent. The person brings the file to the phone, and nobody can take back a copy that was handed out.
"""
import base64
import getpass
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from datetime import date, timedelta
from pathlib import Path

import brain
import digest
import guard
import organize
import privacy
import share
import store

ROUNDS, DAYS, LEAST = 600_000, 365, 12
MARK = b"<!doctype html>\n<!-- second-brain phone copy -->\n"
OUT = ("Never in it: notes in the trash, held or listed for a review, drafts, outdated and manual-only notes, digests, descriptions of projects, projects that hooks.json "
       "leaves out, and anything that looks like a password or a key.")
GONE = ("A copy that was handed out cannot be called back. A later deletion or exclusion does not reach it, and the end date is a check in the "
        "page: somebody with the passphrase can get around it. Delete the file on each device where you put it.")


def chosen(snapshot, projects):
    """Return the notes that go into the copy, newest first, as the page shows them."""
    names = {brain.named_project(snapshot, p): p for p in projects}
    rows, found, on = [], set(), brain.today()
    for row in organize.permitted(snapshot).values():
        inside = [p for p in brain.projects_of(row) if p in names]
        if (not inside or row["status"] not in ("active", "canonical") or not brain.is_current(row, on) or row.get("manual_only")
                or digest.LISTED in row["tags"] or digest.is_digest(row) or any(store.DESCRIBES.match(t) for t in row["tags"])):
            continue
        found.update(inside)
        tags = [t for t in row["tags"] if not digest.RESERVED.match(digest.fold(t)) and not guard.find(t)]
        rows.append(dict(title=organize.title(row), text=guard.redact(row["text"]), projects=[guard.redact(p) for p in inside], tags=tags,
                         changed=digest.changed_on(row), until=row.get("valid_until") or "", others=store.from_others(row)))
    if missing := [p for name, p in names.items() if name not in found]:
        # One answer for all reasons, because another would tell that a project is left out.
        raise ValueError(f"No note can be copied from: {', '.join(missing)}. Look at the names with list_projects. Nothing was written.")
    return sorted(rows, key=lambda r: (r["changed"], r["title"], r["text"]), reverse=True)


def seal(passphrase, about, rows):
    work = json.dumps(dict(passphrase=passphrase, about=json.dumps(about), text=json.dumps(rows, ensure_ascii=False)))
    try:
        program = shutil.which(store.program("node"))
        if not program:
            raise OSError
        done = subprocess.run([program, str(Path(__file__).with_name("phone_seal.cjs"))], input=work.encode(), capture_output=True,
                              timeout=60, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        sealed = json.loads(done.stdout)
        if not all(re.fullmatch(r"[A-Za-z0-9+/]+=*", sealed[k]) for k in ("salt", "iv", "data")) or json.loads(sealed["about"]) != about:
            raise ValueError
        return sealed
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        # The cause could repeat the input, which holds the passphrase and the notes.
        raise ValueError("Node.js did not answer, and it encrypts the copy. Nothing was written.") from None


def page(sealed):
    """Return the file. The notes are only in it as encrypted bytes, and the policy allows no other script and no address."""
    text = Path(__file__).with_name("phone_copy.html").read_text("utf-8")
    for name in ("script", "style"):
        inside = re.search(f"<{name}>(.*?)</{name}>", text, re.DOTALL)[1]
        text = text.replace(f"{{{name}}}", "sha256-" + base64.b64encode(hashlib.sha256(inside.encode()).digest()).decode())
    return text.replace("{sealed}", json.dumps(sealed)).encode()


def ours(path):
    """Refuse a place where something else would be lost."""
    if not path.parent.is_dir():
        raise ValueError(f"The folder {path.parent} does not exist.")
    if path.suffix.lower() != ".html":
        raise ValueError("Choose a file name that ends in .html, so that a browser opens it.")
    if path.is_symlink() or path.exists():
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"{path} is no file of this command. Choose another name.")
        with path.open("rb") as file:
            if file.read(len(MARK)) != MARK:
                raise ValueError(f"{path} exists and is no earlier copy for a phone. Choose another name.")


def put(path, data):
    """Replace the file in one step, so that a stopped run leaves the earlier copy whole."""
    handle, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
        ours(path)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def preview(rows, path, ends):
    lines = [f"{r['changed']}  {', '.join(r['projects'])}: {r['title']}" + (" (written by someone else)" if r["others"] else "")
             + (f" (look again, it holds: {', '.join(held)})" if (held := privacy.kinds(r["text"])) else "") for r in rows]
    size = len(json.dumps(rows, ensure_ascii=False).encode()) * 4 / 3 / 1000
    return "\n".join(("", *(share.visible(line) for line in lines), "", f"{len(rows)} notes, about {size + 10:.0f} KB, encrypted, to {path}",
                      f"The page opens until {ends} and says from which day it is.", OUT, GONE))


def phone_copy(projects, file, days=30):
    share.person()
    if not 1 <= days <= DAYS:
        raise ValueError(f"--days must be 1 to {DAYS}.")
    path = Path(file).expanduser().absolute()
    ours(path)

    def read():
        snapshot = store.load()
        store.require_complete(snapshot)
        return chosen(snapshot, projects)

    rows, made = read(), date.fromisoformat(brain.today())
    ends = (made + timedelta(days=days)).isoformat()
    print(preview(rows, path, ends))
    if not share.agreed("Write exactly these notes to the file?"):
        return dict(status="Nothing was written.")
    passphrase = getpass.getpass(f"A new passphrase for the file, {LEAST} characters or more (not shown, not kept): ")
    if len(passphrase) < LEAST:
        raise ValueError(f"The passphrase needs {LEAST} characters or more. Nothing was written.")
    if getpass.getpass("The same again: ") != passphrase:
        raise ValueError("The two passphrases differ. Nothing was written.")
    if read() != rows:
        raise store.Conflict("Your notes changed since the preview, so nothing was written. Run the command again.")
    put(path, page(seal(passphrase, dict(made=made.isoformat(), ends=ends, rounds=ROUNDS), rows)))
    return dict(status="The copy is written. Nothing was sent.", file=str(path), notes=len(rows), ends=ends, note=GONE)
