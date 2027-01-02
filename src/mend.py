"""Find broken note files in the data repository, and bring one back from its last valid revision when the user says so."""
import json
import re

import brain
import digest
import portability
import store

LOOKED_UP = 20
# A newer state of a broken file counts as readable only when its last change is named. Any of these may mean a deletion.
GOES = ("forget", "reject", "rollback", "undo", "restore")
KNOWN = {*portability.REQUIRED, *portability.OPTIONAL, "id", "history"}
STRUCTURE, OTHER_ID, TWICE, PLACE, FORMAT = ("broken structure", "the ID in the file is not the one in its name", "double ID",
                                             "a note at a wrong path", "a format that this version does not know")


def parsed(text):
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        return None


def top_level(text):
    """Return the field names of a note file, also of one that is cut off. The program writes each on its own line."""
    row = parsed(text)
    return set(row) if isinstance(row, dict) else set(re.findall(r'^  "([^"\\]*)":', text, re.MULTILINE))


def latest(text):
    """Return the revision that a broken file says it has, and the name of the change that made it, as far as both can be read."""
    row = parsed(text)
    found = row.get("revision") if isinstance(row, dict) else next(iter(re.findall(r'^  "revision": (\d{1,9}),?$', text, re.MULTILINE)), None)
    revision = int(found) if isinstance(found, str) else found if type(found) is int else None
    changes = re.findall(r'^      "action": "([a-z_]{1,40})",\n(?:      "[a-z]+": "[^\n]*",\n)*      "before": \{\n        "revision": (\d{1,9}),', text, re.MULTILINE)
    return revision, {int(number) + 1: action for action, number in changes}


def unclear(text, valid):
    """Say why a broken state must not give way to an older valid one, or return ""."""
    if text == store.UNREADABLE:
        return "The file is no text, so nobody can tell what it held."
    if re.search(r"^(<<<<<<<|>>>>>>>)( |$)", text, re.MULTILINE):
        return "Two versions were merged into this file. Choose between them by hand."
    fields, before = top_level(text), json.loads(valid)
    if fields - KNOWN - set(before):
        return "The file has fields that this version does not know. Update second-brain-github before you change it."
    if isinstance(parsed(text), dict):
        # An accident cuts a file or breaks its JSON. A known field with another type is how a newer version would look.
        return "The file is whole, and a field has a form that this version does not know. A newer version may have written it."
    revision, changes = latest(text)
    if not revision:
        return "The file no longer says its revision, so nobody can tell what it held."
    newer = [changes.get(n, "") for n in range(before["revision"] + 1, revision + 1)]
    if not before.get("deleted_at") and ("deleted_at" in fields or any(a in GOES for a in newer)):
        return "The note may have been deleted after its last valid revision."
    if revision < before["revision"]:
        return "The file says that it is older than its last valid revision."
    if not all(newer):
        return "The file holds a later change that cannot be read in full. It may have been a deletion."
    return ""


def last_valid(snapshot, path):
    """Return (text, day) of the last valid state of a broken file, or the reason why there is no clear one."""
    past, broken = store.earlier(snapshot, path), []
    if not past or past[0][1] != store.blob_sha(snapshot.files[path]) and snapshot.files[path] != store.UNREADABLE:
        return None, "The history of this file could not be matched with it."
    for day, sha in past:
        if not sha:
            return None, "The note was deleted for good before this file came back."
        text = store.fetch_blobs(snapshot.repo, {sha: 0})[sha]
        if store.note_in(path, text):
            reason = next(filter(None, (unclear(t, text) for t in broken)), "")
            return (None, reason) if reason else ((text, day), "")
        broken.append(text)
    return None, "No valid revision was found in the last changes of this file."


def restored(text):
    """Return a file as it comes back. An instruction has to be confirmed again, as after an undo."""
    row = json.loads(text)
    return store.dump({k: v for k, v in row.items() if k != "approved"}) if "approved" in row else text


def lost(text, valid):
    """Return the lines that only the broken file has."""
    known = set(valid.splitlines())
    return [line for line in text.splitlines() if line.strip() and line not in known]


def described(path, text, found):
    valid, day = found
    row = json.loads(valid)
    return dict(id=row["id"], last_valid=dict(revision=row["revision"], changed=day[:10]),
                would_lose=f"{len(lost(text, valid))} lines that only the broken file has",
                **(dict(in_trash=True) if row.get("deleted_at") else {}),
                **(dict(instruction="switched off until you confirm it again") if "approved" in row else {}))


