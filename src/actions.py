"""Run due reminders, the weekly review, the daily count and the import from a phone in GitHub Actions while this computer is off.

`on` shows the workflow file and writes it to your private notes repository after you type yes. `off` removes it. `run` is
what the workflow calls. The log of a run holds only job names, results and counts.
"""
import argparse
import contextlib
import io
import os
import re
import sys
from datetime import date

import brain
import jobs
import limits
import maintenance
import phone
import reminders
import store

SOURCE = "seunggabi/second-brain-github"
PATH = ".github/workflows/second-brain-jobs.yml"
SCOPE = ("GitHub did not accept the workflow file. Your sign-in may not be allowed to write workflows. Allow it with: "
         "gh auth refresh --hostname github.com --scopes workflow")
WORKFLOW = """# Written by second-brain-github. Turn it off with: actions.py off
name: second brain jobs
on:
  schedule:
    - cron: "17 * * * *"
permissions: {}
concurrency:
  group: second-brain-jobs
jobs:
  run:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    permissions:
      # Read the notes, save those that you sent from a phone, and write the list of jobs to the branch %(branch)s.
      contents: write
      # Open an issue for a due note and close it when the note is resolved. Answer and close the issues from a phone.
      issues: write
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          repository: %(source)s
          ref: %(commit)s
          persist-credentials: false
      - uses: astral-sh/setup-uv@36300bab3f61b84e19f32b6bd26b7897f3c7e951 # v10.4.2
      - run: uv sync --locked --no-dev
      - run: uv run --locked --no-dev python src/actions.py run
        env:
          BRAIN_REPO: ${{ github.repository }}
          GH_TOKEN: ${{ github.token }}
          TZ: %(zone)s
          # Whose notes from a phone count as the user's own text. The workflow itself runs as an app.
          BRAIN_LOGIN: "%(login)s"
"""
ISSUES = """query($owner:String!,$name:String!,$after:String){repository(owner:$owner,name:$name){id visibility
owner{... on User{id}} issues(first:100,after:$after){nodes{id state body author{__typename login}} pageInfo{endCursor hasNextPage}}}}"""
CREATE = "mutation($input:CreateIssueInput!){createIssue(input:$input){issue{id}}}"
CLOSE = "mutation($input:UpdateIssueInput!){updateIssue(input:$input){issue{id}}}"
UNREF = "mutation($input:DeleteRefInput!){deleteRef(input:$input){clientMutationId}}"
BOT = dict(__typename="Bot", login="github-actions")
MARK = "<!-- second-brain: {} -->"
MARKED = re.compile(r"<!-- second-brain: ([^<>]+) -->")


def issues():
    """Return the repository and {key: issues} of every issue that a run opened, also those that the user closed.

    Two runs at the same moment can open two issues with one key.
    """
    owner, name = store.repository().split("/")
    found, after = {}, None
    while True:
        repo = store.graphql(ISSUES, owner=owner, name=name, after=after)["repository"]
        # Asked again here, right before anything is written to an issue.
        if repo["visibility"] != "PRIVATE":
            raise ValueError("Only private repositories are supported.")
        for issue in repo["issues"]["nodes"]:
            # Anybody who can open an issue can write a mark.
            if issue["author"] == BOT and (mark := MARKED.search(issue["body"] or "")):
                found.setdefault(mark[1], []).append(issue)
        if not repo["issues"]["pageInfo"]["hasNextPage"]:
            return repo, found
        after = repo["issues"]["pageInfo"]["endCursor"]


def open_issue(repo, key, title, body):
    # Assigned, so that GitHub notifies the owner. An organization cannot be assigned.
    owner = [repo["owner"]["id"]] if (repo.get("owner") or {}).get("id") else []
    store.graphql(CREATE, input=dict(repositoryId=repo["id"], title=title, body=f"{body}\n\n{MARK.format(key)}", assigneeIds=owner))


def remind():
    """Open one issue for each due date of a note that has none yet. An issue that was cut off from the list of jobs is found by its mark."""
    rows = reminders.due_notes()
    if not rows:
        return True, 0
    (repo, known), new = issues(), 0
    for row in rows:
        if (key := reminders.revision(row).strip()) not in known:
            name, end = ("Event", "after that day") if brain.is_event(row) else ("Due", "after you resolve, move or snooze the note")
            open_issue(repo, key, reminders.message([row], False),
                       f"{name}: {brain.tasks.said(row)}\nNote: `{row['id']}`\n\nThis closes by itself {end}.")
            new += 1
    return True, new


