"""Large changes by AI clients as pull requests in the data repository, when the user turned that on.

A proposal is a branch with ordinary note files and one pull request. Everything else reads the default branch only, so
nothing here is found before it is merged. GitHub keeps the state, and this computer only keeps the switch.
"""
import base64
import contextlib
import hashlib
import json
import re
import time
from datetime import datetime, timedelta, timezone

import activity
import contacts
import digest
import guard
import profiles
import store

PREFIX = "second-brain/proposal-"
WRITERS = ("ADMIN", "MAINTAIN", "WRITE")
ALWAYS = ("Move project", "Propose digest")
# What brain.py and organize.py call a change, and the title of its pull request.
TITLES = {"Edit several memories": "Edit several notes", "Undo a bulk change": "Undo a bulk change", "Rename tag": "Rename a tag",
          "Link memories": "Merge notes", "Unlink memories": "Unlink notes", "Undo memory change": "Undo a change",
          "Set up project": "Set up a project", "Undo a group of changes": "Undo a group of changes", "Move project": "Move a project", "Propose digest": "Add a digest"}
SHOWN, TEXT_CHARS, BODY_CHARS = 50, 1500, 50_000
# Opening one takes a few seconds, and an AI client does not wait for ever either.
LOCK_SECONDS = 30
# How far the clocks of two computers can be apart.
CLOCK = timedelta(minutes=5)
FORCED, BASE, MORE = "was replaced by a force push", "was pointed at another branch", "got more commits"
TWICE = "its links and its status changed together"
# These follow from a change and are no part of what was asked for.
DERIVED = ("id", "revision", "history", "created_at", "updated_at", "approved")

OPEN = """query($owner:String!,$name:String!,$ref:String!,$state:PullRequestState!){repository(owner:$owner,name:$name){
id visibility viewerPermission defaultBranchRef{name} ref(qualifiedName:$ref){id}
pullRequests(states:[$state],first:100,orderBy:{field:CREATED_AT,direction:DESC}){nodes{
id number title createdAt mergeable changedFiles headRefName headRefOid baseRefName isCrossRepository headRef{id target{oid}}
commits(first:1){totalCount nodes{commit{oid parents(first:1){totalCount nodes{oid}}}}}
timelineItems(itemTypes:[HEAD_REF_FORCE_PUSHED_EVENT],first:1){nodes{__typename}}}}}}"""
CREATE_REF = "mutation($input:CreateRefInput!){createRef(input:$input){ref{id}}}"
RESET_REF = "mutation($input:UpdateRefInput!){updateRef(input:$input){ref{id}}}"
DELETE_REF = "mutation($input:DeleteRefInput!){deleteRef(input:$input){clientMutationId}}"
CREATE = "mutation($input:CreatePullRequestInput!){createPullRequest(input:$input){pullRequest{id number headRefOid}}}"
MERGE = "mutation($input:MergePullRequestInput!){mergePullRequest(input:$input){pullRequest{merged baseRefName}}}"
CLOSE = "mutation($input:ClosePullRequestInput!){closePullRequest(input:$input){pullRequest{closed}}}"


# ---- the switch ----

def settings_file():
    import hook

    return hook.home() / "review.json"


def on():
    try:
        found = json.loads(settings_file().read_text("utf-8"))["large_changes"]
        if type(found) is bool:
            return found
    except FileNotFoundError:
        return False
    except (OSError, ValueError, KeyError, TypeError):
        pass
    # Taking a damaged file for "off" would write what the user wanted to see first.
    file = settings_file()
    # A path on this computer is nothing for a client.
    raise ValueError(f"{file.name if store.WRITER.get() == store.CLIENT else file} cannot be read, so it is unknown whether large changes need a review. "
                     "Turn the review on or off again with cli.py proposals.")


def switch(value):
    import hook

    hook.replace(settings_file(), json.dumps(dict(large_changes=value)) + "\n")
    return dict(on=value)


def active():
    """Tell whether a large change must become a proposal now. The user's own actions never do."""
    return store.WRITER.get() == store.CLIENT and on()


# ---- reading proposals ----

def link(repo, number):
    return f"https://github.com/{repo}/pull/{number}"


def opened(repo, branch=PREFIX + "none", state="OPEN"):
    """Return the repository, with the ref of the branch if it exists, and its proposals in this state."""
    owner, name = repo.split("/")
    found = store.graphql(OPEN, owner=owner, name=name, ref=f"refs/heads/{branch}", state=state)["repository"]
    if found["visibility"] != "PRIVATE":
        raise ValueError("Only private repositories are supported. Nothing was sent.")
    return found, [dict(p, retargeted=p["baseRefName"] != found["defaultBranchRef"]["name"]) for p in found["pullRequests"]["nodes"]
                   if p["headRefName"].startswith(PREFIX) and not p["isCrossRepository"]]


def pull(repo, number):
    found = next((p for p in opened(repo)[1] if p["number"] == number), None)
    if not found:
        raise ValueError(f"There is no open proposal {number}. List them with cli.py proposals.")
    return found


def altered(item):
    """Say what happened to a proposal after it was made, or return ""."""
    # A new first commit or another base can make a changed branch look like one commit that was just proposed.
    if item["timelineItems"]["nodes"]:
        return FORCED
    if item["retargeted"]:
        return BASE
    commits = item["commits"]
    return "" if commits["totalCount"] == 1 and commits["nodes"][0]["commit"]["oid"] == item["headRefOid"] else MORE


def unaltered(repo, item, seen=""):
    """Refuse a proposal that is no longer what the user saw. seen: the commit that the list or the preview named."""
    number, now, how = item["number"], f"{link(repo, item['number'])}/files", altered(item)
    if how == FORCED:
        raise ValueError(f"The branch of proposal {number} was replaced by a force push after it was proposed, so it can hold "
                         f"other changes than the ones you saw. Nothing was changed. Look at it as it is now: {now}")
    if how == BASE:
        raise ValueError(f"Proposal {number} was pointed at another branch than the one of your notes after it was proposed, so it can "
                         f"hold other changes than the ones you saw. Nothing was changed. Look at it as it is now: {now}")
    if how:
        # The order of the commits is no proof: a merge can bring an older one in, which then comes first.
        first, last = (tree(repo, oid) for oid in (item["commits"]["nodes"][0]["commit"]["oid"], item["headRefOid"]))
        notes = sorted(p.rsplit("/", 1)[-1].removesuffix(".json") for p in {*first, *last} if p != store.INDEX and store.tracked(p)
                       and first.get(p, {}).get("sha") != last.get(p, {}).get("sha"))
        raise ValueError(f"The branch of proposal {number} got more commits after it was proposed, so it can hold other changes than "
                         f"the ones you saw. Nothing was changed. Notes that differ on it: {', '.join(notes[:5]) or 'unknown'}. "
                         f"Look at it as it is now, and merge it there if it is right, or close it and ask for the change again: {now}")
    if seen and seen != item["headRefOid"]:
        raise ValueError(f"Proposal {number} is not at the commit that you saw, but at {item['headRefOid']}. Nothing was changed. "
                         f"Look at it as it is now: {now}")


