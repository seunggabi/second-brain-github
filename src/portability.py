"""Export every note to one file, import such a file into a repository and undo an import."""
import hashlib
import json
import os
import re
import tempfile
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import get_args

import brain
import digest
import evidence
import guard
import limits
import organize
import profiles
import sources
import store

KIND = "second-brain-github-export"
VERSION = 1
# Format 1 already sends this much in one commit, and it must upload within the 60 second timeout in store.api.
BATCH_BYTES = store.V1_LIMIT
BATCH_NOTES = 200
# How often one note can be shared.
SHARES = 50


def note_order(note):
    return str(note.get("id")) if isinstance(note, dict) else ""


def canonical(notes):
    return json.dumps(sorted(notes, key=note_order), sort_keys=True, separators=(",", ":")).encode()


def export_notes(path, overwrite=False):
    """Write all notes with their trash state, history and links. Only the owner can read the file.

    A path ending in .jsonl gets a header line and then one note per line.
    """
    import readers

    snapshot = store.load()
    store.require_complete(snapshot)
    if snapshot.format == 1 and len(json.loads(snapshot.files[store.INDEX])) != len(snapshot.entries):
        raise ValueError("memories.json contains duplicate IDs. Fix them before exporting.")
    notes = sorted(snapshot.entries.values(), key=note_order)
    document = dict(format=KIND, version=VERSION, count=len(notes),
                    sha256=hashlib.sha256(canonical(notes)).hexdigest(), reader=readers.manifest(notes), notes=notes)
    path = Path(path)
    if not path.parent.is_dir():
        raise ValueError(f"The folder {path.parent} does not exist.")
    handle, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            if path.suffix.lower() == ".jsonl":
                header = {k: v for k, v in document.items() if k != "notes"}
                file.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in [header, *notes])
            else:
                file.write(store.dump(document))
        refused = read(temporary)[1]
        if not overwrite:
            # Claiming the name first also protects a file that appears while the notes are loading.
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        os.replace(temporary, path)
    except FileExistsError:
        raise ValueError(f"{path} already exists. Choose another name or pass --overwrite.") from None
    finally:
        Path(temporary).unlink(missing_ok=True)
    return dict(file=str(path), count=len(notes), sha256=document["sha256"],
                refused=[dict(id=k, reason=r) for k, r in refused.items()])


# ---- validation: one malformed note would break every later read of the repository ----

def is_text(value):
    return isinstance(value, str) and bool(value.strip()) and bool(value.encode())


def is_day(value):
    return isinstance(value, str) and brain.day(value, "Date") == value


def is_time(value):
    return isinstance(value, str) and value.isascii() and bool(datetime.fromisoformat(value))


def is_stamp(value):
    """A history time skips the secret scan, and fromisoformat ignores extra digits that could hide a card number."""
    return is_time(value) and bool(re.fullmatch(
        r"\d{4}-\d\d-\d\d(T\d\d:\d\d:\d\d(\.\d{1,6})?(Z|[+-]\d\d:\d\d)?)?", value))


def is_tags(value):
    return isinstance(value, list) and all(map(is_text, value)) and brain.clean_tags(value) == value


def is_links(value):
    return isinstance(value, list) and all(
        isinstance(e, dict) and set(e) == {"target", "type"} and isinstance(e["target"], str)
        and e["type"] in get_args(brain.LINKS) for e in value)


def is_shared(value):
    """Tell whether these are marks that share.py writes."""
    forms = dict(id=r"[0-9a-f]{32}", to=profiles.NAME, repo=r"[\w-]+/[\w.-]+", content=r"([0-9a-f]{64})?")
    return isinstance(value, list) and 0 < len(value) <= SHARES and all(
        isinstance(m, dict) and {*forms, "at", "number"} <= set(m) <= {*forms, "at", "number", "ended"}
        and type(m["number"]) is int and m["number"] > 0 and all(isinstance(v, str) for k, v in m.items() if k != "number")
        and all(re.fullmatch(form, m[k], re.ASCII) for k, form in forms.items()) and len(m["repo"]) <= 200
        and is_stamp(m["at"]) and is_stamp(m.get("ended", m["at"])) for m in value)


def is_history(value):
    return isinstance(value, list) and len(value) <= 50 and all(
        isinstance(h, dict) and {"action", "at", "before"} <= set(h) <= {"action", "at", "before", *store.SIGNED}
        and store.is_signature(h) and isinstance(h["before"], dict)
        and isinstance(h["action"], str) and re.fullmatch(r"[a-z_]{1,40}", h["action"]) and is_stamp(h["at"])
        for h in value)


REQUIRED = dict(revision=lambda v: type(v) is int and v > 0, project=is_text, text=is_text, tags=is_tags,
                status=lambda v: v in ("active", "canonical", "draft", "deprecated"), links=is_links,
                created_at=is_time)
