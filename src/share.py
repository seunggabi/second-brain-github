"""Copy one approved note to the repository of another profile, and take it back. Only for a person at a terminal.

A process belongs to one profile, so the part for the other repository runs in a process of its own, see there().
The ID of the copy follows from the note, the repository and how often it was shared there. A run that was stopped finds it again.
"""
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import guard
import privacy
import profiles
import store

STAYS = ("its history and earlier versions, links to other notes, its ID, source, dates and task, the name of its project and of your "
         "repository, and which program wrote it")
GIT = ("The text stays in the Git history of that repository, and with everyone who has read or copied it.")
AGAIN = "Run the same command again to go on. It makes no second copy."


class Lost(ValueError):
    """The account of the other profile cannot read or write there."""


def content(text, tags):
    import digest

    return hashlib.sha256(json.dumps([text, sorted(t for t in tags if not digest.queue_tag(t))]).encode()).hexdigest()


# ---- the part for the other repository ----

def found(snapshot, key):
    """Return the copy as GitHub has it. The hash in the tree is a check that does not rely on the files of this computer."""
    import digest

    row = snapshot.entries.get(key)
    if not row:
        return dict(found=False)
    path = store.entry_path(key)
    tree = store.api(f"repos/{snapshot.repo}/git/trees/{snapshot.head}?recursive=1")["tree"]
    if store.blob_sha(snapshot.files[path]) not in [f["sha"] for f in tree if f["path"] == path]:
        raise store.Unconfirmed("The copy could not be read back.")
    return dict(found=True, trashed=bool(row.get("deleted_at")), held=digest.is_held(row), text=row["text"], project=row["project"],
                revision=row["revision"], content=content(row["text"], row["tags"]))


def about(repo):
    """Return the number of a repository, which a new name does not change, and whether this account can write."""
    info = store.api(f"repos/{repo}")
    return dict(number=info["id"], writes=bool((info.get("permissions") or {}).get("push")))


def look(key):
    snapshot = store.load()
    if snapshot.format == 1:
        raise ValueError(f"The other repository uses the original format, which cannot take a shared note. {store.MIGRATE_HINT}")
    try:
        people = sorted(p["login"] for p in store.api(f"repos/{snapshot.repo}/collaborators?per_page=100"))
    except (RuntimeError, ValueError, KeyError, TypeError):
        people = None
    return dict(people=people, **found(snapshot, key))


def put(key, text, project, tags, written, from_others):
    import brain

    text, project = brain.clean(text, project)

    def change(snapshot):
        if key in snapshot.entries:
            return None, {}
        if other := next((k for k, r in snapshot.entries.items() if brain.in_use(r) == (text, project)), None):
            raise ValueError(f"The other repository has this text already, as {other}. Nothing was written.")
        new = store.new_entry(text, project, updated_at=store.now(), **dict(from_others=True) if from_others else {})
        return None, {key: dict(new, id=key, tags=brain.clean_tags(tags), created_at=written)}
    # The person has seen the text, but it reaches the AI of others. Orders in it wait there for a review.
    store.mutate(change, "Save memory", writer=store.OTHERS)
    return found(store.load(), key)


def trash(key, revision):
    def change(snapshot):
        row = snapshot.entries.get(key)
        if not row or row.get("deleted_at"):
            return None, {}
        if row["revision"] != revision:
            raise store.Conflict("The shared copy changed just now. Nothing was done. Run the command again.")
        return None, {key: store.revise(row, "forget", deleted_at=store.now())}
    store.mutate(change, "Move memory to trash")
    return {}


def there(asked):
    """Answer one request of ask(). This process has the profile of the other repository."""
    try:
        if store.repository().casefold() != asked.pop("repo").casefold():
            raise ValueError("The profile changed during this command. Nothing was done.")
        here, number = about(store.repository()), asked.pop("number", None)
        if asked["do"] == "about":
            return here
        if here["number"] != number:
            raise ValueError("The name of the other repository leads to another one now. Nothing was done.")
        return dict(look=look, put=put, trash=trash)[asked.pop("do")](**asked)
    except (ValueError, RuntimeError, OSError) as error:
        kind = ("lost" if isinstance(error, store.NotFound) or getattr(error, "denied", False) else
                "conflict" if isinstance(error, store.Conflict) else
                "unclear" if isinstance(error, (RuntimeError, OSError)) else "failed")
        return dict(error=kind, message=str(error))