def typed(action, number, commit, *more):
    """Return the whole command that takes a proposal at this commit, ready to copy."""
    return " ".join(["cli.py proposals", action, str(number), *more, "--commit", commit])


def named(commit):
    """Return the commit that the user saw, or refuse a decision that names none."""
    commit = str(commit or "").strip().lower()
    if not re.fullmatch("[0-9a-f]{40}", commit):
        raise ValueError("Name the commit of the proposal that you saw, with --commit and all 40 characters of it. Nothing was changed. The list shows the whole command: cli.py proposals")
    return commit


def show():
    """List the open proposals, newest first."""
    states = dict(MERGEABLE="ready", CONFLICTING="conflict")
    repo = store.repository()
    found, items = opened(repo)
    # Merged on GitHub, where the branch stays unless the repository deletes it by itself. The list does not depend on this.
    with contextlib.suppress(RuntimeError):
        for done in opened(repo, state="MERGED")[1] if found["viewerPermission"] in WRITERS else ():
            discard_merged(done)
    return [dict(number=p["number"], url=link(repo, p["number"]), title=guard.redact(store.plain(p["title"])), created_at=p["createdAt"], commit=p["headRefOid"],
                 files=p["changedFiles"], state="changed" if altered(p) else states.get(p["mergeable"], "checking"),
                 **(dict(next=f"This proposal {altered(p)} after it was proposed, so it can hold other changes than the "
                              f"ones you saw. Look at it as it is now: {link(repo, p['number'])}/files") if altered(p) else
                    dict(next=f"A note changed after this proposal, so GitHub cannot merge it. Make it again from the "
                              f"notes as they are now: {typed('again', p['number'], p['headRefOid'])}")
                    if p["mergeable"] == "CONFLICTING" else
                    dict(next=f"Look at it, then apply it: {typed('merge', p['number'], p['headRefOid'])}") if p["mergeable"] == "MERGEABLE" else {}))
            for p in items]


# (local copy, commit, what equal_notes found there). A commit never changes, so no note is read again for the same one.
_same = None


def equal_notes(snapshot=None):
    """Return each pair of notes in one project that have the same text, unless a project move brought one of them, which may do that.

    Every change here refuses the second one. The merge button of GitHub compares files only, and an import adds a copy, so both can leave two.
    snapshot: the notes, from a caller that has read them anyway.
    """
    import brain

    global _same
    place, known = store.cache_path(store.repository()), _same
    # Access is checked with GitHub each time, as in store.load.
    if known and known[:2] == (place, snapshot.head if snapshot else store.repository_info(store.repository())["defaultBranchRef"]["target"]["oid"]):
        return known[2]
    snapshot = snapshot or store.load()
    groups, found = {}, []
    for row in snapshot.entries.values():
        groups.setdefault((row["project"], row["text"]), []).append(row)
    # The checks of a note are slow, and few texts are there twice.
    for rows in (rows for rows in groups.values() if len(rows) > 1):
        first, *others = [r for r in rows if brain.in_use(r) and (brain.arrived(r) or {}).get("action") != "move"] or [None]
        found += [dict(ids=[first["id"], r["id"]], title=brain.organize.title(r)) for r in others]
    _same = place, snapshot.head, found
    return found


def page():
    """Return what the dashboard shows. While the review is off, GitHub is not asked."""
    found = dict(on=False, items=[], problem="")
    try:
        found["on"] = on()
        found["items"] = show() if found["on"] else []
        found.update(dict(same_text=same) if found["on"] and (same := equal_notes()) else {})
    except ValueError as error:
        found["problem"] = str(error)
    return found


def tree(repo, commit):
    found = store.api(f"repos/{repo}/git/trees/{commit}?recursive=1")
    if found.get("truncated"):
        raise ValueError("The repository has too many files. Nothing was changed.")
    # Everything in it, because a merge takes the whole commit.
    return {f["path"]: f for f in found["tree"] if f["type"] != "tree"}


def difference(repo, item):
    """Return every path that the proposed commit changes: {path: (before or None, after or None)}."""
    commit = item["commits"]["nodes"][0]["commit"]
    before, after = tree(repo, commit["parents"]["nodes"][0]["oid"]), tree(repo, commit["oid"])
    same = lambda a, b: a and b and all(a.get(k) == b.get(k) for k in ("type", "mode", "sha"))
    return {p: (before.get(p), after.get(p)) for p in {**before, **after} if not same(before.get(p), after.get(p))}


def touched(repo, item):
    """Return the paths of the notes that a proposal changes."""
    return {p for p in difference(repo, item) if p != store.INDEX and store.tracked(p)}


def shown(path, before, after):
    """Tell whether the preview can show this change of a file: a note that is new or has another text, and no other file."""
    if path == store.INDEX:
        # The first note of a repository brings it.
        return not before and after["type"] == "blob" and after["sha"] == store.blob_sha(store.dump(dict(format=2)))
    return bool(store.tracked(path) and after and after["type"] == "blob" and after["mode"] in ("100644", before and before["mode"]))


def carried(state, before, after):
    """Return what a project move can make of the state to which a note in the trash goes back. brain.carried makes the move."""
    import brain

    source, target = before["project"], after["project"]
    found = [store.renamed(state, target) if state["project"] == source != target else state]
    if source == target:
        # The note belongs to another project and was added to the one that moved.
        names = lambda row: brain.tagged(row, brain.MEMBER)
        found += [dict(state, tags=brain.rejoined(state, old, new)) for old in names(before) for new in (*names(after), target)
                  if brain.rejoined(before, old, new) == after["tags"]]
    # The marks of a digest follow its sources. The preview shows the ones of the note itself.
    return found + [dict(s, source=after["source"]) for s in found if digest.is_digest(after)]


