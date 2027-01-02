"""Notes from a phone: an issue form in the private data repository, and the import of the issues made with it.

The author and the editors of an issue come from the GitHub API, never from its text. A result holds issue numbers, note
IDs and fixed reasons. Only the preview of an update holds text.
"""
import itertools
import json
import re
import sys
import threading
from urllib.parse import quote

import activity
import brain
import digest as digests
import guard
import limits
import organize
import profiles
import store
import sync
import webpage

LABEL, TITLE = "second-brain-note", "Note"
PATH = ".github/ISSUE_TEMPLATE/second-brain-note.yml"
# Each note takes three writes, and GitHub allows about 80 a minute.
LIMIT = 20
# GitHub names no number for its 414 URI Too Long (docs/phone.md), so this is a careful one.
ADDRESS_LIMIT = 6000
FORM = f"""\
name: Second brain note
description: Save a note. The next import on your computer saves it and closes this issue.
title: {TITLE}
labels: [{LABEL}]
body:
  - type: textarea
    id: text
    attributes:
      label: Text
      description: Do not write passwords or keys. This text stays in the closed issue.
    validations:
      required: true
  - type: input
    id: project
    attributes:
      label: Project
      description: The name of a project that has notes. Without one the note goes to default.
  - type: input
    id: tags
    attributes:
      label: Tags
      description: Separated by commas.
  - type: input
    id: due
    attributes:
      label: Due date
      placeholder: "2026-01-31"
"""
# The last three fields hold one line each, so headings that somebody writes into the text cannot pass for them.
BODY = re.compile(r"### Text\n\n(?P<text>.*)\n\n### Project\n\n(?P<project>[^\n]*)\n\n### Tags\n\n(?P<tags>[^\n]*)"
                  r"\n\n### Due date\n*(?P<due>[^\n]*)", re.DOTALL)
REPOSITORY = """query($owner:String!,$name:String!,$label:String!){repository(owner:$owner,name:$name){
id hasIssuesEnabled label(name:$label){id}}}"""
WAITING = """query($owner:String!,$name:String!,$label:String!,$after:String){viewer{login} repository(owner:$owner,name:$name){
issues(first:100,after:$after,states:OPEN,labels:[$label],orderBy:{field:CREATED_AT,direction:ASC}){
nodes{id number author{__typename login}} pageInfo{hasNextPage endCursor}}}}"""
FIELDS = """number state title body fullDatabaseId author{__typename login}
userContentEdits(first:100){totalCount nodes{editor{__typename login}}}
timelineItems(last:100,itemTypes:[RENAMED_TITLE_EVENT]){nodes{...on RenamedTitleEvent{actor{__typename login}}}}
comments(last:100){nodes{body}}"""
ISSUE = """query($id:ID!){node(id:$id){...on Issue{%s}}}""" % FIELDS
CLOSED = """query($owner:String!,$name:String!,$label:String!){repository(owner:$owner,name:$name){
issues(first:30,states:CLOSED,labels:[$label],orderBy:{field:UPDATED_AT,direction:DESC}){nodes{id %s}}}}""" % FIELDS


class Refused(Exception):
    """Why an issue cannot become a note. The reason goes into a comment, so it never repeats what was written."""


def write(mutation, **fields):
    profiles.announce()
    kind = mutation[0].upper() + mutation[1:]
    store.graphql(f"mutation($input:{kind}Input!){{{mutation}(input:$input){{clientMutationId}}}}", input=fields)


# ---- the form ----