OPTIONAL = dict(updated_at=is_time, deleted_at=is_time, source=is_text, source_checksum=is_text,
                from_others=lambda v: v is True, manual_only=lambda v: v is True, kept_as=lambda v: isinstance(v, str) and bool(re.fullmatch(r"[a-z]{24}", v)), task=lambda v: v in brain.TASKS,
                due=is_day, due_time=lambda v: brain.tasks.is_clock(v), repeat=lambda v: brain.tasks.is_repeat(v), valid_from=is_day, valid_until=is_day, snoozed_until=is_day,
                approved=lambda v: isinstance(v, str) and bool(re.fullmatch(r"[0-9a-f]{64}", v)), shared=is_shared)


def problem(row, rules):
    """Name the first field that is wrong, without quoting it."""
    if set(row) - set(rules) - set(OPTIONAL):
        return "unknown field"
    for name, rule in {**rules, **OPTIONAL}.items():
        if name not in row and name in OPTIONAL:
            continue
        try:
            valid = name in row and rule(row[name])
        except ValueError:
            valid = False
        if not valid:
            return f"missing or invalid {name}"
    if row.get("valid_from") and row.get("valid_until") and row["valid_until"] <= row["valid_from"]:
        return "invalid valid_until, it must be after valid_from"


def note_problem(note):
    found = problem(note, dict(REQUIRED, id=is_text, history=is_history))
    if found:
        return found
    for item in note["history"]:
        if found := problem(item["before"], REQUIRED):
            return f"{found} in its history"
    if any(e["target"] == note["id"] for s in states(note) for e in s["links"]):
        return "invalid links, one points to itself"


def parse(text):
    """Read either layout. The content decides, so a renamed file still works."""
    # Only "\n" ends a line. str.splitlines would also cut a note at U+2028, which JSON leaves unescaped.
    first, *rest = text.split("\n")
    try:
        header = json.loads(first)
    except ValueError:
        header = None
    if isinstance(header, dict) and header.get("format") == KIND and "notes" not in header:
        return dict(header, notes=[json.loads(line) for line in rest if line.strip()])
    return json.loads(text)


WRONG_COUNT = "The note count does not match. The file is incomplete or was changed."
WRONG_SUM = "The checksum does not match. The file is damaged or was changed."


def read(path, compose=True):
    """Return the well-formed notes by ID, and why each note that cannot be imported is refused.

    path: a file, or its bytes.
    """
    import backup_lines

    checksum = None
    try:
        if document := backup_lines.header(path):
            document["notes"] = []
            checksum = backup_lines.summed(path, document["notes"])[1]
        else:
            document = parse((path if isinstance(path, bytes) else Path(path).read_bytes()).decode("utf-8-sig"))
    except (ValueError, RecursionError):
        raise ValueError("This file is not valid JSON.") from None
    if not isinstance(document, dict) or document.get("format") != KIND:
        raise ValueError("This file is not a second-brain-github export.")
    if document.get("version") != VERSION:
        raise ValueError("This export has an unknown version. Upgrade second-brain-github.")
    rows = document.get("notes")
    if not isinstance(rows, list) or document.get("count") != len(rows):
        raise ValueError(WRONG_COUNT)
    try:
        intact = document.get("sha256") == (checksum or hashlib.sha256(canonical(rows)).hexdigest())
    except RecursionError:
        intact = False
    if not intact:
        raise ValueError(WRONG_SUM)
    found, notes, refused = {}, {}, {}
    for number, row in enumerate(rows, 1):
        key = row.get("id") if isinstance(row, dict) else None
        if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key) or key in found:
            refused[f"note {number}"] = "missing, invalid or repeated id"
        else:
            found[key] = row
    for key, row in found.items():
        reason = note_problem(row)
        if not reason:
            notes[key] = unapproved(row)
            reason = refusal(row)
        if reason:
            refused[key] = reason
    return store.compose_projects(notes) if compose else notes, refused


# ---- import ----

def states(note):
    return [note, *(h["before"] for h in note["history"])]


# How the reason of a note begins that is whole and was refused by the secret filter.
FILTERED = "looks like it contains a "


def refusal(note):
    """Explain why a note cannot be stored. store.mutate rejects a whole commit and does not look at history."""
    if (len(note["text"].encode()) > store.NOTE_LIMIT or max(len(note["project"]), len(note.get("source", ""))) > 200
            or len(store.dump(note).encode()) > store.NOTE_LIMIT * 5):
        return "too large"
    texts = {text for state in states(note) for text in store.written_text(state, {})}
    texts.update(h[k] for h in note["history"] for k in ("action", "client", "reason") if k in h)
    kinds = sorted({kind for text in texts for kind in guard.find(text)})
    return f"{FILTERED}{', '.join(kinds)}" if kinds else None