def added(before, after):
    """Return the entries that a proposal adds to the history of a note, or None when it rewrites what was there."""
    # store.load reads an old project name in its composed form, so the proposal holds it that way.
    before = before and store.compose_projects({before["id"]: before})[before["id"]]
    old, new = before["history"] if before else [], after["history"]
    trashed = bool(before and before.get("deleted_at"))

    def follows(entry, now):
        # A project move rewrites the last entry of a note in the trash, and only to what the move makes of it.
        return now in [dict(entry, before=state) for state in carried(entry["before"], before, after)]
    for start in range(len(old) or 1):
        # A long history loses its oldest entries, but never the newest one.
        kept = old[start:]
        if len(kept) <= len(new) and all(a == b or trashed and a is old[-1] and follows(a, b) for a, b in zip(kept, new)):
            return new[len(kept):]


def moment(value):
    """Return a time with a zone, or None when this is none."""
    import portability

    with contextlib.suppress(ValueError, TypeError, OverflowError):
        found = datetime.fromisoformat(value) if portability.is_stamp(value) else None
        return found if found and found.tzinfo else None


def timely(before, after):
    """Tell whether a note can have been changed at this time: a right one with a zone, not before the last change and not in the future."""
    old, new = ((row or {}).get("updated_at") for row in (before, after))
    if old == new:
        return True
    # Another computer made the proposal, and its clock can differ. An old note can have no time that can be compared.
    at, last = moment(new), moment(old or before and before["created_at"])
    return bool(at and at <= datetime.now(timezone.utc) + CLOCK and (not last or at >= last - CLOCK))


def since_made(value, row):
    """Tell whether this is a right time with a zone, not before the note was made and not in the future."""
    at, made = moment(value), moment(row["created_at"])
    return bool(at and at <= datetime.now(timezone.utc) + CLOCK and (not made or at >= made - CLOCK))


def dated(entry, before, after):
    """Tell whether an entry of the history has the time of its change. undo_bulk and a move that stopped halfway rely on it."""
    at, last = moment(entry["at"]), before.get("updated_at") or before["created_at"]
    if not since_made(entry["at"], before):
        return False
    if entry["action"] == "move":
        # It is no edit, so the note keeps its own time.
        return True
    if after.get("updated_at") == before.get("updated_at"):
        return False
    # again() keeps the first time of a change when the note got another one since then.
    since = [t for t in map(moment, (last, *(h["at"] for h in before.get("history", [])[-1:]))) if t]
    return entry["at"] == after["updated_at"] or bool(since) and at <= max(since) + CLOCK


def recorded(entry, before, after):
    """Tell whether an entry holds the note as it was, or as store.revise writes it down with the mark of a kept note."""
    was = {k: v for k, v in before.items() if k not in store.BESIDE}
    return entry["before"] in (was, store.revise(before, entry["action"], text=after["text"])["history"][-1]["before"])


def fits(action, before, after):
    """Tell whether this action changes just these fields. A tool that changes several notes with another one needs its line here."""
    import brain
    import portability

    # No tool writes null: a field goes with its key. A note with null cannot be imported from an export, and a new null field is no change below.
    if any(v is None and before.get(k, 0) is not None for k, v in after.items()):
        return False
    if digest.is_held(after) and not digest.is_held(before):
        # store.admit holds a note with orders in it, whatever the action was.
        before, after = dict(before, tags=[t for t in before["tags"] if not digest.queue_tag(t)]), digest.unheld(after)
    changed = {k for k in {*before, *after} - {*DERIVED} if before.get(k) != after.get(k)}
    if action != "undo" and "kept_as" in changed and ("kept_as" not in after and before["text"] != after["text"] or
            after.get("kept_as") == store.revise({"history": [], **before}, action, text=after["text"]).get("kept_as")):
        # Only the user sets this mark. store.revise writes it again or drops it, and another text has none.
        changed.discard("kept_as")
    if "due_time" not in after and not after.get("due"):
        # store.revise removes one that was left without its day.
        changed.discard("due_time")
    if action in brain.DERIVED:
        return changed <= {"status"} and (action == "restored" or after["status"] == "deprecated")
    if action in ("link", "unlink"):
        more, fewer = (after, before) if action == "link" else (before, after)
        # No preview shows another key of a link, or a link that is there twice. One that was there already stops nothing.
        return changed == {"links"} and all(e in more["links"] for e in fewer["links"]) and portability.is_links(
            [e for e in after["links"] if e not in before["links"]]) and not repeated(after["links"], [before])
    if action == "move":
        tags = {store.composed(t) for t in before["tags"]} ^ {store.composed(t) for t in after["tags"]}
        return bool(changed) and changed <= {"project", "tags", *(["source"] if digest.is_digest(after) else [])} and all(
            t in (brain.PROFILE, brain.ARCHIVED) or t.startswith((brain.MEMBER, brain.ALIAS, "capsule:project:")) for t in tags)
    if action == "undo":
        past = [before, *(h["before"] for h in before.get("history", []))]
        return all(returned(key, after.get(key), past) for key in changed)
    # No tool lets a client choose this time.
    if action == "forget" and not since_made(after.get("deleted_at"), before):
        return False
    fields = dict(bulk={"project", "tags"}, update={"text", "tags"}, forget={"deleted_at"})
    return bool(changed) and changed <= fields.get(action, set())


def returned(key, value, past):
    """Tell whether an undo can have given this value to a field: one that the note had before."""
    if key in ("tags", "links"):
        # again() joins the lists of two versions.
        return all(any(e in row.get(key, ()) for row in past) for e in value) and (key == "tags" or not repeated(value, past))
    # overview.undo_changes takes back a new note in this way.
    return key == "deleted_at" and since_made(value, past[0]) or any(row.get(key) == value for row in past)


def repeated(links, past):
    """Tell whether a link is there twice, and more often than in any of these versions."""
    return any(links.count(e) > max([1, *(row.get("links", []).count(e) for row in past)]) for e in links)


def follow(new, before):
    """Tell whether several entries are one undo or one change of links, and the status that came with it, see brain.settle."""
    import brain

    actions, past = [h["action"] for h in new], (before, *(h["before"] for h in before["history"]))
    known = {digest.unheld({"status": "", "tags": [], **r})["status"] for r in past} | {"deprecated"}
    # No preview shows the states in between, so each has to come from the one before it. An undo of a group can have three.
    return (len(new) <= 3 and {*actions} <= {"undo", "unlink", *brain.DERIVED} and sum(a not in brain.DERIVED for a in actions) <= 1
            and all(a != b for a, b in zip(actions, actions[1:]))
            and all(h["before"].get("created_at") == before["created_at"] and not h["before"].keys() & {*store.BESIDE}
                    and digest.unheld({"status": "", "tags": [], **h["before"]})["status"] in known for h in new[1:]))