def form(apply=False):
    """Show the issue form, or add it and its label to the data repository with apply."""
    # This also refuses a repository that is not private.
    snapshot = store.load()
    owner, name = snapshot.repo.split("/")
    found = store.graphql(REPOSITORY, owner=owner, name=name, label=LABEL)["repository"]
    if not found["hasIssuesEnabled"]:
        raise ValueError("Issues are turned off in your data repository. Turn them on in its settings on GitHub first.")
    there = store.tree_files(snapshot).get(PATH)
    same = bool(there) and there["sha"] == store.blob_sha(FORM)
    result = dict(repository=snapshot.repo, file=PATH, label=LABEL,
                  status="new" if not there else "replaces another version" if not same
                  else "unchanged" if found["label"] else "the label is missing",
                  address=f"https://github.com/{snapshot.repo}/issues/new?template={PATH.rpartition('/')[2]}")
    if not apply:
        return dict(result, saved=False, text=FORM)
    # GitHub leaves out a label that does not exist, and the import would never see those issues.
    if not found["label"]:
        write("createLabel", repositoryId=found["id"], name=LABEL, color="0e8a16", description="Notes for second-brain-github")
    if not same:
        store.commit_if_private(snapshot, {PATH: FORM}, "Add the form for phone notes")
    return dict(result, saved=result["status"] != "unchanged")


# ---- the shortcuts of an iPhone ----

def address(repo, text):
    """Return the address of GitHub's page for a new note with the text filled in. Nothing is saved by opening it."""
    found = f"https://github.com/{repo}/issues/new?template={PATH.rpartition('/')[2]}&text={quote(text, safe='')}"
    if len(found) > ADDRESS_LIMIT:
        raise ValueError(f"The text is too long for an address: over {ADDRESS_LIMIT} characters, so nothing was opened. "
                         "Use a shorter text, or paste it into the form yourself.")
    return found


def shortcut():
    """Show how to build the shortcuts of an iPhone. It only reads, and nothing it shows is a secret."""
    # This also refuses a repository that is not private.
    start = address(store.load().repo, "")
    return dict(address=f"{start}TEXT", longest_address=ADDRESS_LIMIT, steps=[
        "Run phone_form --apply once, and sign in to github.com in Safari on the iPhone.",
        "In the Shortcuts app, make one shortcut for each way to get the text. Each then ends with the same actions.",
        "Share sheet: turn on Show in Share Sheet, accept Text, URLs and Safari web pages. Add Get URLs from Input, then "
        "Text with: a first line Source: shared, then Shortcut Input, then the URLs on the next line.",
        "Typed: Ask for Input, with the type Text.",
        "Dictated: Dictate Text.",
        "Then in each: URL Encode the text. Add Text with the address above, with the encoded text instead of TEXT.",
        f"Then: Count the characters of that Text. If more than {ADDRESS_LIMIT}: Show Alert (too long, nothing was "
        "opened). Otherwise: Open URL.",
        "On GitHub's page, read the text and press the button to create the issue. Then run phone_import here.",
    ])


# ---- the import ----

def login(actor):
    """Return who a person is, or nothing for an app, which can have the name of a person."""
    return actor["login"].casefold() if actor and actor["__typename"] == "User" else ""


def by_others(issue, me):
    """Tell whether anybody but the user wrote or changed the text or the title. What GitHub does not say counts as yes."""
    edits = issue["userContentEdits"]
    if not edits or edits["totalCount"] > len(edits["nodes"]):
        return True
    people = [issue["author"], *((e or {}).get("editor") for e in edits["nodes"]),
              *((e or {}).get("actor") for e in issue["timelineItems"]["nodes"])]
    return any(login(p) != me.casefold() for p in people)


def shared(text):
    """Tell whether any line says that the text was shared, as the shortcut for the share sheet writes it. Others wrote it."""
    return any(line.lstrip().lower().startswith("source:") for line in text.splitlines())


def cleaned(found):
    """Return an address of a shared page without its private fields, as the web capture does."""
    try:
        return webpage.parsed(json.dumps(dict(title="", url=found[0], text="")))[1]
    except ValueError:
        raise Refused("an address in it can be read in two ways, or holds a name or password.") from None


