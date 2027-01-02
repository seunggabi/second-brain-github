"""The people who use the repository of a team profile. GitHub decides every right, and nothing is kept here.

Only profile_add --team marks a profile as a team in its profile.json. Without the mark nothing is changed, and with it nothing of it is shown after the access ended. See store.access_ended.
"""
import contextlib
import json
import os
import re

import brain
import digest
import organize
import profiles
import proposals
import store
import tasks

ROLES = dict(read="pull", write="push", admin="admin")
SHOWN = 20
ONE_ROLE = ("GitHub has one role for other people in a repository of a personal account: write. "
            "For read and admin the repository must belong to an organization. Nothing was changed.")
NOT_RECORDED = ("A task counts as theirs when its owed-by name is this GitHub account. A task with another name, such as a first "
                "name, is not found. Notes have no owner: they stay, and so does the Git history.")


@contextlib.contextmanager
def acting(account):
    before = os.environ.get("BRAIN_GH_USER")
    os.environ["BRAIN_GH_USER"] = account
    try:
        yield
    finally:
        os.environ.pop("BRAIN_GH_USER")
        if before is not None:
            os.environ["BRAIN_GH_USER"] = before


def personal():
    """Return the repository that programs without a profile use and its account, as setup keeps them. None without a setup."""
    try:
        found = json.loads((profiles.base() / "config.json").read_text("utf-8"))
        repo, account = found["repo"], found["account"]
        if re.fullmatch(r"[\w-]+/[\w.-]+", repo, re.ASCII) and re.fullmatch(r"[\w-]+", account, re.ASCII):
            return repo, account
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError):
        pass
    raise ValueError("The settings of setup cannot be read, so nobody knows which repository is your personal one. "
                     "Run setup again. Nothing was changed.")


def number_of(repo, account, whose):
    """Return the ID that GitHub keeps for a repository. It stays the same after a rename and a transfer."""
    try:
        with acting(account):
            return int(store.api(f"repos/{repo}")["id"])
    except (RuntimeError, ValueError, KeyError, TypeError, OSError):
        raise ValueError(f"GitHub did not show the repository of {whose}, so nobody can tell whether it is this one. Nothing was changed.") from None


def keep_apart(number, profile):
    """Refuse a repository that is used without a profile, or by a profile that is not marked as a team."""
    others = [(*found, "your personal notes")] if (found := personal()) else []
    others += [(*profiles.read(name), f"the profile {name}, which is not marked as a team")
               for name in profiles.show()["profiles"] if name != profile and not profiles.team(name)]
    for repo, account, whose in others:
        if number_of(repo, account, whose) == number:
            raise ValueError(f"This is the repository of {whose}. It is never shared. Nothing was changed.")


def same(one, other):
    return one.casefold() == other.casefold()


def role_of(item):
    rights = item.get("permissions") or {}
    return "admin" if rights.get("admin") else "write" if rights.get("push") else "read"


def pages(path):
    found = []
    while True:
        batch = store.api(f"{path}?per_page=100&page={len(found) // 100 + 1}")
        found += batch
        if len(batch) < 100:
            return found


def look(repo, account):
    """Ask GitHub who can use the repository. members and invitations are None when this account may not see them."""
    about = store.api(f"repos/{repo}")
    if not same(about["full_name"], repo):
        raise ValueError("The repository has another name on GitHub now. Make a new profile with that name.")
    owner, role, members, invitations = about["owner"], role_of(about), None, None
    if role != "read":
        try:
            members = [dict(account=p["login"], role=role_of(p)) for p in pages(f"repos/{repo}/collaborators")]
        except RuntimeError as error:
            # Only a member of the organization may see the list.
            if not getattr(error, "denied", False):
                raise
    if role == "admin":
        invitations = [dict(account=(i.get("invitee") or {}).get("login") or "an email address", role=dict(pull="read", push="write").get(
            i["permissions"], i["permissions"]), id=i["id"], expired=bool(i.get("expired"))) for i in pages(f"repos/{repo}/invitations")]
    return dict(number=int(about["id"]), owner=owner["login"], organization=owner["type"] == "Organization", private=about["private"], role=role,
                members=members, invitations=invitations, shared=owner["type"] == "Organization" or not same(owner["login"], account)
                or len(members or ()) > 1 or bool(invitations))