def acceptable(before, after):
    """Tell whether the history of a proposed note is one that an AI client can have made. Others may have pushed to its branch.

    The preview shows neither the history nor the revision, and undo and the search for conflicts rely on them.
    """
    import portability

    # Only the user writes these marks.
    if any((before or {}).get(k) != after.get(k) for k in ("shared", "manual_only")):
        return False
    new = added(before, after)
    # problem() quotes nothing, because the words of the branch must not look like ours.
    if new is None or portability.problem(dict(history=new), dict(history=portability.is_history)) or any(
            h.get("by") not in (None, "http_api", "brain") or store.unsafe(h.get("client", ""), h.get("reason", "")) for h in new):
        return False
    if not before:
        made = moment(after["created_at"])
        return bool(not portability.note_problem(after) and not repeated(after["links"], []) and not new and after["revision"] == 1 and "kept_as" not in after and made and made <= datetime.now(timezone.utc) + CLOCK
                    and ("updated_at" not in after or (at := moment(after["updated_at"])) and made <= at <= datetime.now(timezone.utc) + CLOCK))
    before = store.compose_projects({before["id"]: before})[before["id"]]
    if after["created_at"] != before["created_at"] or after["revision"] != before["revision"] + (len(new) or 1):
        return False
    if not new:
        # Only a move of a note in the trash adds no entry.
        return bool(before.get("deleted_at") and after.get("updated_at") == before.get("updated_at") and fits("move", before, after)
                    and long_enough(before["history"], after))
    # Of a note in the trash a client can only undo something.
    if before.get("deleted_at") and new[0]["action"] != "undo" or len(new) > 1 and not follow(new, before):
        return False
    # With the history that each state had, because an undo takes its fields from there.
    states = [before, *(dict(h["before"], history=[*before["history"], *new[:n]]) for n, h in enumerate(new) if n), after]
    if any(now.get("revision") != old["revision"] + 1 for old, now in zip(states, states[1:])):
        return False
    # The entries of one undo of a group share their time, but no entry has the time of an earlier change.
    return long_enough([*before["history"], *new], after) and not {h["at"] for h in new} & {h["at"] for h in before["history"]} and all(
        recorded(entry, old, now) and timely(old, now) and dated(entry, old, now) and fits(entry["action"], old, now) for entry, old, now in zip(new, states, states[1:]))


def long_enough(history, after):
    """Tell whether a note keeps the versions that every computer keeps. Each can keep fewer than this one, and a large note too."""
    return len(after["history"]) >= len(store.trim(dict(after, history=history[-store.FEWEST_VERSIONS:]))["history"])


def still_approved(before, after):
    """Tell whether a proposed note has no approval as a standing instruction that only the user could have given."""
    import decisions

    if "approved" not in after:
        return True
    if not before or "approved" not in before:
        return False
    if before["approved"] != store.approval(before):
        # One that stopped fitting stays as it is, and must not fit again.
        return after["approved"] == before["approved"] != store.approval(after)
    # As in store.revise and store.keep_reach: what comes into use again, or into the project that reaches everything, loses it.
    kept = all(before.get(k) == after.get(k) for k in ("status", "deleted_at", "valid_from", "valid_until")) or store.in_force(before)
    reaches = after["project"] == decisions.EVERYWHERE != before["project"]
    # Another text or trigger needs a new approval, and the hash alone says nothing about who made it.
    approved = lambda row: (row["text"], sorted(t for t in row["tags"] if t.startswith("trigger:")))
    return kept and not reaches and approved(before) == approved(after) and after["approved"] == store.approval(after)


def waits(before, after, made):
    """Tell whether the wait in the trash does not start more than a day before the pull request was made, or before it did already."""
    import trash

    if not after.get("deleted_at"):
        return True
    # A time that cannot be compared never counts for deletion.
    with contextlib.suppress(ValueError, TypeError):
        if not (at := trash.since(after)) or at >= made - timedelta(days=1):
            return True
        return bool(before and before.get("deleted_at") and (was := trash.since(before)) and at >= was)
    return True


def due(pairs):
    """Return the notes that a proposal moves to the trash so long ago that the retention on this computer counts them for deletion at once."""
    import trash

    chosen = trash.days()
    return [key for key, (before, after) in pairs.items() if chosen and after.get("deleted_at")
            and not (before and before.get("deleted_at")) and trash.days_left(after, chosen) == 0]


def refuse_due(number, commit, pairs):
    if late := due(pairs):
        raise ValueError(f"Note {late[0]} waited in proposal {number} for longer than this computer keeps notes in the trash, so it would be "
                         f"due for deletion for good at once. Nothing was changed. Make it again, which starts the wait anew: {typed('again', number, commit)}")


def rows(repo, item, seen=""):
    """Return {note ID: (the note before the proposal or None, the note as proposed)}."""
    unaltered(repo, item, seen)
    # After a merge commit the difference to one parent says nothing about the other one.
    files = difference(repo, item) if item["commits"]["nodes"][0]["commit"]["parents"]["totalCount"] == 1 else None
    if files is None or not all(shown(p, *pair) for p, pair in files.items()):
        raise ValueError(f"Proposal {item['number']} does more than add or change notes, such as delete a file or take back what is newer, and no "
                         f"preview shows that. Nothing was changed. Look at it on GitHub: {link(repo, item['number'])}/files")
    files.pop(store.INDEX, None)
    texts = store.fetch_blobs(repo, {f["sha"]: f.get("size", 0) for pair in files.values() for f in pair if f})
    found = {}
    for path, (before, after) in files.items():
        before, after = (f and store.note_in(path, texts[f["sha"]]) for f in (before, after))
        if not after:
            raise ValueError("This proposal holds a note file that cannot be read. Look at it on GitHub.")
        if not acceptable(before, after) or not waits(before, after, datetime.fromisoformat(item["createdAt"])):
            raise ValueError(f"The history of note {after['id']} in proposal {item['number']} cannot be accepted: it names somebody "
                             "other than an AI client, does not fit the change, or was changed on the branch. Nothing was changed. Look at it on GitHub, or "
                             f"close it: cli.py proposals close {item['number']}")
        if not still_approved(before, after):
            raise ValueError(f"Note {after['id']} in proposal {item['number']} says that you approved it as a standing instruction, and you "
                             "did not. Nothing was changed. Look at it on GitHub, or close it: "
                             f"cli.py proposals close {item['number']}")
        found[after["id"]] = before, after
    return found


# ---- the text of a pull request ----

def block(text):
    """Put untrusted text where Markdown, mentions and references do nothing. The fence is longer than any in the text."""
    text = store.UNSEEN.sub("\ufffd", text)
    fence = "`" * max([3, *(len(run) + 1 for run in re.findall("`+", text))])
    return f"{fence}text\n{text}\n{fence}"