def parsed(issue):
    """Return (text, project, tags, due date) and whether the text was shared, or refuse the issue."""
    if not sync.encodable(issue["title"], issue["body"]):
        raise Refused("it holds half of a character, which cannot be saved.")
    # Stripped first: a pattern for the spaces at the end would try every one of them again and again.
    match = BODY.fullmatch((issue["body"] or "").replace("\r\n", "\n").strip())
    if not match:
        raise Refused("this issue does not have the parts of the form. Open a new one with the form.")
    given = {k: "" if v.strip() == "_No response_" else v.strip() for k, v in match.groupdict().items()}
    if not given["text"]:
        raise Refused("the text is empty.")
    title = issue["title"].strip()
    text = given["text"] if title in ("", TITLE) else f"{title}\n\n{given['text']}"
    if kinds := sorted({kind for value in (text, *given.values()) for kind in guard.find(value)}):
        raise Refused(f"this looks like it contains a {', '.join(kinds)}. Delete this issue, because GitHub keeps "
                      "earlier versions of its text.")
    marked = shared(text)
    if len(text.encode()) > store.NOTE_LIMIT:
        raise Refused("the text is over 100 KB, the limit of one note.")
    try:
        tags = brain.clean_tags(given["tags"].split(","))
    except ValueError:
        raise Refused("use at most 64 tags of 128 characters each.") from None
    try:
        organize.check_tags(*tags)
    except ValueError:
        raise Refused("one of the tags is reserved for other tools.") from None
    try:
        due = brain.day(given["due"], "Due date")
    except ValueError:
        raise Refused("the due date must be a real date such as 2026-01-31.") from None
    return (text, given["project"], tags, due), marked


def known_project(snapshot, name):
    try:
        name = brain.named_project(snapshot, name) or "default"
    except ValueError:
        raise Refused("more than one project has this alias. Use the name of the project.") from None
    names = {"default", *(p for r in snapshot.entries.values() if not r.get("deleted_at") for p in brain.projects_of(r))}
    # The keyboard of a phone starts a word with a capital letter.
    alike = [name] if name in names else [n for n in names if n.casefold() == name.casefold()]
    if len(alike) != 1:
        raise Refused("no project has this name. Use a project that has notes, or leave the field empty.")
    return alike[0]


def source_of(issue):
    return f"phone:{issue['fullDatabaseId']}"


def earlier(key, number):
    return (f"note {key} was made from an earlier version of this issue. To review the newer text, run: "
            f"cli.py phone_import --update {number}")


def save(issue, others):
    """Save the note of an issue once, and return it. It counts as saved even if it was changed or deleted here since."""
    source = source_of(issue)
    # The same ID on every computer. Two imports then cannot make two notes.
    key, (given, marked) = sync.digest(source)[:32], parsed(issue)
    fields = dict(id=key, source=source, source_checksum=sync.checksum(json.dumps(given)))
    others = others or marked

    def change(snapshot):
        try:
            if row := snapshot.entries.get(key):
                if row.get("source_checksum") != fields["source_checksum"] and not holds(row, *given):
                    raise Refused(earlier(key, issue["number"]))
                return row, {}
            row = new_note(snapshot, given, marked, others, fields)
        except Refused as error:
            # Returned, because the log of writes would list an exception as a failed write at every start.
            return error, {}
        return lambda rows: rows[key], {key: row}
    found = store.mutate(change, "Import from phone", writer=writer_of(others))
    if isinstance(found, Refused):
        raise found
    return found


def holds(row, text, project, tags, due):
    """Tell whether the user already made the same change in the note."""
    return ((row["text"], row["project"].casefold(), row.get("due")) == (text, (project or "default").casefold(), due)
            and set(tags) <= set(row["tags"]))


def writer_of(others):
    return store.OTHERS if others else store.USER


def new_note(snapshot, given, marked, others, fields):
    # The checksum and holds() keep the text as written, so notes that were saved before are still recognised.
    written, project, tags, due = given
    text = re.sub(r"https?://\S+", cleaned, written, flags=re.IGNORECASE) if marked else written
    project = known_project(snapshot, project)
    if other := next((r["id"] for r in snapshot.entries.values() if brain.in_use(r) in ((written, project), (text, project))), None):
        raise Refused(f"note {other} already has this text.")
    row = store.new_entry(text, project) | fields | dict(tags=tags)
    if due:
        row["due"] = due
    if others:
        row["from_others"] = True
    try:
        store.prepared(snapshot, {row["id"]: row}, writer=writer_of(others))
    except ValueError:
        # Without this, one issue would stop the import of all later ones.
        raise Refused("it did not pass the checks for a new note.") from None
    return row