def without_id(items):
    return [{k: v for k, v in i.items() if k != "id" and v is not False} for i in items]


def described(name):
    repo, account = profiles.read(name)
    status = dict(profile=name, status="It uses the repository of your personal notes, which is never a team.")
    own = personal()
    if own and same(own[0], repo):
        return status
    with acting(account):
        found = look(repo, account)
    # A list changes nothing, so it goes on when the personal repository cannot be asked.
    with contextlib.suppress(ValueError):
        if own and number_of(*own, "your personal notes") == found["number"]:
            return status
    unseen = "GitHub does not show them to this account."
    return dict(profile=name, marked_as_team=profiles.team(name), repo=repo, private=found["private"], shared=found["shared"], owner=found["owner"],
                you=dict(account=account, role=found["role"]),
                members=unseen if found["members"] is None else found["members"],
                invitations=unseen if found["invitations"] is None else without_id(found["invitations"]))


def listing():
    """Describe each profile. A fault of one does not hide the others."""
    rows = []
    for name in profiles.show()["profiles"]:
        try:
            rows.append(described(name))
        except (ValueError, RuntimeError, OSError) as error:
            rows.append(dict(profile=name, status="GitHub does not let its account read the repository. Access ended, or the sign-in must be renewed."
                             if getattr(error, "denied", False) else str(error)))
    return rows or dict(status="There is no profile on this computer, so there is no team. See docs/team.md.")


# ---- changes ----

def named(items, user):
    return next((i for i in items if same(i["account"], user)), None)


def account_of(user):
    """Return the name as GitHub writes it, and its node ID."""
    try:
        found = store.api(f"users/{user}")
    except RuntimeError as error:
        if getattr(error, "missing", False):
            raise ValueError(f"GitHub knows no account {user}. Nothing was changed.") from None
        raise
    if found["type"] != "User":
        raise ValueError(f"{found['login']} is no account of a person. Nothing was changed.")
    return found["login"], found["node_id"]


def allowed(found, action, user, role, me):
    """Return the member and the open invitation of this person, or refuse what must not happen."""
    if found["role"] != "admin" or found["members"] is None or found["invitations"] is None:
        raise ValueError(f"Only an admin of the repository can change who uses it. This account can: {found['role']}. Nothing was changed.")
    member, invitation = named(found["members"], user), named(found["invitations"], user)
    if action == "add":
        if member or invitation:
            raise ValueError(f"{user} has {'the role ' + member['role'] if member else 'an open invitation'} already. "
                             f"Use {'team role' if member else 'team remove to take it back'}. Nothing was changed.")
    else:
        if same(user, found["owner"]):
            raise ValueError("The owner of the repository can be neither removed nor lowered. Nothing was changed.")
        if member and member["role"] == "admin" and role != "admin" and sum(m["role"] == "admin" for m in found["members"]) == 1:
            raise ValueError("This is the last admin, who can be neither removed nor lowered. Nothing was changed.")
        if same(user, me):
            raise ValueError("This is your own account. Ask another admin. Nothing was changed.")
        if action == "role" and not member:
            raise ValueError(f"{user} is no member" + (" yet: the invitation is open. Take it back with team remove, then add again." if invitation else ".")
                             + " Nothing was changed.")
    if role and role != "write" and not found["organization"]:
        raise ValueError(ONE_ROLE)
    return member, invitation


def assigned(snapshot, user):
    """Return the open tasks that name this account in owed-by. A note that waits for approval is no task yet."""
    held = {r["id"] for r in digest.waiting(snapshot)}
    return [r for r in snapshot.entries.values() if r.get("task") not in (None, "", "done") and r["status"] != "deprecated"
            and not r.get("deleted_at") and r["id"] not in held
            and any(same(person.strip().removeprefix("@"), user) for person in brain.tagged(r, brain.OWED_BY))]