def cut(text):
    # excerpt also hides a secret in an older note, which must not get a second copy.
    found = digest.excerpt(text, TEXT_CHARS)
    return found["text"] + "\n[...]" * ("truncated" in found)


def differences(before, after):
    """Return a line for each field other than the text that changes."""
    lines, shown = [], lambda value: "none" if value in (None, "", []) else str(value)
    if before.get("kept_as") != after.get("kept_as"):
        lines.append("This note is marked to stay as it is." if after.get("kept_as") else "It is no longer marked to stay as it is.")
    # A change never gives a note another day of creation, so one that does is no part of what was asked for.
    for key in sorted((set(before) | set(after)) - {*DERIVED, "text", "tags", "links", "kept_as"} | ({"created_at"} if before else set())):
        if before.get(key) != after.get(key):
            lines.append(f"{key}: {shown(before.get(key))} -> {shown(after.get(key))}")
    for key, name in (("tags", str), ("links", lambda e: f"{e['type']} {e['target']}")):
        old, new = ([name(v) for v in row.get(key, [])] for row in (before, after))
        lines += [f"{key}: + {v}" for v in new if v not in old] + [f"{key}: - {v}" for v in old if v not in new]
    return guard.redact("\n".join(lines))


def section(key, before, after, visible):
    head = f"### {'Changed' if before else 'New'} note {key[:8]}"
    if not visible:
        return (f"{head}\n\nIts text is not shown here: it is held for review, in the trash, a digest that is not in use, "
                "or in a project that your hook settings leave out.")
    parts = [head]
    if digest.is_held(after):
        parts.append(f"**{digest.HELD_TEXT}** After the merge it still waits until you release it.")
    if store.from_others(after):
        parts.append(f"**{store.FROM_OTHERS}**")
    if before and (lines := differences(before, after)):
        parts += ["Fields:", block(lines)]
    if not before:
        parts += ["Before: this note did not exist. After:", block(cut(after["text"]))]
    elif before["text"] == after["text"]:
        parts += ["The text stays the same:", block(cut(after["text"]))]
    else:
        parts += ["Before:", block(cut(before["text"])), "After:", block(cut(after["text"]))]
    return "\n\n".join(parts)


def described(snapshot, changed, who, reason, overlaps, replaces):
    import organize

    seen = organize.permitted(snapshot)
    parts = [f"{who} This changes {len(changed)} note{'s' * (len(changed) != 1)}.",
             "**Merge** this pull request to apply the change, or **close** it to discard it. Until you merge it, no "
             "search, digest or prompt uses it.",
             *(["Reason given:", block(reason)] if reason else [] if replaces else ["No reason was given."])]
    if replaces:
        parts.append(f"This takes the place of #{replaces}, because notes changed after it.")
    parts += [f"**Overlap:** #{number} changes {count} of the same notes. After you merge one of the two, GitHub can report "
              "a conflict in the other. Then make that one again." for number, count in overlaps.items()]
    size = sum(map(len, parts))
    for place, (key, row) in enumerate(changed.items()):
        before = snapshot.entries.get(key)
        text = section(key, before, row, not before or key in seen)
        size += len(text) + 2
        if place == SHOWN or size > BODY_CHARS:
            parts.append(f"{len(changed) - place} more notes are not shown here. See **Files changed**.")
            break
        parts.append(text)
    return "\n\n".join(parts)


def client_name():
    """Return the name that the client gave itself, or "". Only plain characters of it are used, and no orders or secrets.

    One on another computer goes by the name of its session, with (remote) in front, which no other client can have.
    """
    import brain

    remote = store.REMOTE.get()
    name = remote[1] if remote else ""
    with contextlib.suppress(LookupError, ValueError, AttributeError):
        name = name or brain.server.get_context().session.client_params.clientInfo.name
    given = str(name)[:1000]
    shown = store.plain(given)
    # No brackets, so that no name can look like the mark, whatever letters it is made of.
    name = re.sub(r"[^\w .-]", " ", shown)
    mark = "(remote) " if remote else ""
    name = " ".join(name.split())[:store.CLIENT_CHARS - len(mark)].strip()
    # Without its punctuation a secret may no longer look like one.
    return (mark + ("" if store.unsafe(given, shown, name) else name)).strip()


def client():
    name = client_name()
    return f"Proposed by the AI client `{name}`." if name else "Proposed by an AI client that gave no name."


# ---- making a proposal ----

def send(query, repo, **values):
    """Run a mutation, and name the missing permission when GitHub refuses it."""
    try:
        return store.graphql(query, input=values)
    except (store.Unconfirmed, store.Conflict):
        raise
    except RuntimeError as error:
        if not str(error).startswith("GitHub request failed"):
            raise
        raise RuntimeError(
            f"GitHub refused this step for {repo}. Working with proposals needs write access to the repository. A fine-grained "
            "token needs Contents and Pull requests set to Read and write, and a classic token needs the repo scope. "
            "Your notes did not change.") from None


def intent(pairs, message):
    """Fingerprint what is asked for, without times and new IDs, so that a retry finds the proposal of the first try. pairs: see rows."""
    found = []
    for key, (before, row) in pairs.items():
        fields = {k: bool(v) if k == "deleted_at" else v for k, v in row.items() if k not in DERIVED}
        found.append(json.dumps([key if before else "", before["revision"] if before else 0, fields], sort_keys=True))
    return hashlib.sha256(json.dumps([message, sorted(found)]).encode()).hexdigest()[:20]


def discard_branch(ref):
    # The change is already decided here. A branch that stays behind is read by nothing.
    with contextlib.suppress(RuntimeError, KeyError, TypeError):
        store.graphql(DELETE_REF, input=dict(refId=ref))
        return True


def discard_merged(item):
    """Delete the branch of a merged proposal, unless somebody changed it after the merge."""
    ref = item["headRef"]
    # A proposal that asks for the same again uses the same branch name, and its branch then has another commit too.
    if ref and re.fullmatch(f"{PREFIX}[0-9a-f]{{20}}", item["headRefName"]) and ref["target"]["oid"] == item["headRefOid"]:
        discard_branch(ref["id"])