def said(issue, message):
    return any(message in ((c or {}).get("body") or "") for c in issue["comments"]["nodes"])


def waiting(repo):
    """Return the login that gh uses, and the open issues with the label of the form, oldest first."""
    (owner, name), found, after = repo.split("/"), [], None
    while True:
        answer = store.graphql(WAITING, owner=owner, name=name, label=LABEL, after=after)
        page = answer["repository"]["issues"]
        found += filter(None, page["nodes"])
        after = page["pageInfo"]["endCursor"]
        if not page["pageInfo"]["hasNextPage"]:
            return answer["viewer"]["login"], found


# ---- text that changed while its issue was closed ----

def version(issue):
    """Return the mark of a title and body. A comment carries it, so every computer knows which text it was about."""
    return f"<!-- sbg {sync.checksum(json.dumps([issue['title'], issue['body']]))} -->"


def missed(issue):
    """Return why a closed issue has to be open again: its title or body is not what the note was made from."""
    # Without a mark an older program or a person closed it. The same mark means that this text was dealt with.
    if not said(issue, "<!-- sbg ") or said(issue, version(issue)):
        return None
    row = store.load().entries.get(sync.digest(source_of(issue))[:32])
    if not row:
        return None
    try:
        given = parsed(issue)[0]
    except Refused as error:
        return str(error)
    if row.get("source_checksum") != sync.checksum(json.dumps(given)) and not holds(row, *given):
        return earlier(row["id"], issue["number"])
    return None


def reopen_missed(key, issue, result):
    if issue and issue["state"] == "CLOSED" and (reason := missed(issue)):
        write("reopenIssue", issueId=key)
        result["refused"].append(dict(issue=issue["number"], reason=reason))
        write("addComment", subjectId=key, body=f"Not saved: {reason}\n\n{version(issue)}")


def check_recent(repo, trusted, result):
    """Look at the closed issues that changed last, for text that no run has read after its closing."""
    owner, name = repo.split("/")
    try:
        page = store.graphql(CLOSED, owner=owner, name=name, label=LABEL)["repository"]["issues"]
        for issue in filter(None, page["nodes"]):
            if login(issue["author"]) in trusted:
                reopen_missed(issue["id"], issue, result)
    except RuntimeError:
        # The import goes on, and the next run looks again.
        pass


def import_notes(allow=(), me=""):
    """Save the waiting issues of the owner, of me and of the logins in allow. Each is saved, then commented on, then closed.

    me: the login whose text alone is the user's own, by default the one that gh uses. A workflow runs as an app and has to say
    it, or all text counts as text by others. stopped in the result says why a run ended early.
    """
    # The dashboard and several AI clients can start at the same moment.
    with store.locked(settings_path()):
        return import_waiting(allow, me)


def trusted_logins(owner, me, allow):
    # Without the empty name, which login() gives to apps and to deleted accounts.
    return {owner, *(a.casefold() for a in (me, *allow))} - {""}


def import_waiting(allow=(), me=""):
    snapshot = store.load()
    if snapshot.format == 1:
        raise ValueError(f"Notes from a phone need the current storage format. {store.MIGRATE_HINT}")
    owner = snapshot.repo.split("/")[0].casefold()
    viewer, listed = waiting(snapshot.repo)
    me = me or viewer
    trusted = trusted_logins(owner, me, allow)
    ours = [i["id"] for i in listed if login(i["author"]) in trusted]
    result = dict(saved=[], refused=[], unfinished=[], left_alone=len(listed) - len(ours), more=False, stopped="")
    check_recent(snapshot.repo, trusted, result)
    try:
        handle(ours, me, result)
    except (RuntimeError, ValueError, OSError) as error:
        if not (result["saved"] or result["refused"]):
            raise
        # What was done before is still reported.
        result.update(stopped=str(error), more=True)
        if isinstance(error, limits.Deferred):
            result["waits"] = True
    result["unfinished"] = list(dict.fromkeys(result["unfinished"]))
    return result


