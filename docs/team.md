# A team profile

A team is a [profile](cli.md#profiles-for-several-accounts) whose private GitHub repository other GitHub accounts can use. GitHub decides who may read, write and administer. This program has no server, no accounts of its own and no list of members: it shows what GitHub holds and asks GitHub to change it.

Your personal repository, the one that is used without a profile, is never part of a team. Before each change the program asks GitHub for the ID of that repository, which stays the same after a rename or a transfer, and refuses when it is the same one or when GitHub does not show it. The same goes for the repository of each profile that is not marked as a team.

## Start

Make a private repository for the team on GitHub, with a README. Then each person does this on their own computer, with their own account:

```sh
.venv/bin/python src/cli.py profile_add team corp/team-notes work-account --team
.venv/bin/python src/cli.py team
```

- `--team` marks the profile. Nothing else does, and without the mark nobody can be added, changed or removed. To mark a profile from before, run its `profile_add` again with the same values and `--team`.
- Notes go to the team only from a program that runs with `BRAIN_PROFILE=team`. Without it they go to your personal repository, as before.

`team` shows for each profile the members with their role, the open invitations, and the role of your account. GitHub shows members only to an account that can write, and invitations only to an admin. The list says so when your account may not see them.

## Add, change and remove people

Only an admin of the repository can do this, in a terminal. Each command shows first what would happen and asks. Afterwards it reads from GitHub what holds now.

```sh
BRAIN_PROFILE=team .venv/bin/python src/cli.py team add USER --role write
BRAIN_PROFILE=team .venv/bin/python src/cli.py team role USER read
BRAIN_PROFILE=team .venv/bin/python src/cli.py team remove USER --tasks-to OTHER
```

| Role | What it can do |
| --- | --- |
| `read` | Read every note with its whole history, and keep a copy |
| `write` | Also change and delete every note, those of others too |
| `admin` | Also decide who has access, and delete the repository |

- `read` and `admin` need a repository that belongs to an organization. In a repository of a personal account GitHub knows only the owner and people who can write, so the command refuses the other roles.
- Access begins when the person accepts the invitation of GitHub. `team remove USER` also takes an open invitation back.
- The owner and the last admin can be neither removed nor lowered, and nobody changes their own account here.
- In an organization, access can also come from a team or a rule of the organization. The command then says that the person still has access. Only the organization can change that.
- A public repository is refused.

## Before somebody leaves

The preview of `team remove` shows, from the repository of this team only:

- Open tasks whose `owed-by` name is this GitHub account. `--tasks-to OTHER` gives them to another member who can write. Other people who owe the same task stay, and the preview shows the tags before and after. So use account names with `owed_by` in a team: a first name is not found.
- Notes that wait for approval and that a commit of this account changed. They stay and wait.
- [Large changes](cli.md#review-large-changes-as-pull-requests) of this account that are open as pull requests. They stay open.

What is not recorded: notes have no owner, so there is none to hand over.

The tasks go over first, then the person is removed. If it stops in between, run the same command again. It looks at what is done already and does only the rest.

## After somebody left

- This program asks GitHub before every read. When GitHub refuses the repository of a team profile, no list, search, count, history, recall or export shows its notes, also not from the copy on that computer. Other profiles go on.
- When GitHub only cannot be reached for a while, the message says so, and the next read goes on.
- What the person copied before stays with them: the local copy, exports, screenshots, clones. No program can take that back. Change secrets that they knew.
- Their notes and the Git history stay in the repository, with their name on the commits.

## What GitHub cannot do

There is no right to change only your own notes. Who can write can change and delete every note, also with Git and without this program. This program does not pretend otherwise. The history of a note and the commits show who changed what, and `undo` brings an earlier text back. To keep a person from changing notes, give the role `read`.

There is no pause for a member either. Lower the role to `read`, or remove the person and invite them again later.