def scan(snapshot, only=""):
    """Return what is wrong with the note files, each with its last valid state where there is a clear one. Writes nothing."""
    files = store.tree_files(snapshot)
    places = {k: path for k in snapshot.entries if (path := store.entry_path(k)) in files} if snapshot.format == 2 else {}
    strays = [p for p in files if p.startswith("entries/") and p.endswith(".json") and not store.tracked(p)][:LOOKED_UP]
    texts = store.fetch_blobs(snapshot.repo, {files[p]["sha"]: files[p].get("size", 0) for p in strays}) if strays else {}
    texts = {**{p: snapshot.files[p] for p in snapshot.skipped}, **{p: texts[files[p]["sha"]] for p in strays}}
    named, problems, clear = {}, [], {}
    for path, text in texts.items():
        row = parsed(text)
        if isinstance(row, dict) and isinstance(row.get("id"), str) and re.fullmatch("[0-9a-f]{32}", row["id"]):
            named.setdefault(row["id"], []).append(path)
    for path, text in sorted(texts.items()):
        row, item, key = parsed(text), dict(file=path), next((k for k, paths in named.items() if path in paths), None)
        own = bool(key) and store.entry_path(key) == path
        if key and not own and (key in places or len(named[key]) > 1 or store.entry_path(key) in texts):
            problems.append(dict(item, id=key, problem=TWICE, advice="Two files hold this ID. Compare them on GitHub, and remove the wrong one."))
        elif path in strays:
            problems.append(dict(item, **(dict(id=key) if key else {}), problem=PLACE, advice="Look at it on GitHub. Nothing reads it there."))
        elif snapshot.format == 1:
            problems.append(dict(item, problem=STRUCTURE, advice="The original format does not read this file."))
        elif isinstance(row, dict) and not own and "id" in row:
            problems.append(dict(item, problem=OTHER_ID, advice="Look at it on GitHub. It may be a copy of another note."))
        elif isinstance(row, dict) and set(row) - KNOWN:
            problems.append(dict(item, problem=FORMAT, advice="Update second-brain-github. The file is not damaged for all this version can tell."))
        elif only and only != path[-37:-5] or not only and len(clear) >= LOOKED_UP:
            problems.append(dict(item, id=path[-37:-5], problem=STRUCTURE, advice=f"Look at it alone: cli.py check_notes --restore {path[-37:-5]}"))
        else:
            found, why = last_valid(snapshot, path)
            # Without a clear state it still took the time to look, so it counts too.
            clear[path] = found
            problems.append(dict(item, problem=STRUCTURE, **(dict(described(path, text, found), advice=f"cli.py check_notes --restore {path[-37:-5]}")
                                                             if found else dict(id=path[-37:-5], advice=why))))
    if snapshot.format == 1:
        ids = [r["id"] for r in json.loads(snapshot.files[store.INDEX])]
        problems += [dict(file=store.INDEX, id=key if re.fullmatch("[0-9a-f]{32}", key) else "not valid", problem=TWICE, advice="Fix it on GitHub, before you save or convert.")
                     for key in sorted({i for i in ids if ids.count(i) > 1})]
    return problems, clear


def check_notes(restore="", agree=None):
    """Report broken note files. restore: the ID of one to bring back, after agree(preview, question) says yes."""
    if store.WRITER.get() == store.CLIENT:
        raise ValueError("Only the user can repair a note, on the command line.")
    if restore and not re.fullmatch("[0-9a-f]{32}", restore):
        raise ValueError("Name the note by its ID.")
    snapshot = store.load()
    problems, clear = scan(snapshot, restore)
    if not restore:
        return dict(notes=len(snapshot.entries), problems=problems, status="Nothing was changed." if problems else "Every note file is in order.")
    path = store.entry_path(restore)
    item = next((p for p in problems if p["file"] == path), None)
    if not item:
        raise ValueError("This note is not broken, or it is not in the repository. Nothing was changed.")
    if not clear.get(path):
        raise ValueError(f"{item['advice']} Nothing was changed.")
    valid = restored(clear[path][0])
    row = json.loads(valid)
    # The words may have been saved again while this note could not be read.
    brain.refuse_duplicate(snapshot, {}, dict(row, deleted_at="broken"), row)
    # A mark in the broken file counts too, because the text that it lost can be what waits.
    hidden = digest.is_held(row) or digest.HELD in snapshot.files[path] or brain.digests.text_withheld(snapshot, row)
    lines = lost(snapshot.files[path], clear[path][0])
    preview = dict({k: v for k, v in item.items() if k != "advice"}, comes_back=digest.HELD_TEXT if hidden else " ".join(row["text"].split())[:200], **store.mark(row),
                   lost_lines=[digest.HELD_TEXT] if hidden and lines else [line[:200] for line in lines[:40]],
                   **(dict(more_lost_lines=len(lines) - 40) if len(lines) > 40 and not hidden else {}))
    if not agree(preview, "Bring this revision back?"):
        return dict(status="Nothing was changed.")
    # On top of exactly what the preview was made from, so anything saved in the meantime stops it.
    store.replace_broken(snapshot, path, valid)
    return dict(id=restore, revision=row["revision"], status="restored in a new commit. The broken file stays in the Git history.")
