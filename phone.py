"""Notes from a phone: an issue form in the private data repository, and the import of the issues made with it.

The author and the editors of an issue come from the GitHub API, never from its text. A result holds issue numbers, note
IDs and fixed reasons, never the text of a note.
"""
import json
import re
import sys
import threading

import activity
import brain
import digest as digests
import guard
import organize
import profiles
import store
import sync

LABEL, TITLE = "second-brain-note", "Note"
PATH = ".github/ISSUE_TEMPLATE/second-brain-note.yml"
# Each note takes three writes, and GitHub allows about 80 a minute.
LIMIT = 20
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
BODY = re.compile(r"\s*### Text\n\n(?P<text>.*)\n\n### Project\n\n(?P<project>[^\n]*)\n\n### Tags\n\n(?P<tags>[^\n]*)"
                  r"\n\n### Due date\n\n(?P<due>[^\n]*)\s*", re.DOTALL)
REPOSITORY = """query($owner:String!,$name:String!,$label:String!){repository(owner:$owner,name:$name){
id hasIssuesEnabled label(name:$label){id}}}"""
WAITING = """query($owner:String!,$name:String!,$label:String!,$after:String){repository(owner:$owner,name:$name){
issues(first:100,after:$after,states:OPEN,labels:[$label],orderBy:{field:CREATED_AT,direction:ASC}){
nodes{id author{__typename login}} pageInfo{hasNextPage endCursor}}}}"""
ISSUE = """query($id:ID!){node(id:$id){...on Issue{number state title body fullDatabaseId author{login}
userContentEdits(first:100){totalCount nodes{editor{login}}}
timelineItems(last:100,itemTypes:[RENAMED_TITLE_EVENT]){nodes{...on RenamedTitleEvent{actor{login}}}}
comments(last:100){nodes{body}}}}}"""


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


# ---- the import ----

def login(actor):
    return ((actor or {}).get("login") or "").casefold()


def by_others(issue, owner):
    """Tell whether anybody but the owner wrote or changed the text or the title. What GitHub does not say counts as yes."""
    edits = issue["userContentEdits"]
    if not edits or edits["totalCount"] > len(edits["nodes"]):
        return True
    people = [issue["author"], *(e["editor"] for e in edits["nodes"]),
              *(e.get("actor") for e in issue["timelineItems"]["nodes"])]
    return any(login(p) != owner for p in people)


def parsed(issue):
    """Return (text, project, tags, due date) as written, or refuse the issue."""
    match = BODY.fullmatch((issue["body"] or "").replace("\r\n", "\n"))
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
    return text, given["project"], tags, due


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


def save(issue, others):
    """Save the note of an issue once, and return it. It counts as saved even if it was changed or deleted here since."""
    source = f"phone:{issue['fullDatabaseId']}"
    # The same ID on every computer. Two imports then cannot make two notes.
    key = sync.digest(source)[:32]

    def change(snapshot):
        if key in snapshot.entries:
            return snapshot.entries[key], {}
        try:
            row = new_note(snapshot, issue, others, dict(id=key, source=source))
        except Refused as error:
            # Returned, because the log of writes would list an exception as a failed write at every start.
            return error, {}
        return row, {key: row}
    found = store.mutate(change, "Import from phone")
    if isinstance(found, Refused):
        raise found
    return found


def new_note(snapshot, issue, others, fields):
    text, project, tags, due = parsed(issue)
    project = known_project(snapshot, project)
    if other := next((r["id"] for r in snapshot.entries.values() if brain.in_use(r) == (text, project)), None):
        raise Refused(f"note {other} already has this text.")
    if due:
        fields["due"] = due
    if others:
        fields["from_others"] = True
    row = store.new_entry(text, project) | fields | dict(tags=tags)
    if others and digests.passages(row):
        row = digests.hold(row, "instructions")
    try:
        store.prepared(snapshot, {row["id"]: row})
    except ValueError:
        # Without this, one issue would stop the import of all later ones.
        raise Refused("it did not pass the checks for a new note.") from None
    return row


def said(issue, message):
    return any(message in (c["body"] or "") for c in issue["comments"]["nodes"])


def waiting(repo):
    """List the open issues with the label of the form, oldest first."""
    (owner, name), found, after = repo.split("/"), [], None
    while True:
        page = store.graphql(WAITING, owner=owner, name=name, label=LABEL, after=after)["repository"]["issues"]
        found += page["nodes"]
        after = page["pageInfo"]["endCursor"]
        if not page["pageInfo"]["hasNextPage"]:
            return found


def import_notes(allow=()):
    """Save the waiting issues of the owner and of the logins in allow. Each is saved, then commented on, then closed."""
    # The dashboard and several AI clients can start at the same moment.
    with store.locked(settings_path()):
        return import_waiting(allow)


def import_waiting(allow=()):
    snapshot = store.load()
    if snapshot.format == 1:
        raise ValueError(f"Notes from a phone need the current storage format. {store.MIGRATE_HINT}")
    owner = snapshot.repo.split("/")[0].casefold()
    trusted = {owner, *(a.casefold() for a in allow)}
    listed = waiting(snapshot.repo)
    # An app can have the name of a person.
    ours = [i["id"] for i in listed if (i["author"] or {}).get("__typename") == "User" and login(i["author"]) in trusted]
    result = dict(saved=[], refused=[], unfinished=[], left_alone=len(listed) - len(ours), more=False)
    done = 0
    for key in ours:
        # A refused issue that has its comment costs no write, so it cannot keep later ones waiting.
        if done == LIMIT:
            result["more"] = True
            break
        # Read again, because another computer may have handled it since.
        issue = store.graphql(ISSUE, id=key)["node"]
        if not issue or issue["state"] != "OPEN":
            continue
        number = issue["number"]
        try:
            row = save(issue, by_others(issue, owner))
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
                write("addComment", subjectId=key, body=message)
            if row:
                write("closeIssue", issueId=key, stateReason="COMPLETED")
        except RuntimeError:
            # The note is safe. The next run finds it and does the rest.
            result["unfinished"].append(number)
    return result


# ---- settings of this computer ----

def settings_path():
    return store.cache_path(store.repository()).with_suffix(".phone")


def settings():
    """Return whether to import at the start, and the allowed logins. A damaged file allows nothing."""
    try:
        data = json.loads(settings_path().read_text("utf-8"))
        if type(data["at_start"]) is bool and all(isinstance(a, str) for a in data["allow"]):
            return dict(at_start=data["at_start"], allow=list(data["allow"]))
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        pass
    return dict(at_start=False, allow=[])


def command(on=False, off=False, allow=None):
    """Import now, or only change the settings when one is given. The logins replace the earlier ones."""
    chosen = settings()
    if not (on or off or allow is not None):
        return import_notes(chosen["allow"])
    if allow is not None:
        chosen["allow"] = [a.strip().removeprefix("@") for a in allow if a.strip()]
        if not all(re.fullmatch(r"[\w-]{1,50}", a, re.ASCII) for a in chosen["allow"]):
            raise ValueError("Give GitHub logins, such as --allow octocat.")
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
        import_notes(allow)
    except Exception as error:
        # Standard output belongs to the MCP client.
        print(f"Notes from the phone were not imported ({type(error).__name__}). Run: cli.py phone_import", file=sys.stderr)