@contextlib.contextmanager
def one_at_a_time(repo):
    """Let one request on this computer look for its proposal and open it, or a second equal one resets the branch of the first."""
    path, until = store.cache_path(repo).with_suffix(".proposals.all"), time.monotonic() + LOCK_SECONDS
    while True:
        with contextlib.ExitStack() as held:
            try:
                # After an uninstall the lock would make the folder again.
                free = profiles.removed() or held.enter_context(store.locked(path, wait=False))
            except OSError:
                # In a folder that cannot be written a proposal still opens.
                free = True
            if free:
                yield
                return
        if time.monotonic() > until:
            raise ValueError("Another proposal is being opened on this computer right now. Nothing was changed. Try again in a moment.")
        time.sleep(0.2)


def propose(snapshot, changed, files, message, reason="", who="", replaces=0, anew=""):
    """Open one pull request with these notes, or return the one that already asks for the same."""
    import portability

    if snapshot.format == 1:
        raise ValueError("The original format keeps all notes in one file, so its changes cannot be reviewed as pull "
                         f"requests. {store.MIGRATE_HINT}")
    # Everything that can refuse comes before the first thing that is sent. store.signature checked the reason.
    reason, repo = reason.strip(), snapshot.repo
    if len(portability.first_batch(changed, store.FILES_PER_COMMIT)) < len(changed):
        raise ValueError("These are too many notes for one pull request. Change fewer at a time, or do this yourself in "
                         "the dashboard. Nothing was changed.")
    # anew: times do not count in intent, so a proposal that only starts a wait anew needs it to get its own branch.
    branch = PREFIX + intent({key: (snapshot.entries.get(key), row) for key, row in changed.items()}, message + anew)
    found, others = opened(repo, branch)
    overlaps = {p["number"]: n for p in others if p["headRefName"] != branch and p["number"] != replaces
                and (n := len(touched(repo, p) & set(files)))}

    def holds(item):
        """Tell whether an open proposal asks for exactly this. Its branch has the right name, and others can have put in something else."""
        try:
            return PREFIX + intent(rows(repo, item), message + anew) == branch
        except ValueError:
            return False

    def answer(number, existing, commit=""):
        """commit: the one that was sent, when GitHub did not confirm that the pull request holds it. Another one is refused then."""
        return dict(number=number, url=link(repo, number), notes=len(changed), already_open=existing,
                    **(dict(overlaps=list(overlaps)) if overlaps else {}),
                    next="Nothing has changed yet. "
                         + "The older note stays in use until the pull request is merged. " * (message == "Link memories")
                         + (f"GitHub did not say yet which commit the pull request holds. Give the user this command, which merges only the right one: {typed('merge', number, commit)}"
                            if commit else "Give the user this link: they merge the pull request to apply the change, or close it to discard it."))

    def existing():
        return next((p for p in opened(repo, branch)[1] if p["headRefName"] == branch), None)

    if item := next((p for p in others if p["headRefName"] == branch), None):
        if holds(item):
            return answer(item["number"], True)
        return dict(number=item["number"], url=link(repo, item["number"]), notes=len(changed), already_open=True, changed=True,
                    next=f"Nothing has changed yet. The same change is proposed already, but that proposal {altered(item) or 'was changed'} after it was "
                         "made, so it can hold other changes. Tell the user to look at it, and to close it before you ask again.")
    if found["viewerPermission"] not in WRITERS:
        raise ValueError(f"This GitHub account has no write access to {repo}, so it cannot open a pull request. "
                         "Nothing was changed.")
    title = f"{TITLES.get(message, message)}: {len(changed)} note{'s' * (len(changed) != 1)}"
    body = described(snapshot, changed, who or client(), reason, overlaps, replaces)
    if found["ref"]:
        # An earlier try stopped halfway, or its pull request was closed. Whatever the branch holds, start again.
        ref = found["ref"]["id"]
        send(RESET_REF, repo, refId=ref, oid=snapshot.head, force=True)
    else:
        ref = send(CREATE_REF, repo, repositoryId=found["id"], name=f"refs/heads/{branch}",
                   oid=snapshot.head)["createRef"]["ref"]["id"]
    # store.commit would put these notes into the local copy, which holds only what is merged.
    additions = [dict(path=p, contents=base64.b64encode(t.encode()).decode()) for p, t in files.items()]
    profiles.announce()
    made = send(store.COMMIT, repo, branch=dict(repositoryNameWithOwner=repo, branchName=branch), message=dict(headline=title),
         expectedHeadOid=snapshot.head, fileChanges=dict(additions=additions, deletions=[]))
    mine = ((made.get("createCommitOnBranch") or {}).get("commit") or {}).get("oid")
    try:
        pull_request = send(CREATE, repo, repositoryId=found["id"], baseRefName=snapshot.branch, headRefName=branch, title=title,
                            body=body)["createPullRequest"]["pullRequest"]
        number = pull_request["number"]
    except (RuntimeError, KeyError, TypeError) as error:
        # The answer may be lost, or the same request may have been faster.
        if not (pull_request := existing()):
            if not isinstance(error, store.Unconfirmed):
                discard_branch(ref)
            raise
        number = pull_request["number"]
    # Before the pull request exists GitHub keeps no record of a push to its branch. Its answer can also be late, so it is asked again.
    first, read = pull_request.get("headRefOid"), False
    if first != mine or not mine:
        with contextlib.suppress(RuntimeError):
            if again := existing():
                pull_request, read = again, True
    if not read and first not in (None, mine, snapshot.head):
        # It can be late too, so nothing is closed.
        return dict(number=number, url=link(repo, number), notes=len(changed), already_open=False, changed=True,
                    next="Nothing has changed yet. GitHub named another commit than the one that was sent, and did not answer when asked again. So it is "
                         "not known whether this pull request holds only what you asked for. Tell the user not to merge it before they looked at it.")
    # Another computer can have asked for the same. At the commit before this one the branch holds no change.
    if pull_request.get("headRefOid") not in (None, mine, snapshot.head) and not holds(pull_request):
        closed = False
        with contextlib.suppress(RuntimeError):
            send(CLOSE, repo, pullRequestId=pull_request["id"])
            closed = True
        # GitHub also closes a pull request whose branch is gone.
        if not (discard_branch(ref) or closed):
            raise ValueError("Somebody changed the branch of this proposal while it was opened. Nothing was changed, but its pull request could "
                             f"not be closed. Do not merge it. Close it on GitHub: {link(repo, number)}")
        raise ValueError(f"Somebody changed the branch of this proposal while it was opened, so pull request {number} was closed again. "
                         "Nothing was changed. Ask for the change again.")
    # Without IDs: the notes themselves did not change, and brief counts the notes in this log.
    activity.add(store.activity_path(), "Open proposal", "ok", [])
    return answer(number, False, mine if mine and pull_request.get("headRefOid") in (None, snapshot.head) else "")