def about_refused(key, reason, note=None):
    """Return what a report says about a refused note, so that the user can find it. Never its text, and no project that may say too much."""
    if not note:
        return dict(id=key, reason=reason)
    project = digest.NOT_SHOWN if store.unsafe(note["project"]) else note["project"]
    try:
        # Written anew, because a fraction of a second or of a zone in the file can hold any digits.
        made = dict(created_at=datetime.fromisoformat(note["created_at"]).astimezone(timezone.utc).isoformat(timespec="seconds"))
    except (TypeError, ValueError, OverflowError):
        made = {}
    return dict(id=key, project=project, **made, reason=reason)


def unapproved(note):
    """A file must not switch a standing instruction on, neither now nor through a later undo.

    Nor can it mark a note as one that the user keeps, unless its history says so by itself.
    """
    def drop(state):
        return {k: v for k, v in state.items() if k not in ("approved", "kept_as", "shared")}
    out = dict(drop(note), history=[dict(h, before=drop(h["before"])) for h in note["history"]])
    if "kept_as" in note and digest.kept_as_it_is(out):
        out["kept_as"] = digest.text_mark(out["text"])
    return out


def relink(note, targets):
    """Point links at new IDs, also in history because undo restores them. A target of None drops the link."""
    def fix(state):
        links = [dict(e, target=targets.get(e["target"], e["target"])) for e in state["links"]]
        return dict(state, links=[e for e in links if e["target"]])
    return dict(fix(note), history=[dict(h, before=fix(h["before"])) for h in note["history"]])


def matches(row, note, originals, lost):
    """Compare a stored note with the file, allowing for the link changes an import makes."""
    row = relink(evidence.reset(row), originals)
    kept = {e["target"] for state in states(row) for e in state["links"]}
    # The mark alone is no difference. The stored note keeps its own, see store.keep_fixed.
    unmarked = lambda n: {k: v for k, v in n.items() if k != "manual_only"}
    return unmarked(unapproved(row)) == unmarked(relink(note, {key: None for key in lost if key not in kept}))


# ---- tasks that would wait for themselves ----

CIRCLE_KEPT = "Some tasks wait for themselves, and no link of that circle can be left out here. They are imported as they are."


def circles(entries, keys):
    """Return the circles of prerequisites that these tasks are in, each as the set of its IDs. A task in the trash holds up none."""
    entries = {k: r for k, r in entries.items() if not r.get("deleted_at")}
    ahead = {k: [t for t in brain.tasks.prerequisites(r) if t in entries] for k, r in entries.items()}
    back, found = {}, []
    for k, needs in ahead.items():
        for t in needs:
            back.setdefault(t, []).append(k)

    def reach(edges, key):
        seen, edge = set(), [key]
        while edge:
            edge = [t for k in edge for t in edges.get(k, ()) if t not in seen and not seen.add(t)]
        return seen
    for key in keys:
        if ahead.get(key) and key in back and not any(key in c for c in found) and key in (down := reach(ahead, key)):
            found.append(down & reach(back, key))
    return found


def without_prerequisites(note, targets):
    cut = lambda state: dict(state, links=[e for e in state["links"] if e["type"] != "depends_on" or e["target"] not in targets])
    return dict(cut(note), history=[dict(h, before=cut(h["before"])) for h in note["history"]]) if targets else note


def chosen_links(values):
    """Read what --leave-out names: ID:TARGET, as the preview lists them under circular_links."""
    found = {tuple(v.split(":")) if isinstance(v, str) else None for v in values}
    if any(not v or len(v) != 2 for v in found):
        raise ValueError("Name a link to leave out as ID:TARGET, as the preview shows it.")
    return found


# ---- links that wait ----

# Another device can take the ID of a note that a stopped import did not bring yet. So a link is written only when its note is
# there. Until then it stands here: {ID of the stored note: dict(record, revision, links=[dict(target, type, expected, at)])}.
# target: the ID in the file. expected: see origin. at: {revision: place} of the states of the note that get the link.
WAITING = "imports/waiting.json"


def origin(note):
    """Return a checksum of what stays the same in a note through every edit, so that another note under its ID is told apart."""
    source = note.get("source") or ""
    # The same file or page can be read again with another date.
    known = source if source.startswith(("obsidian/", "notion/")) else note["created_at"]
    return hashlib.sha256(known.encode()).hexdigest()


def same_note(row, note):
    return origin(note) in map(origin, states(evidence.reset(row)))


def read_waiting(snapshot):
    text = read_file(snapshot, WAITING)
    try:
        found = json.loads(text or "{}")
        for item in found.values():
            if not (is_text(item["record"]) and type(item["revision"]) is int and all(
                    is_links([dict(target=e["target"], type=e["type"])]) and is_text(e["expected"])
                    and all(type(n) is int for n in e["at"].values()) for e in item["links"])):
                raise ValueError
        return found
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise ValueError(f"The list of waiting links {WAITING} is broken. Repair or delete it in the repository, then "
                         "try again. Without it, a few links of an import that stopped stay missing.") from None