def left_behind(snapshot, user, node, to):
    """Show what this person has to do with in this repository, and in no other."""
    todo = assigned(snapshot, user)
    held = {r["id"] for r in digest.waiting(snapshot)}
    waiting = [r for r in snapshot.entries.values() if r["id"] in held or not r.get("deleted_at") and digest.is_proposal(r)]
    # The original format has one file for all notes, so no commit names the writer of one.
    pulls = [p["number"] for p in pages(f"repos/{snapshot.repo}/pulls") if p["head"]["ref"].startswith(proposals.PREFIX) and same((p["user"] or {}).get("login", ""), user)]
    theirs = None if snapshot.format == 1 else store.changed_by(snapshot, waiting, node)
    return dict(
        open_tasks=dict(count=len(todo), first=[dict(id=r["id"], project=r["project"], title=organize.title(r), **(dict(
            tags_before=r["tags"], tags_after=handed(r["tags"], user, to)) if to else {}), **store.mark(r)) for r in todo[:SHOWN]],
                        then=f"They go to {to}." if to and todo else "They stay with this name. To hand them over, stop here and add --tasks-to USER."
                        if todo else "nothing to hand over"),
        # Their text can hold orders to an AI or broken lines, so only the place is named.
        waiting_for_approval="GitHub did not say who wrote them." if theirs is None else dict(
            count=len(theirs), first=[dict(id=r["id"], project=r["project"]) for r in theirs[:SHOWN]],
            then="They stay and wait. Read them with review_held or in the dashboard." if theirs else "none"),
        open_proposals=f"Pull requests {', '.join(map(str, pulls))} stay open. Decide with proposals." if pulls else "none",
        not_recorded=NOT_RECORDED)


def handed(tags, user, to):
    """Put one name in the place of another. Everybody else who owes the task stays."""
    def names(tag, person):
        return tag.startswith(brain.OWED_BY) and same(tag.removeprefix(brain.OWED_BY).strip().removeprefix("@"), person)
    there, kept = any(names(t, to) for t in tags), []
    for tag in tags:
        if not names(tag, user):
            kept.append(tag)
        elif not there:
            kept.append(brain.OWED_BY + to)
            there = True
    return kept


def hand_over(user, to):
    def change(snapshot):
        rows = assigned(snapshot, user)
        return len(rows), {r["id"]: store.revise(r, "update", tags=handed(r["tags"], user, to)) for r in rows}
    return store.mutate(change, "Edit several memories")


def sent(path, payload, method):
    """Send a change. Return whether GitHub confirmed it. What it holds afterwards is read in any case."""
    try:
        store.api(path, payload, method)
    except store.Unconfirmed:
        return False
    return True


def command(action, user, new_role, role, tasks_to, agree):
    """agree(preview, question) shows what would happen and returns whether the person said yes."""
    if action == "list":
        if user or new_role or role or tasks_to:
            raise ValueError("The list takes no name and no option.")
        return listing()
    role = new_role if action == "role" else role
    if not user or (action == "remove") == bool(role) or action != "role" and new_role or tasks_to and action != "remove":
        raise ValueError("Use: team add USER --role read|write|admin, team role USER ROLE, or team remove USER [--tasks-to USER].")
    if not all(re.fullmatch(r"[\w-]{1,100}", name, re.ASCII) for name in (user, tasks_to or "x")):
        raise ValueError("Enter the name of a GitHub account.")
    profile = profiles.chosen()
    if not profile:
        raise ValueError("Set BRAIN_PROFILE to the profile of the team. The repository that is used without a profile is never shared.")
    repo, me = store.repository(), os.environ["BRAIN_GH_USER"]
    if not profiles.team():
        raise ValueError(f"The profile {profile} is not marked as a team, so nobody gets access to it. If other people should use its "
                         "repository, run its profile_add again with --team. Nothing was changed.")
    # Refuses a public repository too.
    store.repository_info(repo)
    found = look(repo, me)
    keep_apart(found["number"], profile)
    before = allowed(found, action, user, role, me)
    member, invitation = before
    preview = dict(profile=profile, repo=repo, action=action, account=user, now=member["role"] if member else
                   f"invited as {invitation['role']}" if invitation else "no access")
    if action == "remove":
        return removed(found, before, preview, user, tasks_to, repo, me, agree)
    if member and member["role"] == role:
        return dict(preview, status="This is the role already. Nothing was changed.")
    user, _ = account_of(user)
    preview.update(account=user, after=role, means=dict(
        read="Reads every note, with its whole history. Can keep a copy.",
        write="Reads, changes and deletes every note of everybody here, also notes that others wrote.",
        admin="Does all of this, decides who has access, and can delete the repository.")[role])
    if not agree(preview, f"{'Give' if action == 'role' else 'Invite'} {user} {'the role ' if action == 'role' else 'with the role '}{role}?"):
        return dict(status="Nothing was changed.")
    still(found, before, profile, repo, action, user, role, me)
    confirmed = sent(f"repos/{repo}/collaborators/{user}", dict(permission=ROLES[role]) if found["organization"] else {}, "PUT")
    member, invitation = state_of(repo, me, user)
    if not any(i and i["role"] == role for i in (member, invitation)):
        raise RuntimeError(unlike(user, member, invitation, confirmed))
    return dict(profile=profile, account=user, role=role, status="GitHub has an open invitation. Access begins when the person accepts it."
                if invitation else "GitHub holds this role now.")