def ask(name, repo, **asked):
    """Run there() with another profile. The text goes through the standard input, because others can read arguments."""
    env = {k: v for k, v in os.environ.items() if k not in (*profiles.SETTINGS, "GH_TOKEN", "GITHUB_TOKEN")}
    root = Path(env.get("BRAIN_CACHE_DIR", ""))
    if profiles.chosen() and root.parts[-2:] == ("profiles", profiles.chosen()):
        env["BRAIN_CACHE_DIR"] = str(root.parent.parent)
    done = subprocess.run([sys.executable, "-I", os.path.realpath(__file__)], input=json.dumps(dict(asked, repo=repo)).encode(),
                          capture_output=True, env=dict(env, BRAIN_PROFILE=name))
    try:
        answer = json.loads(done.stdout)
    except ValueError:
        raise store.Unconfirmed(f"The part for {repo} stopped without an answer. {AGAIN}") from None
    if "error" not in answer:
        return answer
    if answer["error"] == "lost":
        raise Lost(f"The account of the profile {name} cannot read or write {repo} now. Your note is unchanged. "
                   f"Ask an owner of that repository for access. {AGAIN}")
    raise dict(conflict=store.Conflict, unclear=store.Unconfirmed).get(answer["error"], ValueError)(
        answer["message"] + (f" {AGAIN}" if answer["error"] == "unclear" else ""))


# ---- what was started, on this computer ----

def records_path():
    return profiles.home() / "shares.json"


def records():
    """Return {ID of the copy: what was sent where}. It holds no text. It stays until the copy was taken back."""
    try:
        return json.loads(records_path().read_text("utf-8"))
    except FileNotFoundError:
        return {}
    except ValueError:
        raise ValueError(f"{records_path()} cannot be read, so nothing was done. Move it away to go on.") from None


def record(key, entry):
    import excluded

    with store.locked(records_path()):
        kept = {k: v for k, v in records().items() if k != key}
        excluded.replace(records_path(), json.dumps({**kept, **({key: entry} if entry else {})}))


# ---- the part for the own repository ----

def person():
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise ValueError("Run this command yourself in a terminal. It shows what leaves your repository and asks first.")


def agreed(question):
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def visible(text):
    """Show also what a terminal would hide or obey."""
    return "".join(f"<U+{ord(c):04X}>" if store.UNSEEN.match(c) or guard.unseen(c) else c for c in text)


def other(name):
    repo, account = profiles.read(name)
    if name == profiles.chosen() or repo.casefold() == store.repository().casefold():
        raise ValueError("This is the repository that the note is in. Name the profile of another one.")
    return repo, account


def marks_of(row):
    """Return where a note was shared. A file changed by hand can hold anything."""
    import portability

    marks = row.get("shared", [])
    if marks and portability.problem(dict(shared=marks), {}):
        raise ValueError("The mark of this note that says where it was shared is damaged. Nothing was done.")
    return marks


def copy_id(id, source, number, marks):
    """Name the copy. Each share after an unshare gets a new one. source, number: of the two repositories, see about."""
    return numbered(id, source, number, sum(bool(m.get("ended")) and m["number"] == number for m in marks))


def numbered(id, source, number, ended):
    return hashlib.sha256(json.dumps([source, id, number, ended]).encode()).hexdigest()[:32]


def check_mark(id, source, mark, marks):
    """Refuse a mark that somebody wrote into the file, because it could name any note there."""
    if mark["id"] in {numbered(id, source, mark["number"], n) for n in range(len(marks))}:
        return
    # A try that left no mark, or a note that is gone for good, is known only to the computer that shared it.
    kept = records().get(mark["id"], {})
    if kept.get("note") != id or kept.get("number") != mark["number"]:
        raise ValueError("The mark does not name a copy of this note, so nothing was done.")


def shareable(snapshot, id):
    """Return the note if the user has approved it and nothing keeps it here, else say why not."""
    import brain
    import digest
    import organize

    row = brain.pick(snapshot, id)
    if digest.is_digest(row):
        raise ValueError("A digest is made of other notes and names them, so it is not shared.")
    if row["status"] not in ("active", "canonical") or digest.LISTED in row["tags"]:
        raise ValueError("Only an active note that you have approved can be shared. Review it first.")
    if id not in organize.permitted(snapshot):
        raise ValueError("This note belongs to a project that you excluded, so it is not shared.")
    if any(store.DESCRIBES.match(t) for t in row["tags"]):
        raise ValueError("This note describes a project of yours, so it is not shared.")
    guard.check(row["text"], *row["tags"])
    if any(key in row["text"] for key in snapshot.entries):
        raise ValueError("The text holds the ID of a note of yours. Take it out first.")
    return row