def wanted(changed, message):
    """Tell whether these changes must become a proposal: more than one note, or a kind that always does."""
    return bool(len(changed) > 1 or message in ALWAYS) and active()


def instead(snapshot, changed, files, result, message, reason):
    """Propose what store.mutate was about to commit, and return the result of the tool with the pull request in it."""
    # The person who reviews it on GitHub sees the real text.
    with one_at_a_time(snapshot.repo), contacts.answer(False):
        made = dict(applied=False, proposal=propose(snapshot, changed, files, message, reason))
    if isinstance(result, tuple):
        return dict(result[0], **made), *result[1:]
    if made["proposal"]["already_open"]:
        # These belong to this try. The notes on the branch have those of the first one.
        result = {k: v for k, v in result.items() if k not in ("id", "group")}
    return {**result, **({"created": False} if "created" in result else {}), **made}


# ---- what the user decides ----

def doubled(snapshot, found):
    """Return (note, other note) for each one that gets the same text as another by a merge. GitHub compares files only."""
    import brain

    changed = {key: proposed for key, (_, proposed) in found.items()}
    # A move of a project may do this. Its preview names the titles that both projects have.
    return [(key, other) for key, row in changed.items() if (now := snapshot.entries.get(key)) and row["history"][-1]["action"] != "move"
            and (other := brain.duplicate(snapshot, changed, now, row))]


def elsewhere(repo, number):
    return dict(number=number, merged=False, problem="It was merged into another branch than the one of your notes, so your notes did not "
                f"change. Look at it on GitHub: {link(repo, number)}")


def merge(number, seen=""):
    """Apply a proposal. seen: the commit that the list named, so that nothing newer is taken."""
    repo = store.repository()
    # The answer to an earlier try may have been lost.
    if done := next((p for p in opened(repo, state="MERGED")[1] if p["number"] == number), None):
        if done["retargeted"]:
            return elsewhere(repo, number)
        discard_merged(done)
        how = altered(done) or "was merged at another commit than the one you saw" * bool(seen and seen != done["headRefOid"])
        return dict(number=number, merged=True, **(dict(problem=f"It {how}. Look at what was merged: {link(repo, number)}/files") if how else {}))
    item = pull(repo, number)
    unaltered(repo, item, seen)
    if item["mergeable"] == "CONFLICTING":
        raise ValueError(f"A note changed after proposal {number}, so GitHub cannot merge it. Nothing was changed. Make it again "
                         f"from the notes as they are now: {typed('again', number, item['headRefOid'])}")
    if item["mergeable"] != "MERGEABLE":
        raise ValueError("GitHub is still checking this proposal. Try again in a moment.")
    # rows() also refuses what the history of a changed branch may not say.
    snapshot, found = store.load(), rows(repo, item)
    refuse_due(number, item["headRefOid"], found)
    # GitHub takes the files as they are, and what the check of every other way in would hold or change must not pass here.
    _, saved = store.prepared(snapshot, {key: row for key, (_, row) in found.items()}, writer=store.OTHERS)
    if other := [key for key, row in saved.items() if row != found[key][1]]:
        raise ValueError(f"Proposal {number} holds text that reads like orders to an AI, or that must be marked first: {', '.join(other[:5])}. "
                         f"Nothing was merged. Take its notes like this, and they wait for you: "
                         f"{typed('pick', number, item['headRefOid'], *(w for k in found for w in ('--ids', k)))}\n"
                         f"Then close it: cli.py proposals close {number}")
    if twins := doubled(snapshot, found):
        raise ValueError(f"After this merge two notes would have the same text: {', '.join(f'{k} and {other}' for k, other in twins[:5])}. "
                         f"Nothing was merged. Make it again without them: {typed('again', number, item['headRefOid'])}")
    with activity.recorded(store.activity_path(), "Merge proposal") as entry:
        try:
            answer = send(MERGE, repo, pullRequestId=item["id"], expectedHeadOid=item["headRefOid"], mergeMethod="MERGE")
        except store.Unconfirmed:
            raise store.Unconfirmed(f"GitHub did not confirm the merge, so proposal {number} may be merged already. Run the "
                                    "same command again to find out.") from None
        except RuntimeError:
            # GitHub merges only the commit that was checked. Say so when another one came in between.
            with contextlib.suppress(RuntimeError):
                unaltered(repo, pull(repo, number), item["headRefOid"])
            raise
        entry["wrote"] = True
    # GitHub takes no expected base, so somebody can have changed it since it was checked.
    base = ((answer.get("mergePullRequest") or {}).get("pullRequest") or {}).get("baseRefName")
    if base != item["baseRefName"]:
        return elsewhere(repo, number)
    discard_branch((item["headRef"] or {}).get("id"))
    return dict(number=number, merged=True)


def close(number):
    repo = store.repository()
    item = pull(repo, number)
    send(CLOSE, repo, pullRequestId=item["id"])
    discard_branch((item["headRef"] or {}).get("id"))
    return dict(number=number, closed=True)


def replay(before, proposed, now):
    """Put a proposed change on a note as it is now. Returns (note, None), or (None, why that needs a person)."""
    if now == before or now == proposed:
        return proposed, None
    if not before:
        return None, "a note with this ID exists by now"
    if not now or now.get("deleted_at"):
        return None, "it was moved to the trash"
    if proposed["history"][-1]["action"] == "keep" and now["text"] != proposed["text"]:
        # The user kept other words, not these.
        return None, "its text changed too"
    fields = {}
    for key in sorted((set(before) | set(proposed)) - set(DERIVED)):
        old, new, current = (row.get(key) for row in (before, proposed, now))
        if old == new or current == new or key == "kept_as" and proposed["history"][-1]["action"] != "undo":
            # store.revise adds the mark of a kept note again, if its text is still the one that the user kept.
            continue
        if key in ("tags", "links"):
            both = [v for v in current if v in new or v not in old] + [v for v in new if v not in old and v not in current]
            if both != current:
                fields[key] = both
        elif current != old:
            return None, f"its {key} changed too"
        else:
            fields[key] = new
    if not fields:
        return now, None
    if len(added(before, proposed)) > 1:
        return None, TWICE
    last = proposed["history"][-1]
    row = store.revise(now, last["action"], **fields)
    # undo_bulk finds the notes of one change by this time.
    row["history"][-1] = {**row["history"][-1], "at": last["at"], **{k: last[k] for k in store.SIGNED if k in last}}
    if last["action"] == "move":
        # As in brain.moved: a move is no edit, and an instruction that was approved stays approved.
        row = {k: v for k, v in dict(row, updated_at=now.get("updated_at")).items() if v is not None}
        # As in store.keep_reach: only an AI client makes a proposal, so this one waits for the user.
        if "approved" in now and now["approved"] == store.approval(now) and "approved" in proposed:
            row["approved"] = store.approval(row)
    return row, None