def without_links(row, later, only=None):
    """Take the links to notes that come later out of a note. Return the note and these links.

    later: {ID: (ID in the file, origin)}. only: the links to take, as (target, type), instead of all to these notes.
    """
    found, goes = {}, lambda e: e["target"] in later and (only is None or (e["target"], e["type"]) in only)
    for state in states(row):
        for place, e in enumerate(state["links"]):
            if goes(e):
                key, expected = later[e["target"]]
                found.setdefault((key, e["type"]), dict(target=key, type=e["type"], expected=expected, at={}))["at"][str(state["revision"])] = place
    cut = lambda state: dict(state, links=[e for e in state["links"] if not goes(e)])
    return dict(cut(row), history=[dict(h, before=cut(h["before"])) for h in row["history"]]) if found else row, [*found.values()]


def with_links(row, item, targets):
    """Put the links that waited into the states that the file gave them, and into those that somebody made from the last one."""
    def fix(state):
        links, have = [*state["links"]], {(e["target"], e["type"]) for e in state["links"]}
        at = str(min(state["revision"], item["revision"]))
        for place, target, kind in sorted((e["at"][at], targets[e["target"]], e["type"]) for e in item["links"] if at in e["at"] and targets[e["target"]]):
            if (target, kind) not in have:
                links.insert(place, dict(target=target, type=kind))
        return dict(state, links=links)
    return dict(fix(row), history=[dict(h, before=fix(h["before"])) for h in row["history"]])


def strayed(row, note, foreign):
    """Return the links to foreign notes that an import by an older version wrote and that nobody changed since, as (target, type)."""
    later = [s for s in states(row) if s["revision"] >= note["revision"]]
    if all(s["revision"] != note["revision"] for s in later):
        return set()
    return {(e["target"], e["type"]) for e in note["links"] if e["target"] in foreign}.intersection(
        *({(e["target"], e["type"]) for e in s["links"]} for s in later))


def fingerprint(note):
    return hashlib.sha256(canonical([note])).hexdigest()


def receipt_path(notes):
    """Name the record of what importing these notes added. It lives in the repository, next to the notes."""
    return f"imports/{hashlib.sha256(canonical(list(notes.values()))).hexdigest()}.json"


def read_receipt(snapshot, path):
    """Return {id: fingerprint} of the notes an import added, or None if there is no record."""
    return (read_record(snapshot, path) or {}).get("added")


# How many of the last imports of one file can each be taken back alone.
RUNS_KEPT = 20


def read_file(snapshot, path):
    tree = store.api(f"repos/{snapshot.repo}/git/trees/{snapshot.head}?recursive=1")
    if tree.get("truncated"):
        raise ValueError("The repository has too many files. Nothing was changed.")
    for file in tree["tree"]:
        if file["path"] == path:
            return store.fetch_blobs(snapshot.repo, {file["sha"]: file.get("size", 0)})[file["sha"]]


def read_record(snapshot, path):
    """Return dict(added={id: fingerprint}, runs=[dict(run=its key, ids=what only this import added)]), or None if there is no record."""
    if (text := read_file(snapshot, path)) is None:
        return None
    try:
        record = json.loads(text)
        if not isinstance(record["added"], dict):
            raise ValueError
    except (ValueError, KeyError, TypeError, RecursionError):
        raise ValueError(f"The import record {path} is broken. Repair or delete it in the repository, then "
                         "try again. Without it, that import cannot be rolled back.") from None
    # Older versions write the record again without the runs. Then nobody can tell which import added what.
    runs = record.get("runs")
    whole = isinstance(runs, list) and all(isinstance(r, dict) and isinstance(r.get("run"), str) and isinstance(r.get("ids"), list)
                                           and all(isinstance(i, str) for i in r["ids"]) for r in runs)
    cuts = record.get("left_out")
    known = isinstance(cuts, list) and all(isinstance(c, list) and len(c) == 2 and all(isinstance(i, str) for i in c) for c in cuts)
    return dict(added=record["added"], runs=runs if whole else [], left_out=cuts if known else [])


def new_record(record, added, gone=(), run="", marks=None, left_out=()):
    """Return a record as a file, with these notes added by this run, and without those that are gone.

    marks: fingerprints of notes that an import added before and that have their links now. left_out: (ID, target) of prerequisites
    that the user left out, so that the next import of the file knows these notes.
    """
    kept = record or dict(added={}, runs=[])
    # A note that was deleted for good can come again, and then belongs only to the import that brought it last.
    runs = [dict(r, ids=[i for i in r["ids"] if i not in added and i not in gone]) for r in kept["runs"]]
    if run and added:
        own = next((r for r in runs if r["run"] == run), None) or dict(run=run, ids=[])
        own["ids"] += added
        runs = [*(r for r in runs if r is not own), own]
    runs = [r for r in runs if r["ids"]][-RUNS_KEPT:]
    cuts = sorted({*map(tuple, kept.get("left_out", ())), *left_out})
    return store.dump(dict(added={k: v for k, v in {**kept["added"], **(marks or {}), **added}.items() if k not in gone}, **(dict(runs=runs) if runs else {}), **(dict(left_out=cuts) if cuts else {})))