def set_mark(id, mark):
    """Write at the note where it was shared, or that this ended. Return False if the note is gone.

    It is no edit: the revision and the history stay, so an undo does not meet it.
    """
    def change(snapshot):
        row = snapshot.entries.get(id)
        if not row:
            return False, {}
        marks = marks_of(row)
        known = next((m for m in marks if m["id"] == mark["id"]), None)
        if known and (known.get("ended") or not mark.get("ended")):
            return True, {}
        return True, {id: dict(row, shared=[*(m for m in marks if m["id"] != mark["id"]), mark])}
    return store.mutate(change, "Mark memory as shared", owns=(store.SHARED,))


def to_trash(id, text):
    def change(snapshot):
        row = snapshot.entries.get(id)
        if not row or row.get("deleted_at"):
            return None, {}
        if row["text"].strip() != text:
            raise store.Conflict("Your note and the shared copy differ now, so your note stays.")
        return None, {id: store.revise(row, "forget", deleted_at=store.now())}
    store.mutate(change, "Move memory to trash")


def finish(id, mark, copy, move):
    """Write the mark and, for a move, put the note into the trash once the copy is known to be whole."""
    record(mark["id"], dict(mark, note=id))
    marked = set_mark(id, mark)
    done = dict(status="shared", repository=mark["repo"], copy=mark["id"], waits_for_review=copy["held"])
    if not marked:
        return dict(done, note="Your note is gone from your repository, so the mark is only on this computer.")
    if not move:
        return done
    if copy["trashed"] or copy["held"]:
        return dict(done, moved=False, note="Your note stays, because the copy waits for a review or is in the trash there. Release it there, "
                                            "then run this again.")
    to_trash(id, copy["text"])
    return dict(done, moved=True, note="Your note is in the trash. undo brings it back.")


def share(id, to, project="", move=False):
    """Copy one note to the repository of another profile after a preview."""
    import brain
    import digest
    import portability

    person()
    if profiles.team():
        raise ValueError("Notes of a team profile cannot be shared from here, because the mark would show the team where the copy went.")
    repo, account = other(to)
    snapshot = store.load()
    if snapshot.format == 1:
        raise ValueError(f"Your repository uses the original format, which has no place for the mark of a shared note. {store.MIGRATE_HINT}")
    row = snapshot.entries.get(id)
    if not row:
        raise ValueError("Memory not found.")
    marks = marks_of(row)
    if len(marks) == portability.SHARES:
        raise ValueError("This note was shared too often. Save its text as a new note to share it again.")
    source, target = about(store.repository())["number"], ask(to, repo, do="about")
    number = target["number"]
    if number == source:
        raise ValueError("Both profiles lead to the same repository.")
    mark = next((m for m in marks if m["number"] == number and not m.get("ended")), None)
    if mark:
        check_mark(id, source, mark, marks)
    if mark and not move:
        return dict(status="This note is shared there already. To send a new text, run unshare first.", repository=repo, copy=mark["id"])
    key = mark["id"] if mark else copy_id(id, source, number, marks)
    there_now = ask(to, repo, do="look", number=number, key=key)
    if there_now["found"]:
        # An earlier run got this far.
        kept = records().get(key, {})
        mark = mark or dict(id=key, to=to, repo=repo, number=number, at=kept.get("at") or store.now(), content=kept.get("content") or (
            there_now["content"] if there_now["revision"] == 1 else ""))
        if there_now["trashed"]:
            set_mark(id, dict(mark, ended=store.now()))
            record(key, None)
            return dict(status="The shared copy is in the trash there, so the share has ended. Run the command again to share the note anew.",
                        repository=repo, copy=key)
        print(f"An earlier run has saved the copy in {repo}. This one only completes it.")
        if there_now["text"] != row["text"].strip():
            print("The copy has another text than your note now. To send the new one, run unshare and then share.")
        if move and not row.get("deleted_at") and not agreed("Move your note to the trash?"):
            move = False
        return finish(id, dict(mark, to=to, repo=repo), there_now, move)
    if mark:
        raise ValueError(f"The shared copy is gone from {repo}, so your note stays. Run unshare to end the share.")
    if not target["writes"]:
        raise Lost(f"The account {account} can read {repo} but not write there. Nothing was sent.")

    row = shareable(snapshot, id)
    text, project = brain.clean(row["text"], project or "default")
    guard.check(project)
    tags = [t for t in row["tags"] if not digest.RESERVED.match(digest.fold(t))]
    if tags and not agreed(f"Tags of this note: {visible(', '.join(tags))}\nSend them too?"):
        tags = []
    written, others = f"{row['created_at'][:10]}T00:00:00+00:00", store.from_others(row)
    print(preview(to, repo, account, there_now["people"], text, project, tags, written, others, row, move))
    if not agreed("Send exactly this?"):
        return dict(status="Nothing was sent.")
    if store.load().entries.get(id) != row:
        raise store.Conflict("Your note changed since the preview, so nothing was sent. Run the command again.")
    sent = content(text, tags)
    mark = dict(id=key, to=to, repo=repo, number=number, at=store.now(), content=sent)
    record(key, dict(mark, note=id))
    copy = ask(to, repo, do="put", number=number, key=key, text=text, project=project, tags=tags, written=written, from_others=others)
    if not copy["found"] or copy["content"] != sent:
        raise store.Unconfirmed(f"The copy in {repo} is not what was sent. Your note is unchanged. Look at the copy {key} there.")
    return finish(id, mark, copy, move)