def replayed(snapshot, found):
    """Return ({note ID: note} that still change something, [what is left out and why])."""
    import brain

    changed, left = {}, []
    for key, (before, proposed) in found.items():
        now = snapshot.entries.get(key)
        row, why = replay(before, proposed, now)
        if row and now and row != now and (other := brain.duplicate(snapshot, changed, now, row)):
            row, why = None, f"note {other} has the same text"
        if why:
            left.append(dict(id=key, reason=why))
        elif row != now:
            changed[key] = row
    return changed, left


def restamp(snapshot, found, changed):
    """Give a move to the trash that is proposed again the time of now, or rows would refuse one that waited.

    The other notes of the same change get it too, because undo finds them by one time.
    """
    at = {key: added(*found[key])[-1]["at"] for key in changed if added(*found[key])}
    trashed = {key for key, row in changed.items() if row.get("deleted_at") and not (snapshot.entries.get(key) or {"deleted_at": 1}).get("deleted_at")}
    old, stamp = {at[key] for key in trashed}, store.now()
    for key, row in changed.items():
        if at.get(key) in old and (now := snapshot.entries.get(key)):
            first, *others = row["history"][now["revision"] - row["revision"]:]
            # dated() wants another time for each state of a change, and that of the first entry for the state after it.
            times = [(datetime.fromisoformat(stamp) + timedelta(microseconds=n)).isoformat() for n in range(len(others) + 1)]
            history = [dict(first, at=stamp), *(dict(h, at=stamp, before=dict(h["before"], updated_at=t)) for h, t in zip(others, times))]
            changed[key] = dict(row, updated_at=times[-1], history=[*row["history"][:now["revision"] - row["revision"]], *history],
                                **(dict(deleted_at=stamp) if key in trashed else {}))
    return changed


def again(number, seen=""):
    """Make a proposal again from the notes as they are now, and close the old one. seen: see merge."""
    import brain

    snapshot = store.load()
    item = pull(snapshot.repo, number)
    found = rows(snapshot.repo, item, seen)
    changed, left = replayed(snapshot, found)
    if not changed:
        raise ValueError(f"Nothing of proposal {number} can be applied to the notes as they are now. Close it with cli.py "
                         f"proposals close {number}.")
    if left and (any(r["history"] and r["history"][-1]["action"] in brain.DERIVED for r in changed.values()) or TWICE in [i["reason"] for i in left]):
        raise ValueError("A note of this proposal changed in the same place, and its links only work together. Close it and make the change anew.")
    changed = restamp(snapshot, found, changed)
    asked = [h for k in changed for h in added(*found[k])[-1:]]
    names, reasons = (list(dict.fromkeys(filter(None, map(said, asked)))) for said in (store.signer, store.why))
    who = f"You made proposal #{number} again." + (f" It was asked for by {', '.join(f'`{n}`' for n in names)}." if names else "")
    message = next((m for m, t in TITLES.items() if item["title"].startswith(t)), "Edit several memories")
    files, changed = store.prepared(snapshot, changed, writer=store.OTHERS)
    with one_at_a_time(snapshot.repo):
        made = propose(snapshot, changed, files, message, "\n".join(reasons), who=who, replaces=number,
                       anew=f" again {number}" if due(found) else "")
    if made["number"] == number:
        # No note changed, so the proposal still asks for exactly this.
        return dict(proposal=made, closed=None, left_out=left)
    if "changed" in made:
        raise ValueError(f"Pull request {made['number']} asks for the same, but it can hold other changes too. So proposal {number} stays open. "
                         f"Look at the other one on GitHub before you merge or close it: {made['url']}")
    close(number)
    return dict(proposal=made, closed=number, left_out=left)


def pick(number, ids, apply=False, seen=""):
    """Preview chosen notes of a proposal, or save them. The pull request stays open with the rest. seen: see merge."""
    import brain

    repo = store.repository()
    item = pull(repo, number)
    found = rows(repo, item, seen)
    ids = list(dict.fromkeys(ids or []))
    if not ids or set(ids) - set(found):
        raise ValueError(f"Choose notes of this proposal with --ids: {', '.join(found)}.")
    if set(ids) != set(found) and any(r["history"] and r["history"][-1]["action"] in brain.DERIVED for _, r in found.values()):
        raise ValueError("This proposal changes links between notes, so it can only be applied as a whole.")

    def change(snapshot):
        changed, left = replayed(snapshot, {k: found[k] for k in ids})
        if left:
            raise ValueError(f"Note {left[0]['id']} cannot be applied: {left[0]['reason']}. Nothing was changed.")
        refuse_due(number, item["headRefOid"], {k: (snapshot.entries.get(k), row) for k, row in changed.items()})
        shown = []
        for key, row in changed.items():
            before, last = snapshot.entries.get(key), (added(*found[key]) or [{}])[-1]
            shown.append(dict(id=key, **{k: v for k, v in dict(by=store.signer(last), reason=store.why(last)).items() if v}, fields=differences(before or {}, row), before=cut(before["text"]) if before else "",
                              after=cut(row["text"]), **store.mark(row)))
        return dict(number=number, commit=item["headRefOid"], applied=apply, notes=shown, not_chosen=len(found) - len(ids),
                    **({} if apply else dict(next=f"To save them: {typed('pick', number, item['headRefOid'], *(w for k in ids for w in ('--ids', k)), '--apply')}"))), changed
    if not apply:
        snapshot = store.load()
        result, changed = change(snapshot)
        store.prepared(snapshot, changed, writer=store.OTHERS)
        return result
    # Anyone who can write to the repository can change the branch, and the preview cuts a long text.
    return store.mutate(change, "Apply chosen notes", writer=store.OTHERS)


def command(action, number=None, ids=None, apply=False, commit=""):
    """Run cli.py proposals."""
    if action in ("on", "off"):
        return switch(action == "on")
    if action == "list":
        found = dict(on=on(), proposals=show())
        try:
            same = equal_notes()
        except ValueError as error:
            # The list needs no note, so a broken file does not stop it.
            return dict(found, problem=str(error))
        return dict(found, same_text=[p["ids"] for p in same]) if same else found
    if number is None:
        raise ValueError("Enter the number of the proposal.")
    if action == "close":
        return close(number)
    if action == "pick":
        return pick(number, ids, apply, named(commit) if apply or commit else "")
    return dict(merge=merge, again=again)[action](number, named(commit))