def first_batch(rows, most=None):
    batch, size = {}, 0
    for key, row in rows.items():
        size += len(store.dump(row).encode())
        if batch and (size > BATCH_BYTES or len(batch) == (most or BATCH_NOTES)):
            break
        batch[key] = row
    return batch


def start_of(note, snapshot):
    """Return the first words of a note for a report, but not those of a digest that may repeat a deleted note."""
    return brain.digests.WITHHELD if brain.digests.text_withheld(snapshot, note) else " ".join(note["text"].split())[:80]


@limits.bulk
def import_notes(path, apply=False, progress=None, copy_conflicts=True, provider="import", wrote=None, run="", keep=(), there=(), leave_out=()):
    """Compare an export with the repository. Write the missing notes only when apply is set.

    keep: IDs of notes deleted for good. A link to one stays, as it does after a purge.
    progress(written, total) is called after each commit. Each commit also records what it added for rollback_import.
    Without copy_conflicts, an existing ID or the same project and text is left alone, even if another computer added
    it during this import. wrote: a set that gets the ID of each note after its commit, also when the import stops.
    there: IDs of notes of the same folder that were imported before. Their waiting links are finished too.
    leave_out: prerequisites in a circle that are not imported, as ID:TARGET. Without them the tasks of a circle are not written.
    run: a key under which the record names what this import adds, so that rollback_import can take back only that.
    """
    notes, refusals = read(path)
    came, notes = notes, {key: evidence.reset(note) for key, note in notes.items()}
    unproven = {key for key, note in notes.items() if note != came[key]}
    # A copy's ID depends only on the note, so a repeated or resumed import finds the copy it already made.
    copies = {key: hashlib.sha256(canonical([note])).hexdigest()[:32] for key, note in notes.items()}
    if set(copies.values()) & set(notes):
        raise ValueError("This file contains conflicting IDs.")
    originals = {copy: key for key, copy in copies.items()}
    # Such a note may have been deleted for good before the export.
    missing = {e["target"] for n in notes.values() for s in states(n) for e in s["links"]} - set(notes) - set(refusals)
    written, receipt, given, remapped = {}, receipt_path(notes), sources.rules(), {}
    chosen, tasked = chosen_links(leave_out), any(brain.tasks.prerequisites(s) for n in notes.values() for s in states(n))
    if wrong := chosen - {(k, t) for k, n in notes.items() for t in brain.tasks.prerequisites(n)}:
        raise ValueError(f"The file has no such prerequisite: {':'.join(min(wrong))[:100]}. Nothing was imported.")
    linked = bool(there) or any(s["links"] for n in notes.values() for s in states(n))

    def screened(note, targets, key, snapshot):
        """Return a note as it is written, so that the preview says which ones will wait."""
        # A copy beside a stored note must not bring back into automatic recall what the user kept out of it.
        if snapshot.entries.get(note["id"], {}).get("manual_only"):
            note = dict(note, manual_only=True)
        return store.admit(dict(relink(note, targets), id=key), None, snapshot, store.OTHERS)

    def plan(snapshot):
        if snapshot.format == 1:
            raise ValueError(f"This repository uses the original format. {store.MIGRATE_HINT}")
        if sources.rules() != given:
            raise ValueError("The rules in sources.json changed during this import.")
        found = dict(new=[], identical=[], conflicting=[], refused=[
            dict(id=k, reason=r) for k, r in refusals.items() if k not in notes])
        lost = dict.fromkeys([*refusals, *missing])
        targets, pending = {**{k: None for k in lost if k in refusals or k not in snapshot.entries and k not in keep}, **{k: r["id"] for k, r in written.items()}}, []
        waiting = read_waiting(snapshot) if linked else {}
        record = linked and read_record(snapshot, receipt) or dict(added={}, left_out=())
        # A choice ends with its task: after a rollback the person is asked again.
        before = {(a, b) for a, b in record["left_out"] if any(
            i in record["added"] and (r := snapshot.entries.get(i)) and not r.get("deleted_at") for i in (a, copies.get(a)))}
        cuts = {}
        for a, b in chosen | before:
            cuts.setdefault(a, set()).add(b)
        given_up = lambda key, e: e["type"] == "depends_on" and e["target"] in cuts.get(originals.get(key, key), ())
        fresh = chosen - before - {(originals.get(k, k), e["target"]) for k, item in waiting.items() for e in item["links"]}
        waiting = {k: dict(item, links=[e for e in item["links"] if not given_up(k, e)]) for k, item in waiting.items()}
        # Read again on every retry. Earlier versions count, so an edited note does not come back.
        texts = set() if copy_conflicts else {
            (s["project"], s["text"]) for r in snapshot.entries.values() for s in states(r)}
        # A source can be in the file or already here, where it may be in the trash.
        known = replace(snapshot, entries={**notes, **snapshot.entries})
        for key, note in notes.items():
            if key in written:
                continue
            row, item = snapshot.entries.get(key), dict(id=key, project=note["project"], text=start_of(note, known))
            gaps = {*lost, *(e["target"] for e in waiting.get(key, dict(links=()))["links"])}
            # Without the list of waiting links, such as after somebody deleted it, a note can lack one and is still the same.
            if row and (record["added"].get(key) == fingerprint(row) or matches(row, whole := without_prerequisites(note, cuts.get(key)), originals, gaps) or matches(
                    brain.digests.unheld(row), brain.digests.unheld(whole), originals, gaps)):
                targets[key] = key
                found["identical"].append(item)
            elif copies[key] in snapshot.entries:
                targets[key] = copies[key]
                found["identical"].append(dict(item, new_id=copies[key]))
            elif row and not copy_conflicts:
                targets[key] = key
                found["identical" if row["text"] == note["text"] else "conflicting"].append(item)
            elif (note["project"], note["text"]) in texts:
                targets[key] = None
                found["identical"].append(item)
            elif not all(sources.allowed(provider, p, given) for s in states(note) for p in brain.projects_of(s)):
                targets[key] = None
                found["refused"].append(about_refused(key, sources.NOT_ALLOWED, note))
            elif key in refusals:
                targets[key] = None
                found["refused"].append(about_refused(key, refusals[key], note))
            else:
                targets[key] = copies[key] if row else key
                found["conflicting" if row else "new"].append(dict(item, new_id=copies[key]) if row else item)
                pending.append(key)
        foreign = {k for k, n in notes.items() if (row := snapshot.entries.get(k)) and not same_note(row, n)} if linked else set()
        # A note of a folder gets no copy, so a link to it has nowhere to go.
        targets.update({k: None for k in foreign if targets[k] == k} | {
            k: None for k, r in written.items() if (row := snapshot.entries.get(r["id"])) and not same_note(row, notes[k])})
        fixes, after, hopes = finish(snapshot, waiting, foreign, targets, {targets[k] for k in pending}, found)
        rows = {key: screened(notes[key], targets, targets[key], snapshot) for key in pending}
        found["removed_links"] = sum(len(notes[k]["links"]) - len(row["links"]) for k, row in rows.items())
        skipped = uncircled(snapshot, rows, fixes, hopes, targets, cuts, fresh, found) if tasked or hopes else {}
        for key in skipped.values():
            found["removed_links"] -= len(notes[key]["links"]) - len(rows.pop(key)["links"])
        for kind in ("new", "conflicting") if skipped else ():
            found[kind] = [item for item in found[kind] if item["id"] not in skipped.values()]
        # Such a link stays as it was, and waits if it waited.
        for key in [k for k in fixes if fixes[k] is None]:
            del fixes[key]
            if key in waiting:
                after[key] = waiting[key]
        if marked := len(unproven & rows.keys()):
            found["evidence_not_kept"] = marked
        if fixes:
            found["completed_notes"] = [*fixes]
        if held := [k for k, row in rows.items() if brain.digests.is_held(row)]:
            found["held"] = held
        return found, rows, fixes, after, skipped

    def uncircled(snapshot, rows, fixes, hopes, targets, cuts, fresh, found):
        """Leave out the chosen prerequisites and name what is circular after that. Return {ID: key} of the notes that are not written."""
        def merged():
            return {**snapshot.entries, **hopes, **fixes, **{row["id"]: row for row in rows.values()}}

        def edges(entries, rings):
            return [(k, t) for ring in rings for k in sorted(ring) for t in brain.tasks.prerequisites(entries[k]) if t in ring]
        entries, own = merged(), {row["id"]: key for key, row in rows.items()} | {k: originals.get(k, k) for k in hopes}
        name = lambda i: own.get(i) or originals.get(i, i)
        # An edit meanwhile can have opened the circle. Then the link that the user gave up is no longer in the way.
        if not written and (stale := fresh - {(name(k), name(t)) for k, t in edges(entries, circles(entries, own)) if k in own}):
            raise ValueError(f"This link is not in a circle any more: {':'.join(min(stale))}. Nothing was imported. Look at the preview again.")
        for key, gone in cuts.items():
            if key in rows:
                rows[key] = without_prerequisites(rows[key], {targets.get(t, t) for t in gone})
        entries = merged()
        rings = circles(entries, [*own, *fixes])
        if not rings:
            return {}
        whole = replace(snapshot, entries=entries)
        # A hidden note is never named or counted, so only the links between two that may be shown are.
        seen = organize.permitted(whole)

        def offered(k, t):
            """Tell whether the person sees this link and can leave it out: the file brings it, and it is not here yet."""
            return (k in seen and t in seen and name(k) in notes and name(t) in brain.tasks.prerequisites(notes[name(k)])
                    and t not in brain.tasks.prerequisites(snapshot.entries.get(k, dict(links=()))))
        # Nobody could open such a circle here, and a restore must not lose its notes.
        closed = [ring for ring in rings if not any(offered(k, t) for k, t in edges(entries, [ring]))]
        if closed:
            found["circle_kept"] = CIRCLE_KEPT
        rings = [ring for ring in rings if ring not in closed]
        inside, all_edges = set().union(*rings), edges(entries, rings)
        skipped = {row["id"]: key for key, row in rows.items() if row["id"] in inside}
        if named := [key for i, key in skipped.items() if i in seen]:
            found["dependency_cycles"] = named
        shown = [
            dict(id=name(k), text=start_of(entries[k], whole), target=name(t), target_text=start_of(entries[t], whole), can_leave_out=offered(k, t))
            for k, t in all_edges if k in seen and t in seen]
        if shown:
            found["circular_links"] = shown
        if inside - seen.keys():
            found["some_unavailable"] = True
        fixes.update({k: None for k in fixes if k in inside})
        return skipped

    def finish(snapshot, waiting, foreign, targets, coming, found):
        """Return the stored notes that get links now, and what waits after that. Each link is judged by this snapshot."""
        fixes, after, hopes = {}, dict(waiting), {}
        for key in (read_record(snapshot, receipt) or dict(added=()))["added"] if foreign else ():
            row, note = snapshot.entries.get(key), notes.get(originals.get(key, key))
            if row and note and same_note(row, note) and (bad := strayed(row, note, foreign)):
                fixes[key], gone = without_links(row, {t: (t, origin(notes[t])) for t, _ in bad}, bad)
                after[key] = dict(record=receipt, revision=row["revision"], links=[*after.get(key, dict(links=[]))["links"], *gone])
        mine = {*there, *targets, *copies.values()} - {None}
        for key in [k for k in after if k in mine]:
            row, item, goal = fixes.get(key) or snapshot.entries.get(key), after[key], {}
            if not row:
                del after[key]
                continue
            if not all(sources.allowed(provider, p, given) for p in brain.projects_of(row)):
                continue
            for e in item["links"]:
                target, now = e["target"], snapshot.entries.get(e["target"])
                if target in notes and origin(notes[target]) == e["expected"]:
                    goal[target] = targets[target]
                elif now and e["expected"] in map(origin, states(now)):
                    goal[target] = target
                if now and target not in goal or target in goal and goal[target] != target:
                    found.setdefault("remapped_links", []).append(dict(id=key, target=target, new_target=goal.get(target)))
            if all(e["target"] in goal and goal[e["target"]] not in coming for e in item["links"]):
                fixes[key] = with_links(row, item, goal)
                del after[key]
            else:
                hopes[key] = with_links(row, item, {e["target"]: goal.get(e["target"]) for e in item["links"]})
        return fixes, after, hopes

    def write(snapshot):
        found, rows, fixes, waiting, skipped = plan(snapshot)
        keys = {row["id"]: key for key, row in rows.items()}
        # A digest is hidden by what its sources are now, so it never comes before them.
        order = sorted(rows.values(), key=lambda r: max((r["created_at"] for s in states(r) for e in s["links"] if e["type"] == "drawn_from"), default=""))
        batch = first_batch({**fixes, **{row["id"]: row for row in order}})
        before = read_waiting(snapshot) if linked else {}
        # A note that did not fit keeps its entry for the next commit.
        waiting = {**{k: v for k, v in waiting.items() if k not in fixes or k in batch}, **{k: before[k] for k in fixes if k in before and k not in batch}}
        later = {i: (k, origin(notes[k])) for i, k in {**keys, **skipped}.items() if i not in batch}
        for key in batch.keys() & keys.keys():
            batch[key], links = without_links(batch[key], later)
            if links:
                waiting[key] = dict(record=receipt, revision=batch[key]["revision"], links=links)
        added = {key: fingerprint(row) for key, row in batch.items() if key in keys}
        files = {}
        for name in {receipt} if added else set():
            files[name] = new_record(read_record(snapshot, name), added, run=run)
        for key in batch.keys() & fixes.keys():
            name = (before.get(key) or dict(record=receipt))["record"]
            record = json.loads(files[name]) if name in files else read_record(snapshot, name)
            # An edited note stays one that a rollback keeps.
            if record and record["added"].get(key) == fingerprint(snapshot.entries[key]):
                files[name] = new_record(dict(runs=[], **record) if "runs" not in record else record, {}, marks={key: fingerprint(batch[key])})
        if batch and chosen:
            files[receipt] = new_record(read_record(snapshot, receipt) if receipt not in files else dict(dict(runs=[]), **json.loads(files[receipt])), {}, left_out=chosen)
        if batch and waiting != before:
            files[WAITING] = store.dump(waiting) if waiting else None
        return (found, {keys[i]: row for i, row in batch.items() if i in keys}, bool(batch)), batch, files

    if not apply:
        found = plan(store.load())[0]
    else:
        found, more, added = None, True, []
        try:
            while more:
                latest, batch, more = store.mutate(write, "Import memories", writer=store.OTHERS)
                found = found or latest
                remapped.update({(r["id"], r["target"]): r for r in latest.get("remapped_links", ())})
                written.update(batch)
                if wrote is not None:
                    wrote.update(row["id"] for row in batch.values())
                added += [item for item in latest["new"] if item["id"] in batch]
                if progress and batch:
                    progress(len(written), len(found["new"]) + len(found["conflicting"]))
        except limits.Deferred:
            # It says itself when to run again, and its time has to reach the caller.
            raise
        except (RuntimeError, ValueError) as error:
            if not written:
                raise
            raise RuntimeError(f"{error} The import stopped after {len(written)} notes. "
                               "Run the same import again to finish it, or roll it back.") from error
    if apply and not copy_conflicts:
        # Another computer can write between commits. The last plan lists every note that was not written here.
        first = {k: found[k] for k in ("removed_links", "held", "circle_kept") if k in found}
        found = dict(latest, new=added, **first)
    elif apply:
        # An edit during the import can close a circle, and then its tasks were not written either.
        found.update({k: latest[k] for k in ("dependency_cycles", "circular_links", "some_unavailable") if k in latest})
        for kind in ("new", "conflicting"):
            found[kind] = [item for item in found[kind] if item["id"] not in found.get("dependency_cycles", ())]
    if remapped:
        found["remapped_links"] = [*remapped.values()]
    summary = ", ".join(f"{len(found[k])} {k}" for k in ("new", "identical", "conflicting", "refused"))
    return dict(found, summary=summary, imported=len(written),
                status="done" if apply else "preview, nothing was written. Pass --apply to import")