def weekly_review():
    today = date.fromisoformat(brain.today())
    count, due, text = reminders.review(store.load(), today)
    if not text:
        return False, 0
    key = jobs.key("weekly", jobs.now())
    repo, known = issues()
    if key not in known:
        # No project names: GitHub mails this text.
        open_issue(repo, key, text, "Open the dashboard and look at **This week** and **Needs a look**.")
    return True, count + len(due)


def count():
    maintenance.daily()
    return True, sum(maintenance.summary()["waiting"].values())


def checked(login):
    if not re.fullmatch(r"[\w-]{1,50}", login, re.ASCII):
        raise ValueError("The GitHub login of the user is missing or not usable. Sign in as a person and run: actions.py on")
    return login


def import_phone():
    """Save the notes that the user and the owner sent from a phone. Return only how many, and whether the import stopped early."""
    # Such a repository cannot take them. An error would make every hourly run fail, and GitHub mails each failure.
    if store.load().format == 1:
        return "needs the current storage format", False
    found = phone.import_notes(me=checked(os.environ.get("BRAIN_LOGIN", "")))
    return (f"{len(found['saved'])} saved, {len(found['refused'])} refused, {len(found['unfinished'])} unfinished, "
            f"{found['left_alone']} left alone" + (f". {found['stopped']}" if found.get("waits") else ", stopped early" * bool(found["stopped"])),
            # Waiting for the next hour of GitHub is no failed run.
            bool(found["stopped"]) and not found.get("waits"))


def close_resolved():
    """Close the issues of notes that are resolved, moved, snoozed or gone, and of earlier weeks."""
    _, known = issues()
    still = [(key, issue) for key, same in known.items() for issue in same if issue["state"] == "OPEN"]
    if not still:
        return
    on, snapshot = brain.today(), store.load()
    wanted = {reminders.revision(r).strip() for r in (brain.tasks.upcoming(r, on) for r in brain.unarchived(snapshot, brain.live(snapshot)))
              if r.get("due") and r.get("task") != "done" and brain.is_current(r, on)
              and not (brain.is_event(r) and brain.tasks.late(r, on))}
    wanted.add(jobs.key("weekly", jobs.now()))
    for key, issue in still:
        if key not in wanted:
            # Without its mark, so that a note that comes back is announced again. What the user closed keeps the mark.
            store.graphql(CLOSE, input=dict(id=issue["id"], state="CLOSED", body=MARKED.sub("", issue["body"]).rstrip()))


def run():
    """Run each job that is due. An error is shown by its kind only, because its message could quote a note."""
    jobs.RUNNER, failed = "actions", False
    steps = dict(reminders=remind, weekly=weekly_review, maintain=count)
    # The import is first, so that a note with a due date is announced in the same run.
    for name in ("phone", *steps, "close"):
        try:
            if name == "phone":
                with limits.background():
                    said, failed = import_phone()
                print(f"phone: {said}")
            elif name == "close":
                with limits.background():
                    store.repository_info(store.repository())
                    close_resolved()
            else:
                print(f"{name}: {jobs.attempt(name, steps[name])}")
        except limits.Deferred as error:
            # Not a failed run: the next hour goes on.
            print(f"{name}: {error}")
        except Exception as error:
            print(f"{name}: failed ({type(error).__name__}). Check that the repository is private, and the permissions in {PATH}")
            failed = True
    return int(failed)


def pinned():
    """Return the newest commit of the program on its main branch, which has this file."""
    try:
        commit = store.api(f"repos/{SOURCE}/commits/main")["sha"]
        store.api(f"repos/{SOURCE}/contents/src/actions.py?ref={commit}")
    except store.Offline:
        raise
    except RuntimeError:
        raise RuntimeError(f"The program for the workflow could not be found in {SOURCE}. Nothing was changed.") from None
    if not re.fullmatch("[0-9a-f]{40}", commit):
        raise ValueError("GitHub sent no usable commit. Nothing was changed.")
    return commit


def start_branch(state):
    """Make a branch that holds only the list of jobs, so it shares no note and no history with the notes."""
    repo = f"repos/{store.repository()}/git"
    tree = store.api(f"{repo}/trees", dict(tree=[dict(path=jobs.FILE, mode="100644", type="blob", content=store.dump(state))]))
    commit = store.api(f"{repo}/commits", dict(message="Start the list of jobs", tree=tree["sha"], parents=[]))
    store.api(f"{repo}/refs", dict(ref=f"refs/heads/{jobs.BRANCH}", sha=commit["sha"]))