def handle(ours, me, result):
    done = 0
    for key in ours:
        # A refused issue that has its comment costs no write, so it cannot keep later ones waiting.
        if done == LIMIT:
            result["more"] = True
            return
        # Read again, because another computer may have handled it since.
        issue = store.graphql(ISSUE, id=key)["node"]
        if not issue or issue["state"] != "OPEN":
            continue
        number = issue["number"]
        try:
            row = save(issue, by_others(issue, me))
        except Refused as error:
            message, row = f"Not saved: {error}", None
            result["refused"].append(dict(issue=number, reason=str(error)))
        else:
            held = "instructions" if digests.is_held(row) else None
            message = f"Saved as note {row['id']}."
            result["saved"].append(dict(issue=number, id=row["id"], **digests.held_result(held)))
        done += bool(row) or not said(issue, message)
        try:
            # An earlier run may have stopped between the two.
            if not said(issue, message):
                write("addComment", subjectId=key, body=f"{message}\n\n{version(issue)}")
            if row:
                write("closeIssue", issueId=key, stateReason="COMPLETED")
        except limits.Deferred:
            # Every later issue would wait too.
            raise
        except RuntimeError:
            # The note is safe. The next run finds it and does the rest.
            result["unfinished"].append(number)
        # Also after a lost answer: the issue can be closed with text that was not read.
        if row:
            try:
                reopen_missed(key, store.graphql(ISSUE, id=key)["node"], result)
            except RuntimeError:
                result["unfinished"].append(number)


# ---- the newer text of a saved issue ----

def edited_here(row):
    """Tell whether the text was changed here. An import changes the text only together with the checksum."""
    versions = [row, *(h["before"] for h in reversed(row["history"]))]
    taken = itertools.takewhile(lambda v: v.get("source_checksum") == row.get("source_checksum"), versions)
    return list(taken)[-1]["text"] != row["text"]