def still(found, before, profile, repo, action, user, role, me):
    """Look again right before a change, because a repository can get another name or other members during the question."""
    now = look(repo, me)
    keep_apart(now["number"], profile)
    if now["number"] != found["number"] or not profiles.team() or allowed(now, action, user, role, me) != before:
        raise ValueError("The repository or its members changed meanwhile. Start again. Nothing was changed.")


def state_of(repo, me, user):
    try:
        found = look(repo, me)
    except (RuntimeError, ValueError, OSError) as error:
        raise RuntimeError(f"The change was sent, but GitHub did not show the result. Look with team, then run the same command again. {error}") from None
    return named(found["members"] or [], user), named(found["invitations"] or [], user)


def unlike(user, member, invitation, confirmed):
    now = f"{user} has {'the role ' + member['role'] if member else 'an open invitation' if invitation else 'no access'} now."
    return (f"{now} GitHub took the change, but the access can also come from a team or a rule of the organization, which only its owner changes there."
            if confirmed else f"{now} GitHub did not confirm the change. Run the same command again.")


def removed(found, before, preview, user, to, repo, me, agree):
    """Hand over first, then remove. Each step looks at what GitHub holds, so that the same command goes on after a stop."""
    member, invitation = before
    if to:
        heir = named(found["members"], to)
        if same(to, user) or not heir or heir["role"] == "read":
            raise ValueError("--tasks-to needs another member who can write. Nothing was changed.")
        to = heir["account"]
    name, node = account_of(user)
    snapshot = store.load()
    left = left_behind(snapshot, name, node, to)
    moving = bool(to and left["open_tasks"]["count"])
    if not (member or invitation or moving):
        return dict(preview, **left, status="This account has no access. Nothing was changed.")
    after = ("no access from GitHub. What the person copied before stays with them." if member or invitation else "no access, as before")
    if not agree(dict(preview, account=name, after=after, **left),
                 f"{'Hand over the tasks and remove' if moving else 'Remove'} {name}?" if member or invitation else "Hand over the tasks?"):
        return dict(status="Nothing was changed.")
    check = (found, before, preview["profile"], repo, "remove", user, None, me)
    still(*check)
    count = hand_over(name, to) if to else 0
    done = dict(profile=preview["profile"], account=name, tasks_handed_over=count)
    if member or invitation:
        try:
            if to:
                # The commit took a while.
                still(*check)
            confirmed = sent(f"repos/{repo}/collaborators/{name}" if member else f"repos/{repo}/invitations/{invitation['id']}", None, "DELETE")
            member, invitation = state_of(repo, me, user)
            if member or invitation:
                raise RuntimeError(unlike(user, member, invitation, confirmed))
        except (RuntimeError, ValueError) as error:
            said = str(error).replace("Nothing was changed.", "Nobody was removed.")
            raise RuntimeError(f"{said} Tasks handed over: {count}.") from None
    return dict(done, status="GitHub holds no access for this account now. The Git history and the notes stay.")