def branch(issues=False):
    """Return the ID of the branch with the list of jobs, also when the list is damaged, or None. issues: they have to be on."""
    owner, name = store.repository().split("/")
    repo = store.graphql(jobs.SHARED, owner=owner, name=name)["repository"]
    if issues and not repo.get("hasIssuesEnabled", True):
        raise ValueError("Issues are turned off in your notes repository. Turn them on in its settings first.")
    return (repo.get("ref") or {}).get("id")


def turn_on():
    snapshot, zone = store.load(), jobs.zone_name()
    if "/" not in zone and zone != "UTC":
        raise ValueError("This computer does not tell the name of its time zone. Set it, for example TZ=Europe/Berlin, and run this again.")
    login, old = checked(store.graphql("query{viewer{login}}")["viewer"]["login"]), branch(issues=True)
    text = WORKFLOW % dict(branch=jobs.BRANCH, source=SOURCE, commit=pinned(), zone=zone, login=login)
    print(f"This file will be written to {PATH} in {snapshot.repo}:\n\n{text}")
    print("It may write to this repository and its issues, and to nothing else. GitHub mails the text of an issue to you.")
    due = len(reminders.due_notes()) + bool(reminders.review(snapshot, date.fromisoformat(brain.today()))[2])
    print(f"The first run opens up to {due} issue{'s' * (due != 1)}, for the notes that are due and the weekly review.")
    try:
        answer = input("Type yes to write it: ")
    except EOFError:
        answer = ""
    if answer.strip().lower() != "yes":
        print("Nothing was changed.")
        return 1
    # What ran today on this computer does not run again there.
    state = dict(zone=zone, jobs={job: dict(jobs.read()["jobs"][job], lease=None) for job in jobs.SHARE}, maintenance=maintenance.read())
    if old:
        try:
            found = jobs.shared()
            jobs.put(found, dict(found, zone=zone))
        except ValueError:
            store.graphql(UNREF, input=dict(refId=old))
            old = None
    if not old:
        start_branch(state)
    try:
        store.commit(snapshot, {PATH: text}, "Turn on second brain jobs")
    except store.Conflict:
        raise RuntimeError("The repository changed meanwhile. Run this again.") from None
    except (store.Unconfirmed, store.Offline):
        raise
    except RuntimeError:
        if not old:
            store.graphql(UNREF, input=dict(refId=branch()))
        raise RuntimeError(SCOPE) from None
    print("On. The first run starts within about an hour. Turn it off with: actions.py off")
    return 0


def turn_off():
    # Not store.load(), which refuses a repository that became public. store.commit() would then save an empty local copy.
    repo = store.repository()
    owner, name = repo.split("/")
    found = (store.graphql(store.STATE, owner=owner, name=name)["repository"] or {}).get("defaultBranchRef")
    if not found:
        raise ValueError(f"{repo} is empty or cannot be read, so there is nothing to turn off.")
    head = found["target"]["oid"]
    if PATH in store.tree_files(store.Snapshot(repo, found["name"], head, 2, {}, {})):
        store.profiles.announce()
        try:
            store.graphql(store.COMMIT, input=dict(
                branch=dict(repositoryNameWithOwner=repo, branchName=found["name"]), message=dict(headline="Turn off second brain jobs"),
                expectedHeadOid=head, fileChanges=dict(additions=[], deletions=[dict(path=PATH)])))
        except (store.Conflict, store.Unconfirmed):
            raise RuntimeError("The repository changed meanwhile, or GitHub did not answer. Run this again.") from None
        except store.Offline:
            raise
        except RuntimeError:
            raise RuntimeError(SCOPE) from None
    if old := branch():
        store.graphql(UNREF, input=dict(refId=old))
    print("Off. Jobs run only on this computer again. Issues that are open stay open.")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="actions.py", description=__doc__, allow_abbrev=False)
    parser.add_argument("command", choices=["on", "off", "run"])
    command = parser.parse_args(argv).command
    if command == "run":
        # Other parts name a broken file there, and with it a note. An error that ends the program is still shown.
        with contextlib.redirect_stderr(io.StringIO()) as said:
            failed = run()
        if damaged := len({line for line in said.getvalue().splitlines() if line.startswith(store.SKIPPED)}):
            print(f"{damaged} damaged note file{'s' * (damaged != 1)} left out. Any command of cli.py on your computer that reads notes names them.")
        return failed
    try:
        return turn_on() if command == "on" else turn_off()
    except (ValueError, RuntimeError, OSError) as error:
        print(f"error: {reminders.problem(error)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