# ---- rollback ----

def receipts_of(path):
    """Return the names of the records of importing this file. An import of mail names its record instead of a file."""
    if re.fullmatch(r"imports/[0-9a-f]{64}\.json", str(path)):
        return {str(path)}
    # Imports from before project names were composed have their record under the spelling in the file.
    return {receipt_path(read(path, compose)[0]) for compose in (True, False)}


LINKED = "another note links to it"


def needed(snapshot, doomed):
    """Return which of these notes must not go to the trash, because a note that stays links to them."""
    found = set()
    while more := {e["target"] for key, row in snapshot.entries.items()
                   if (key not in doomed or key in found) and not row.get("deleted_at") for e in row["links"]} & (set(doomed) - found):
        found |= more
    return found


def rollback_import(path, apply=False, run=""):
    """Move the notes that importing this file added to the trash. Writes only when apply is set.

    Only notes in the import's record are touched, and only if unchanged and no remaining note links to them.
    The record adds up every import of the file. run: the key of the only one to take back.
    path: the file, or what receipts_of returned for it.
    """
    receipts, moved, texts = path if isinstance(path, set) else receipts_of(path), set(), {}

    def plan(snapshot):
        records = {} if snapshot.format == 1 else {
            name: added for name in sorted(receipts) if (added := read_record(snapshot, name)) is not None}
        if not records:
            raise ValueError("There is no record that importing this file added notes here. Nothing was changed.")
        only = {i for record in records.values() for r in record["runs"] if r["run"] == run for i in r["ids"]}
        # After the last commit of this call nothing is left of the run either.
        if run and not only and not moved:
            raise ValueError("The record of this import no longer says which notes it added. It was taken back already, or an older version "
                             "of this program wrote the record since then. Nothing was changed.")
        doomed, kept = {}, {}
        for key, mark in (item for record in records.values() for item in record["added"].items()):
            row = snapshot.entries.get(key)
            if not row or row.get("deleted_at") or run and key not in only:
                continue
            # The stored file can still have the old spelling that the record was made from.
            if mark in (fingerprint(row), fingerprint(json.loads(snapshot.files[store.entry_path(key)]))):
                doomed[key] = row
            else:
                kept[key] = "changed since the import"
        for key in sorted(needed(snapshot, doomed)):
            del doomed[key]
            kept[key] = LINKED
        # Read here, because the rollback itself can move a source to the trash.
        for key, row in doomed.items():
            texts.setdefault(key, start_of(row, snapshot))
        return records, doomed, kept

    def write(snapshot):
        records, doomed, kept = plan(snapshot)
        rows = first_batch({k: store.revise(r, "rollback", deleted_at=store.now()) for k, r in doomed.items()})
        record = {name: new_record(found, {}, gone=rows) for name, found in records.items()}
        return (doomed, kept, set(rows)), rows, record

    if not apply:
        _, doomed, kept = plan(store.load())
    else:
        doomed, batch = {}, True
        while batch:
            latest, kept, batch = store.mutate(write, "Roll back an import")
            doomed = {**latest, **doomed}
            moved.update(batch)
    return dict(remove=[dict(id=k, project=r["project"], text=texts[k]) for k, r in doomed.items()],
                kept=[dict(id=k, reason=r) for k, r in kept.items()], removed=len(moved),
                summary=f"{len(doomed)} to move to the trash, {len(kept)} kept",
                status="done" if apply else "preview, nothing was written. Pass --apply to move them to the trash")