def preview(to, repo, account, people, text, project, tags, written, others, row, move):
    who = "GitHub does not say who else can read it" if people is None else (
        f"read by {len(people)}{' or more' if len(people) == 100 else ''} account(s): {', '.join(people)}")
    names = [n for n in (store.repository(), row["project"]) if n != "default" and n.casefold() in text.casefold()]
    names += [f"an {k}" if k[0] in "aeiou" else f"a {k}" for k in privacy.kinds(text)]
    return "\n".join((
        f"\nTo: {repo} (private, {who})", f"Saved by: {account}", f"Project there: {visible(project)}",
        f"Tags: {visible(', '.join(tags)) or 'none'}", f"Date: {written[:10]}",
        *(["It stays marked as written by someone else."] if others else []),
        "Text:", "-" * 40, visible(text), "-" * 40,
        *([f"Look again: the text holds {visible(', '.join(names))}."] if names else []),
        f"Stays here: {STAYS}.", GIT,
        f"Your note gets a mark with the names {to} and {repo}. Everyone who can read {store.repository()} can see it.",
        *(["Your note goes to the trash after the copy was compared."] if move else [])))


def unshare(id, to="", changed_too=False):
    """Put the shared copy of a note into the trash of the other repository after a preview."""
    person()
    row = store.load().entries.get(id) or {}
    # A run that was stopped, or a note that is gone for good, has its record only on this computer.
    marks, here = marks_of(row), {k: r for k, r in records().items() if r["note"] == id}
    known = {**here, **{m["id"]: m for m in marks}}
    open_ones = [m for m in known.values() if not m.get("ended")]
    if not open_ones:
        raise ValueError("This note is not shared, as far as your repository and this computer know.")
    names = sorted({m["to"] for m in open_ones})
    if not to and len(names) > 1:
        raise ValueError(f"This note is shared more than once. Choose one with --to: {', '.join(names)}.")
    to = to or names[0]
    repo, _ = other(to)
    number = ask(to, repo, do="about")["number"]
    mark = next(({k: v for k, v in m.items() if k != "note"} for m in open_ones if m.get("number") == number), None)
    if not mark:
        raise ValueError(f"The profile {to} leads to {repo} (number {number} on GitHub), and this note is not shared there. Nothing was done. "
                         "Name a profile that leads to: " + ", ".join(f"{m['repo']} (number {m.get('number')})" for m in open_ones) + ". It may have another name now.")
    check_mark(id, about(store.repository())["number"], mark, marks)
    copy = ask(to, repo, do="look", number=number, key=mark["id"])
    if not copy["found"] and mark["id"] not in {m["id"] for m in marks}:
        # A try that never arrived. With a mark, the next share would count it as one that ended.
        record(mark["id"], None)
        return dict(status="No copy had arrived there, so there is nothing to take back.", repository=repo)
    status = "The copy was not in use there any more. The share has ended."
    if copy["found"] and not copy["trashed"]:
        changed = copy["revision"] != 1 or copy["content"] != mark["content"]
        print("\n".join((f"\nIn {repo}, project {visible(copy['project'])}, shared on {mark['at'][:10]}:", "-" * 40, visible(copy["text"]), "-" * 40)))
        if changed and not changed_too:
            raise ValueError("Someone changed this copy there since it was shared. Nothing was done. Add --changed-too to put it into the trash anyway.")
        print(f"The copy goes to the trash there. {GIT}")
        if not agreed("Put it into the trash there?"):
            return dict(status="Nothing was done.")
        ask(to, repo, do="trash", number=number, key=mark["id"], revision=copy["revision"])
        status = "The copy is in the trash there. The share has ended."
    set_mark(id, dict(mark, ended=store.now()))
    record(mark["id"], None)
    return dict(status=status, repository=repo, copy=mark["id"], note=GIT)


if __name__ == "__main__":
    print(json.dumps(there(json.load(sys.stdin))))