def review(number, seen="", allow=()):
    """Show the newer text of an open issue next to its note. With seen from that preview, write it into the note."""
    snapshot = store.load()
    if snapshot.format == 1:
        raise ValueError(f"Notes from a phone need the current storage format. {store.MIGRATE_HINT}")
    me, listed = waiting(snapshot.repo)
    trusted = trusted_logins(snapshot.repo.split("/")[0].casefold(), me, allow)
    found = next((i["id"] for i in listed if i["number"] == number and login(i["author"]) in trusted), None)
    if not found:
        raise ValueError("No open issue with this number waits for the import.")
    issue = store.graphql(ISSUE, id=found)["node"]
    if not issue or issue["state"] != "OPEN":
        raise ValueError("No open issue with this number waits for the import.")
    try:
        (written, name, tags, due), marked = parsed(issue)
        others = by_others(issue, me) or marked
        text = re.sub(r"https?://\S+", cleaned, written, flags=re.IGNORECASE) if marked else written
    except Refused as error:
        raise ValueError(f"Not updated: {error}") from None
    key = sync.digest(source_of(issue))[:32]
    check = sync.checksum(json.dumps((written, name, tags, due)))

    def current(snapshot):
        # Nothing of a note that is in the trash, waits for review or is left out is shown.
        row = next((r for r in brain.live(snapshot) if r["id"] == key), None)
        if not row:
            raise ValueError("The note of this issue cannot be updated: it was never saved, is in the trash, waits "
                             "for review or is left out.")
        if row.get("source_checksum") == check or holds(row, written, name, tags, due):
            raise ValueError("The note has nothing to take from this issue. The next import closes it.")
        if sync.trusted(row):
            raise ValueError(f"Note {key} is one that you confirmed or approved, so text from outside does not replace it.")
        if edited_here(row):
            raise ValueError(f"Note {key} was changed here, so it is not overwritten. Make the change in the note, "
                             "or write a new issue for it.")
        return row

    row = current(snapshot)
    # The date that was set here stays.
    day = dict(due=due) if due and not sync.dated_here(row) else {}
    shown = f"{row['revision']}.{check}"
    if seen != shown:
        if seen:
            raise ValueError("The note or the issue changed since the preview. Run it again without --seen.")
        hidden = others and digests.waits(text, row)
        moved = name and name.casefold() != row["project"].casefold()
        return dict(issue=number, id=key, current=row["text"], newer=digests.NOT_SHOWN if hidden else text,
                    new_tags=[digests.NOT_SHOWN if others and digests.waits(t) else t for t in sorted(set(tags) - set(row["tags"]))], **day, **(dict(project_stays=row["project"]) if moved else {}),
                    **(dict(from_others=store.FROM_OTHERS) if others or store.from_others(row) else {}), saved=False, seen=shown)

    def change(snapshot):
        row = current(snapshot)
        if f"{row['revision']}.{check}" != seen:
            raise ValueError("This memory changed elsewhere. Run the preview again.")
        new = store.revise(row, "update", text=text, source_checksum=check, tags=list(dict.fromkeys([*row["tags"], *tags])),
                           **(dict(from_others=True) if others else {}), **day)
        brain.refuse_duplicate(snapshot, {}, row, store.admit(new, row, snapshot, writer_of(others)))
        return lambda rows: digests.hold_of(rows[key]), {key: new}
    held = store.mutate(change, "Import from phone", writer=writer_of(others))
    return dict(issue=number, id=key, saved=True, **digests.held_result(held))


# ---- settings of this computer ----

def settings_path():
    return store.cache_path(store.repository()).with_suffix(".phone")


def settings():
    """Return whether to import at the start, and the allowed logins. A damaged file allows nothing."""
    try:
        data = json.loads(settings_path().read_text("utf-8"))
        if type(data["at_start"]) is bool and type(data["allow"]) is list and all(isinstance(a, str) for a in data["allow"]):
            return dict(at_start=data["at_start"], allow=list(data["allow"]))
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        pass
    return dict(at_start=False, allow=[])


def command(on=False, off=False, allow=None, update=0, seen=""):
    """Import now, or only change the settings when one is given. The logins replace the earlier ones."""
    if update:
        return review(update, seen, settings()["allow"])
    if seen:
        raise ValueError("Pass --seen only with --update.")
    if not (on or off or allow is not None):
        return import_notes(settings()["allow"])
    # Two programs that change different settings at once must keep both.
    with store.locked(settings_path().with_name("phone-settings")):
        return change(on, off, allow)


def logins(given):
    found = [a.strip().removeprefix("@") for a in given if a.strip()]
    if not all(re.fullmatch(r"[\w-]{1,50}", a, re.ASCII) for a in found):
        raise ValueError("Give GitHub logins, such as --allow octocat.")
    return found


def change(on, off, allow):
    chosen = settings()
    if allow is not None:
        chosen["allow"] = logins(allow)
    if on or off:
        chosen["at_start"] = on
    activity.replace(settings_path(), [chosen])
    return chosen


def start():
    """Import in the background if the user turned it on. The program never waits for it and never fails because of it."""
    try:
        chosen = settings()
    except ValueError:
        # No repository is set. The program itself says so.
        return
    if chosen["at_start"]:
        threading.Thread(target=quietly, args=(chosen["allow"],), daemon=True).start()


def quietly(allow):
    try:
        with limits.background():
            problem = import_notes(allow)["stopped"]
    except limits.Deferred as error:
        problem = str(error)
    except Exception as error:
        problem = type(error).__name__
    if problem:
        # Standard output belongs to the MCP client.
        print(f"The import of notes from the phone stopped ({problem}). Run: cli.py phone_import", file=sys.stderr)
