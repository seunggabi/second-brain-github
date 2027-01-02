# Command line

Run every memory tool from a shell, save all notes to one file and load them into another repository.

Get the code and its packages, then name your data repository and account. Replace `YOUR_LOGIN`.

```sh
git clone https://github.com/seunggabi/second-brain-github.git
cd second-brain-github
uv sync --locked --no-dev
export BRAIN_REPO="YOUR_LOGIN/second-brain-data"
export BRAIN_GH_USER="YOUR_LOGIN"
```

Run the two `export` lines again in each new shell. **Without `BRAIN_GH_USER`, the active GitHub CLI account is used**, which may be your employer's. The data repository must exist and be private. [Setup](../README.md#install) can create it.

Run the commands below in the `second-brain-github` folder.

```sh
.venv/bin/python src/cli.py --help
.venv/bin/python src/cli.py remember --help
```

**After [setup](../README.md#install) you need no copy.** The program is in `~/.second-brain-github/versions/VERSION`, without a `src` folder. Run this in place of `.venv/bin/python src/cli.py`, and the same for the other files, such as `reminders.py`. Messages of the program shorten it to `cli.py`.

```sh
~/.second-brain-github/versions/VERSION/.venv/bin/python ~/.second-brain-github/versions/VERSION/cli.py --help
```

## Use a tool

Each MCP tool is a command with the same name and the same parameter names. Required parameters go in order. Optional ones start with `--`.

```sh
.venv/bin/python src/cli.py list_recent --n 5
.venv/bin/python src/cli.py recall "holiday plans" --project home
.venv/bin/python src/cli.py link SOURCE_ID TARGET_ID --type follows
.venv/bin/python src/cli.py update ID --tags travel --tags family
```

Repeat a list option for each value. Use `--tags ""` to remove all tags.

Pass `-` to read a value from standard input. This keeps the note out of your shell history and also works for text that starts with a dash.

```sh
.venv/bin/python src/cli.py remember - --project home < note.txt
```

The first `recall` waits for the search model to download after it prints keyword results. Press Ctrl+C to skip the download.

## Shell completion

Completion needs a short name for the command. Put this in your `~/.zshrc` or `~/.bashrc`, with the path of your copy:

```sh
brain() { ~/second-brain-github/.venv/bin/python ~/second-brain-github/src/cli.py "$@"; }
source ~/.brain-completion
```

```sh
.venv/bin/python src/cli.py completions zsh > ~/.brain-completion
```

- The shells are `bash`, `zsh`, `fish` and `powershell`. For another name than `brain`, add `--name`.
- In Fish, save the script as `~/.config/fish/completions/brain.fish`. In PowerShell, add it to `$PROFILE`.
- Pressing Tab runs only the saved script. It starts no program, reads no notes and uses no network. After an update, save it again.

`help_json` prints every command and its arguments for other programs. Its `version` changes only when a field is removed or changes its meaning.

## List every note

`list_recent` stops at 100 notes. `list_page` goes through all of them, newest first.

```sh
.venv/bin/python src/cli.py list_page --limit 50 --json
.venv/bin/python src/cli.py list_page --limit 50 --cursor NEXT_CURSOR --json
```

The result has `results` and `next_cursor`. Pass `next_cursor` to `--cursor` with the same filters (`--project`, `--tag`, `--in_trash`) until it is `null`. Notes added, edited or deleted between pages do not make other notes repeat or disappear. Notes with a newer date than the last note shown are not included.

## Rename or merge a project

A project often has the name of its folder. After you rename the folder, move the old notes to the new name:

```sh
.venv/bin/python src/cli.py move_project "old name" "new name"
.venv/bin/python src/cli.py move_project "old name" "new name" --apply
```

The first command only reports the number of notes, whether the new name is already in use, and up to five titles that both projects have. If the new name is in use, the two projects are merged and equal notes are all kept.

- Notes in the trash move too. IDs, times, links, status and history stay.
- Standing instructions, project capsules and digests follow the new name.
- Instructions of `default` reach every project. When an AI client moves a project there, its standing instructions are off until they are resumed, which an AI client can do too. When you move it, they stay on. A trigger that is too common for `default` stops the move for both.
- Up to 500 notes are written in one commit. Larger projects, and notes of more than about 950 KB together, need more commits. If one fails, run the command again to finish.

Check these yourself:

- **This command has no single undo.** A rename or merge that you make in the dashboard [has one](#large-changes-in-the-dashboard). `undo` takes back one note at a time, and a standing instruction then has to be resumed. After a rename you can move the project back. After a merge, moving back also takes the notes that the other project already had.
- **A merge can hide the target.** If `hooks.json` excludes another name of the old project, that name goes along, and the notes that the target had are left out too. The report and the result say so under `exclusion_spreads`, also when a folder in the file cannot be read and nobody can tell.
- After a merge, a project can have more than 10 standing instructions, or two notes for one capsule slot. The extra instructions and that slot are then left out.
- A note in another project can be tagged `capsule:project:old name`. It is not changed. The report counts such notes as `capsule_notes_in_other_projects`.
- **Notes that the session hooks leave out stay out.** If `~/.second-brain-github/hooks.json` excludes the old project and does not list the new name, the report says so under `exclusion` and names the entry to add. `--apply` is refused until you add it, and also while that file cannot be read. The new name must be an entry of its own, because the path of a folder does not cover another folder with the same name. A name that cannot be an entry, such as `a/b`, needs the path of its folder, and the report says that other folders are not covered. The old project counts as excluded by its name, by the path of its folder, or through `projects`. An excluded folder such as `~/work` also covers the projects directly inside it, and repositories at any depth. Hidden folders, links, deeper folders that are no repository, repositories inside a repository, folders further down that cannot be read or not in time and what is beyond 20,000 folders are not searched: the report then says so under `exclusion_limit`, and you have to check that yourself. If a folder that this file names cannot be read, or not in time, the move is refused until this program may read it, or until `projects` names a folder of the old project that it can read.
- **Every computer has its own `hooks.json`.** The command checks only the one it runs on. Add the new name on your other computers **before** you move the notes.
- An Obsidian note keeps the ID it got under the old name. If you import the vault again under the new name, a file that changed since comes in as a new note.
- `refused` gives any other reason why `--apply` would be refused, such as a name over 200 characters or one that looks like a secret. If a note has a capsule tag with the project name, the new name can hold up to 112 characters.
- `damaged_files_not_moved` counts note files that cannot be read. They can belong to any project, and they are not changed.
- `hooks.json` itself is never changed. Update its `projects` if it gives a folder the old name.

Composed and decomposed spellings of one name, as macOS gives them for Korean or accented folders, are the same project without a move.

## Describe, share and archive projects

```sh
.venv/bin/python src/cli.py set_project home --description "Our flat" --aliases flat --aliases house --apply
.venv/bin/python src/cli.py bulk_edit --ids ID1 --add_projects home --apply
.venv/bin/python src/cli.py set_project home --archived --apply
```

Without `--apply` each command only shows what it would change.

- `set_project` keeps the description in one note of the project, tagged `project-profile`. The ID of that note is the ID of the project: `move_project` does not change it, and `list_projects` shows it.
- **Aliases and the ID work wherever you read**: in the project filter of searches, lists, capsules and digests. Saving, `move_project` and the session hooks always take the name as it is written. If `remember` begins a project whose name is an alias of another one, it says so under `new_project`. Only an exclusion in `hooks.json` also counts for the project that has that name as an alias. A project of that name comes before an alias, and capitals in an alias do not matter.
- The dashboard shows the descriptions, aliases and archived projects under **Projects**. Make and change them there under **Settings**, here or through your AI client. The dashboard shows the same preview before it renames, merges or archives a project.
- `--aliases` replaces the whole list. `--aliases ""` removes all.
- After `move_project`, the old name stays as an alias of a project that was set up. After a merge, the old ID also leads to the merged project.
- `--add_projects` shows a note in further projects, which must exist. The note keeps its own project, which decides about duplicates, digests, standing instructions and link suggestions. `--remove_projects` ends it, and `undo_bulk` takes either back.
- The session hooks leave out a note if any of its projects is excluded in `hooks.json`.
- **Settings** also shows the summary of a project: its capsule notes and its newest digest. **List the first lines as a digest** saves the first lines of your own notes of the last 30 days as a proposal. It is a list and no written summary, and it stays out of recall until you confirm it. **Move all notes to the trash** asks first, says how many, and has an Undo. After a reload, **Restore N moved together** in the trash does the same. The note with the description stays, and so do standing instructions, because no undo switches one on again, and notes of other projects that were added to this one.
- **Preview the delete**, also under **Settings**, removes a project and keeps its notes.
  - They move to the project you pick, or to `default`. Notes in the trash and notes held for review move too, and stay there or held.
  - The description goes to the trash, and the aliases go with it. Settings that name the project are listed and stay as they are.
  - Links between notes stay. A link to the description leads nowhere until the description is back.
  - A digest that was outdated before stays outdated, also when its source comes into the same project. A merge follows the same rule.
  - A note that is saved into the project while the delete runs moves too. When another computer moves notes away meanwhile, the page says where they went. A later save with the old name or an old alias makes a new project.
  - It is refused when notes would show where they did not show before: when the session hooks on this computer leave the project out but not the other one, or when it is archived and the other one is not. A project with standing instructions in use cannot go to `default`. The preview lists the notes that stop it.
  - **Undo** takes everything back, also standing instructions and digests, and it [stays possible later](#large-changes-in-the-dashboard). If a delete stops on the way, delete the project again to go on.
  - Only `hooks.json` of this computer is checked. Change it on your other computers first.
- An archived project keeps its notes, links and history. Searches, `brief` and reminders include it only if you name it. `--no-archived` opens it again. While a rename of it is half done, the notes left under the old name count as archived too. Run the same rename again to finish it. If the project was renamed once more meanwhile, rename the old name to the latest one: other targets are refused, and the message names it. When all note files left under the old name of an interrupted rename cannot be read and are repaired later, those notes show as not archived. Edits of the description in the middle of a rename push its start out of the versions that the note keeps (10 to 50). After that many, the notes left behind show until the rename is finished. After that the old name is free: a note that you save or import under it, with any date, is in a project of its own. A backup from the middle of a rename brings this state along. So can a program of an older version that finishes the rename and then saves a note under the old name. To see its notes, finish the rename, or open the old name with `set_project NAME --no-archived --apply`.

All of this is stored as tags, so older versions keep it, but they show it as ordinary tags and still search archived projects. An edit that replaces all tags of a note also removes these.


### Large changes in the dashboard

**Overview** lists under **Large changes made here** each import of a backup and each project that you renamed, merged or deleted in the dashboard. **Preview undo** shows what goes back and what stays, with the reason. It also works after you reload the page or restart the dashboard.

- Each undo takes back only its own change. Another import of the same file, and a later rename or merge, stay. When a later change moved the same notes on, undo that one first. After a move to another project and back, only the last move can be undone: for the first one the notes have moved again.
- A note that somebody moved to another project since then stays where it is, and an imported note that changed since then stays too. After a rename, merge or delete, a note goes back with the edits that were made in it since then.
- When the project comes back out of one that the session hooks leave out, the undo is refused until `hooks.json` leaves out the old name too. This does not apply if the notes were open to the hooks before the change.
- A project that was archived is archived again. If its description cannot come back, the undo is refused, because its notes would then show in every search. When notes leave an archived project, the preview and the answer say so. This also counts for an undo that stops halfway.
- An undo can be taken back too, from its own entry in the list.
- As in the rest of the overview, a project that the session hooks leave out is not named, and an archived one only when you choose it.
- An instruction that comes back to `default` is off when it changed since then, or when its trigger is in nearly every question, because in `default` it would reach every project. The preview says how many are off then. The other notes come back as they were.
- When a change stopped while GitHub could not be reached, notes in the trash go back only if a living note of the same commit shows that it arrived. The others stay, and the preview and the answer name them.
- Which notes one change moved is in the folder `undo` beside the local copy of the notes, for this computer, account and repository only: the times, the project names, IDs and revisions, and the tags that a move changed on notes in the trash and on notes that were only added to the project. It holds no text of a note, and what goes back is read from the history of each note. The last 20 changes stay, for up to 30 days. When the folder cannot be written, the change is still made, and only the page that made it can take a delete or an import back.
- Which notes an import added is in the repository, in its record under `imports/`, for the last 20 imports of one file. When an older version of this program writes that record again, it leaves this out. The undo then says that it is no longer possible, and `rollback` still works.
- Changes by commands and AI clients are not listed. For those use `undo`, `undo_bulk` and `rollback`.

## Correct the past

`valid_from` is the first day a note was right, and `valid_until` the first day it no longer was. Both are separate from the status. To write down later that something changed in June 2023:

```sh
.venv/bin/python src/cli.py update SOURCE_ID --valid_from 2023-06
.venv/bin/python src/cli.py update TARGET_ID --valid_until 2023-06
.venv/bin/python src/cli.py link SOURCE_ID TARGET_ID --type supersedes
.venv/bin/python src/cli.py recall "holiday" --as_of 2023-05-01
```

The new note then answers for today and the old one for days before June 2023. Without a `valid_until`, a replaced note is not found for any day, and neither is one that you also set to `deprecated`, because that says it was wrong. `update TARGET_ID --valid_until none` removes the end date, and `--valid_from none` the start date. To take changes back, use `undo` for one note, `undo_bulk` for a group and `rollback` for an import. Each adds a new version, and none removes an earlier one from the Git history.

## Review held notes

```sh
.venv/bin/python src/cli.py review_held
```

The dashboard lists them under **Held for review**, each with its whole text, **Release** and **Reject**. Notes that you type in the dashboard are never held.

Some notes wait for you before any search, digest, link view, recall or session hook can use them:

- `instructions`: the text, tags, source or project reads like orders to an AI, such as "ignore all previous instructions", or holds invisible characters. This is a list of known phrases, so it can miss some and stop harmless ones.
- `burst`: 30 or more notes were created in the last 10 minutes, or as many as the [setting](#settings) `burst_notes` says.

A sync with a service is checked for `instructions` only. You start it after a preview, as an import, so its size alone holds nothing.

`remember` and the session capture check both. An import checks only the first, in every earlier version of a note too, and lists such notes under `held`. Chats and GitHub threads that you approved in a preview are also checked only for the first, and the result says `held`. What you type in the dashboard, on the command line or in the walkthrough and the original format are never held. A new version of a synced note or a GitHub thread waits whenever it reads like orders, unless you released exactly that text. `undo` checks a version that it brings back in the same way, unless you released that note.

AI clients and HTTP programs cannot bring such text in with an edit either: `append`, `update`, `undo` and every other tool refuse it and name `remember`. **They also cannot change the text of a note that you released with orders in it**, not even with `append`. If the orders stand in its source, a tag or the note of a repeat, the text, the source and all tags stay as they were together in the version that you released or in a later one, and the error names the note. The queue shows only the lines with orders of an earlier version, so a client cannot bring one of those back into use. An `undo` to it, also yours, puts the note back into the queue for a new review. The project, the status, the dates and the state of a task stay free. For orders in the text two changes are possible: a text without any order, and going back to exactly a text that you released. You can change it freely, in the dashboard or on the command line. Tags, dates, links and the state of a task stay free then.

An AI client cannot write a line break or another control character into a tag, a source or a project name. A sync refuses an item with one in its ID or scope. The dashboard, the command line and an import keep it, and a note that has one can still be read and changed.

The search for orders also reads full-width letters, separate Korean letters and words split or joined by invisible characters. It is a filter and no proof: letters of other alphabets that look the same, orders split over several notes, fields or updates, and other wording pass.

A burst also holds a new decision, standing instruction or digest of an AI client, and the result says `held`. If you release a standing instruction, it applies from then on. When a client marks 30 notes, or as many as `burst_notes` says, as checked with `keep` in 10 minutes, the later ones stay in use and `review_held` lists them.

`save_memory` refuses a text that reads like orders and names `remember`. A burst does not stop it: those notes stay in use, and `review_held` lists them as `saved in a burst, in use`, also after an export and import.

The queue shows what stopped each note: the line, its field, such as a tag or the source, and the version if only an earlier one has it. The tags of the queue, `held:...`, `held-from:...` and `review:burst`, and the sources `chat:`, `github-thread:`, `obsidian/`, `notion/`, `sync:`, `digest:` and those of captured sessions, such as `claude-session:`, cannot be set by a caller. AI clients also cannot add or remove tags that have their own tool, such as `decision`, `auto-capture`, `project-alias:...` or `in-project:...`. They may send back those a note already has.

Only you can release or reject a note, in the dashboard or with `cli.py settle_held release ID:REVISION` and `cli.py settle_held reject ID:REVISION`. AI clients have no tool for it. `settle_held` takes one or more notes in one commit. The history of each note records it, and `undo` puts the note back into the queue. Until then a held note cannot be edited. Only `remember` with the same text adds its new tags, date or task to it. If one of the two texts is by someone else, nothing is added and the answer names the fields under `not_saved`. Older versions see a draft, which they leave out of recall. Their lists and word search still show it.

## Review large changes as pull requests

```sh
.venv/bin/python src/cli.py proposals on
.venv/bin/python src/cli.py proposals
.venv/bin/python src/cli.py proposals off
```

This is off until you turn it on, here or in the dashboard under **Settings**. Each profile has its own switch, and AI clients have no tool for it.

While it is on, a large change by an AI client is not saved. It becomes one pull request in your private data repository, and the client gets its link to show you:

- every change of more than one note at once, such as a bulk edit, a renamed tag, or an `undo` that also changes a linked note
- a merge of two notes, which is a `supersedes` link. The older note stays in use until you merge the pull request
- project moves and digests, whatever their size

Saves and edits of one note stay immediate, and so does everything that you do in the dashboard or on the command line. Many single deletes in a row are not collected into a proposal. `undo` brings each note back.

The pull request names the client, the reason it gave and the number of notes, and shows each note before and after. Long texts are cut, and up to 50 notes are shown. The client chooses its own name, so the name is no proof. Text by other people is marked. A change with a likely secret is refused before anything is sent.

**Merge** the pull request on GitHub to apply the change, or **close** it to discard it. Until you merge it, no search, digest, prompt, hook or local copy holds it. On the command line:

| Command | What it does |
| --- | --- |
| `proposals merge 12 --commit SHA` | Applies proposal 12 |
| `proposals close 12` | Discards it and deletes its branch |
| `proposals pick 12 --ids ID` | Shows chosen notes of it. With `--apply --commit SHA` it saves them, and the pull request stays open for the rest |
| `proposals again 12 --commit SHA` | Makes a new proposal from the notes as they are now, and closes proposal 12 |

- If you edit a note after the proposal, GitHub reports a conflict and your edit stays. The list and the dashboard say so and offer `again`. It puts the proposed change on your newer version. A note whose same field changed, or that is in the trash, is left out and listed under `left_out`.
- A proposal that changes notes of another open one names it. After you merge one of the two, the other can have a conflict.
- The next list, also the one in the dashboard, deletes the branch of a proposal that you merged on GitHub. A branch that got more commits after the merge stays.
- What you accept is what you saw. `merge`, `again` and `pick --apply` need `--commit` with the commit that you looked at, and stop when the proposal is at another one. The list and the preview of `pick` show the whole command with it, ready to copy. **Make it again** in the dashboard sends the commit that the page shows.
- When somebody adds commits to the branch of a proposal, replaces them with a force push or points the pull request at another branch, the list and the dashboard say that it changed, and `merge`, `pick` and `again` stop with a link to what it holds now. Merge it on GitHub if it is right, or close it and ask for the change again.
- **Update branch** on GitHub adds a commit too. After it these commands refuse the proposal, so merge it on GitHub, or close it and ask your AI client to make the change again.
- `merge`, `pick` and `again` take only new and changed notes. They refuse a proposal whose commit also deletes a file, changes another file, or is a merge commit, one that says you approved a standing instruction when you did not, and one that changes the earlier versions of a note, its revision or its times in a way that the program never does, or records another action than the one that it shows. A move to the trash that is dated more than a day before the pull request is refused, so that no branch can skip the wait before a note is deleted for good. `again` refuses it too: close it and ask your AI client to make the change again. A move whose date is right and that only waited long gets a new date from `again`. `merge` also refuses text that reads like orders to an AI. It names the `pick` command, which saves such notes and lets them wait for you.
- The merge button on GitHub does not stop. `merge` says afterwards that a changed proposal was merged. It also says when a proposal was merged into another branch, so that your notes did not change. The exit code is 1 then.
- When somebody replaces the commit while a proposal is being opened, its pull request is closed again and your AI client is told so. When GitHub does not say which commit the pull request holds, your AI client gives you a command that merges only the commit that it sent.
- `merge`, `pick` and `again` refuse a proposal whose branch was changed so that its history names you, or holds a secret or orders to an AI. The merge button on GitHub does not check this. `pick` shows who asked for each change and why.
- If a note with the same text was saved after the proposal, `proposals merge` refuses and names both. `again` makes the proposal without that note. The merge button on GitHub cannot check this, because GitHub compares files only, so a merge there can leave two equal notes. An import can too. The next list names them under `same_text`, also in the dashboard. Keep one of each pair. Equal notes that a project move brought together are not named.
- The list reads only the pull requests, not their files. So it shows a proposal as ready also when `merge` will refuse it for what its commit holds. To know that, every list would take more requests for each proposal.
- Some of what the branch says about a change cannot be checked. A tag change can be recorded as `bulk` or `update`, a status that came with a link as `superseded` or `restored`, and the client as MCP or HTTP API. No text differs, but a grouped undo may then miss that change. The time of a change can be set back too. **Changed by AI tools** goes by that time, so it then leaves out a change set back more than 30 days.
- When only the reason or the client name of a change is replaced on the branch while the proposal is being opened, `merge` does not say so. Read them with `pick`.
- When a commit was replaced while a proposal opened, and GitHub then refuses both to close the pull request and to delete its branch, it stays in the list as ready. Your AI client is told not to merge it. Close it on GitHub.
- A move to the trash counts from when it was proposed, not from the merge. When a proposal waited longer than the retention period of this computer, `merge` and `pick` refuse it, and `again` starts the wait anew. The merge button on GitHub, and a retention period on another computer, check nothing of this.
- Notes that are saved to a project after a move was proposed keep the old project name. Move again to take them along.
- The text of notes that are held, in the trash or in a project that `hooks.json` excludes is not shown in the pull request. Such notes can be in a project move.
- Up to 500 notes, or about 950 KB, fit in one proposal. The original format cannot be reviewed like this, so convert it first.
- GitHub needs write access. A fine-grained token needs **Contents** and **Pull requests** set to *Read and write*.
- A closed pull request and its commits can stay visible in your private repository on GitHub.

## Change several notes

```sh
.venv/bin/python src/cli.py bulk_edit --ids ID1 --ids ID2 --add_tags new --remove_tags old --project home
.venv/bin/python src/cli.py bulk_edit --ids ID1 --ids ID2 --add_tags new --remove_tags old --project home --apply
.venv/bin/python src/cli.py undo_bulk GROUP --apply
```

Without `--apply` you see each note with its added and removed tags and its new project. With it, all notes change in one commit, or none if one of them cannot.

- The result has a `group`. `undo_bulk` brings back the tags and projects of that group. A note that changed again since then is left alone and listed under `kept`.
- `conflicts` lists notes whose text is already in the new project. Leave them out.
- Tags with a special meaning, such as `standing`, `decision` or `capsule:...`, cannot be changed here.
- `cannot_move` lists standing instructions in use and digests, because their move could not be undone. Their tags can change. To rename a whole project, use `move_project`.
- `cannot_change` lists up to 50 notes that `refused` is about, such as a released note with orders in a tag when an AI client asks. Leave them out.
- `capsule_tag_stays` lists moved notes whose `capsule:project:...` tag still names the old project. Change that tag with `update` if the note should follow.
- A digest whose source note moves is out of recall until the note is back. `digests_hidden` counts those that this change hides.
- Up to 500 notes, or about 950 KB, fit in one change. The original format has no history, so convert it first.
- Notes in the trash and notes of projects that `~/.second-brain-github/hooks.json` excludes count as not found.

## Take back a group of changes

```sh
.venv/bin/python src/cli.py bulk_edit --ids ID1 --ids ID2 --add_tags later --apply
.venv/bin/python src/cli.py undo --group GROUP
.venv/bin/python src/cli.py undo --group GROUP --apply
```

`undo` with a note ID takes back one change. With `--group` it takes back several in one commit, and only shows them without `--apply`. AI clients have the same with the `undo` tool.

- `GROUP` is the `group` that `bulk_edit`, `rename_tag`, `undo_bulk` or an earlier group undo returned. `--group latest` means everything that AI clients on this computer changed without a pause of 30 minutes, also new notes, which go to the trash.
- Each note returns to exactly how it was before the group, not only its tags and project as with `undo_bulk`. An approval of a standing instruction does not come back.
- A note that changed again since then, or that you moved to the trash, stays as it is. `kept` names it and says why. If no note can go back, the command fails and says so.
- An earlier text that looks like a secret or like orders to an AI does not come back either.
- An AI client can take back only what AI clients changed. Your own bulk changes are yours to undo, here or in the dashboard. Changes from before the history named the program are not told apart.
- `not_shown` counts notes that may not be named, such as held ones and those of projects that `hooks.json` excludes.

## Settings

```bash
.venv/bin/python src/cli.py settings
.venv/bin/python src/cli.py settings versions_kept 20
.venv/bin/python src/cli.py settings versions_kept 20 --apply
.venv/bin/python src/cli.py settings versions_kept --reset --apply
```

The first command shows every setting of this computer with its range and default. **Settings** in the dashboard has the same. AI clients cannot change them.

- A setting that can delete notes or versions, or open what is left out, only shows the change without `--apply`.
- `auto_link_confidence` lets the program [link notes without asking](digests.md) from that percentage, 60 to 100. 0 turns it off.
- `versions_kept` is how many earlier versions a note keeps, 10 to 50. A smaller number removes older versions with the next change of a note. The Git history keeps them. It belongs to this computer, so another one that writes to the same repository uses its own number.
- `search_least_meaning` (10 to 60, default 20) is how close in meaning a note without the words of the query must be, in percent. A long note needs 10 more. `search_least_letters` (20 to 100, default 34) is the part of the letters that it must share instead, which also finds other spellings. `recall` leaves out notes below both, and the other searches list them last. Higher numbers give fewer results. If `recall` then finds nothing, `settings_help` names the higher setting. A change counts from the next search and needs no `--apply`. The defaults are [measured](search.md).
- `snippet_length` (100 to 1000, default 200) is how many characters of its note a result of `recall` and **Ask** quotes at most.
- `old_note_days` (90 to 1095, default 365) is after how many days without a change a note counts as [old](digests.md#stale-notes). Notes with a `volatility` and the other reasons do not follow it.
- `decision_review_days` (1 to 365, default 30) is the first suggestion when to look at an open [decision](decisions.md) again. Each later one is half of the time before.
- `trigger_least_meaning` (30 to 100, default 40) is how close in meaning a question must be, in percent, to bring up a [standing instruction](decisions.md#standing-instructions) without one of its trigger words. Of the 53 made-up questions that the default was chosen on and that do not mean the trigger, none brings it up at 40 and 1 does at 30. Of 21 others it is 1 and 2. At 100 nearly only the words count.
- `burst_notes` (10 to 60, default 30) is how many notes within 10 minutes make the next ones of AI clients [wait for you](#review-held-notes). It cannot be turned off.
- `recall_budgets` is the most tokens that automatic recall sends to a client, such as `claude:1500`. See [token budget](hooks.md#a-token-budget-for-each-client).
- Each [profile](#profiles-for-several-accounts) has its own values for the two `search_` settings and the five after them. What you set without a profile does not count in one.
- When the file with such numbers, `choices.json` or `search.json`, cannot be read, the defaults count and the settings name the `problem`. Saving a number then needs `--apply`, because it starts a new file without the other numbers.
- The entries with `fixed` show what else decides the order of a search. They were measured together and cannot be changed.
- Change a list one entry at a time: `settings excluded --add client --apply` and `--remove client`. The preview names what goes and what is added. `--remove` of every source rule allows no source, and `--reset` allows every source again. In a profile, `--reset` of `source_rules` removes only its own rules, so those of the base profile apply again.
- `rank_by_votes` is off. When it is on, your [votes](#search-feedback) change the order of search results.
- `keep_unsent` is off. When it is on, a [new note that could not be sent](#notes-that-could-not-be-sent) is kept on this computer.
- `client_rights` is empty. With an entry, each AI client reads and changes only [what its registration allows](#rights-of-ai-clients).
- `local_copy` is on. Off deletes the [copy of your notes on this computer](#no-copy-on-the-disk) and keeps none.
- `mask_contacts` is off. When it is on, AI clients get [placeholders for contact details](#contact-details).
- `set_clear_dates` is off. When it is on and the text of a new note names one clear later day, that day becomes its due date, if the line says that there is something to do and nothing in the text speaks against it. Something to do is a day to be ready by ("by June 5", `6월 5일까지`), an order such as "call Kim on June 5" or an appointment such as "dentist June 5". No day is set when the text says that something was cancelled, moved or postponed, when its line asks, says "not", "maybe", "if" or "would", or tells what somebody else does or said, when the day is in a quote or in code, or when the text also names another later day or an unclear one such as 3/4. It goes by words, so a wrong day can still get in: look at the answer. `remember` still names such a clear day in `offered_dates`. When a day is set, `remember` answers with `date_set`, and the dashboard says so below the saved note. A time in the text is not set, and both name it: `remember` as `time_not_set`. `undo` takes back only the date. A note with a date of its own, one that waits for your review and one that others wrote get none. `save_memory` sets none, because its result cannot say so.
- What opens something also needs `--apply`: `include_others on`, `phone_import_at_start on`, and `off` for `review_large_changes`, `review_captures`, `mask_contacts` and `local_copy`. So does what loosens a limit: a higher `burst_notes` and a lower `trigger_least_meaning`.

## Rights of AI clients

```bash
.venv/bin/python src/cli.py settings client_rights --add "codex:Garden:edit" --apply
.venv/bin/python src/cli.py settings client_rights --add "codex:*:read" --apply
.venv/bin/python src/cli.py settings client_rights --add "claude:*:edit" --apply
.venv/bin/python src/cli.py settings client_rights --remove "codex:*:read" --apply
.venv/bin/python src/cli.py settings client_rights --reset --apply
```

An entry is `REGISTRATION:PROJECT:RIGHT`. The right is `deny`, `read` or `edit`, and `*` stands for every project without an entry. Without any entry nothing is limited. With the first one, **every client without an entry gets no notes**, so add one for each client that you use.

A client is known by its registration, never by the name that it gives itself:

- A local MCP client: add `"BRAIN_REGISTRATION": "codex"` to the `env` of `second-brain` in its MCP settings, then restart it. `setup` keeps that line. Without it the client is unknown.
- Its session hook: the name that setup gave the hook, such as `claude`, `codex` or `cursor`. Use the same name for both.
- The [local HTTP server](http.md): `http`, or the `BRAIN_REGISTRATION` that it was started with.
- A program on [another computer](remote.md): `remote-` and the ID that `remote sessions` shows. A program that asks for more rights there gets a new session, and that one needs its own entry.

How it works:

- A note of a closed project does not exist for the client: not by its ID, in a search, as a link, in a count or as a source of a digest. Text that a note had while it was in a closed project is not in its history either.
- A note in several projects follows the strictest of their rights. A project that was renamed or merged follows the rules for its other names too.
- A change to several notes is refused as a whole when one of them may not be changed. A client with limited rights cannot rename or merge projects or change their other names, because rights follow the names.
- The setting is read for each call, so a right that you take away counts at once.
- The tool `identity` tells a client its registration and its rights. To see them yourself: `BRAIN_REGISTRATION=codex .venv/bin/python src/cli.py identity`.

What it does not protect: a client on your computer runs with your rights. If it can run commands, it can read the local copy of the notes, start this server under another registration or ask GitHub with `gh`. So this limits the tools of this program, and is no wall. The command line and the dashboard are yours and have no limit. Capturing a session saves into the project of its folder, whatever the client may do. What a client read before stays with its provider.

## No copy on the disk

```bash
.venv/bin/python src/cli.py settings local_copy off --apply
.venv/bin/python src/cli.py settings local_copy on
```

Your notes and the vectors of their text lie in the cache folder so that each start is fast. They are readable only for your account, but they are **not encrypted**. With `local_copy` off, both are deleted and no new ones are written, also not as a temporary file. Each program reads all notes from GitHub when it starts, keeps them in its own memory and computes the vectors again for a search by meaning.

- Every start takes longer and uses more of the hourly GitHub allowance. With many notes a session hook can run out of time and recall nothing.
- The stored answers of repeated requests go too. A request that is sent again with the same operation ID is then refused instead of answered.
- It counts for the repository and the [profile](#profiles-for-several-accounts) that is in use. Turn it off in each one. When the cache folder still holds a copy of another repository, or a file that could not be deleted, the command says so and ends with an error. Nothing new is written then either.
- When `local-copy.json` cannot be read, nothing is written.
- It covers the copy of the notes, the vectors, the stored answers of repeated requests and half-written files of these.
- It does not cover other files with text of notes or sessions: captured sessions that wait and what was typed in open ones (`hooks/`), [unsent notes](#notes-that-could-not-be-sent) (`outbox.json`, only with `keep_unsent`), the file that undoes an Obsidian import (`obsidian/` in the cache folder), exports and vaults that you write, and drafts in the browser. An import, a drill and the demo use a temporary folder that they delete at the end, so a killed one can leave it.
- `hooks.log`, the records to undo a project change, votes and the records of activity and recalls hold no text of a note, but they can name IDs, projects, tags and folders.
- Programs of an older version that still run write their copy again, so restart your AI clients. A deleted file can still be in a backup, a snapshot of the disk or the swap file. Full disk encryption, such as FileVault, BitLocker or LUKS, protects all of these when the computer is off.

## Contact details

```bash
.venv/bin/python src/cli.py settings mask_contacts on
.venv/bin/python src/cli.py settings mask_contacts off --apply
```

When this is on, every answer to an AI client, and the text of [automatic recall](hooks.md), holds `[masked email 1]` or `[masked phone 1]` in the place of an email address or phone number. The same contact has the same number within one answer. The preview of automatic recall under **Settings** shows the masked text. Each [profile](#profiles-for-several-accounts) has its own choice.

- The notes, their Git history, the dashboard and the command line are unchanged.
- A change by an AI client that would write a placeholder into a note is refused, so it cannot replace the real address. `append` still works, because it leaves the text alone. The same holds for a note that loses a contact to a placeholder after you turned this off.
- It knows email addresses, numbers that start with `+` or `00`, and the usual forms of Korean and other national numbers. It does not know names, postal addresses, or a number written in words or in an unusual form, and it can mask another number that looks like one of a phone. Versions, dates and IDs stay.
- A search for a real address or number still finds the note that holds it. So a client that knows one can tell that such a note exists.
- It is no wall. An AI client that can run commands on your computer runs them with your rights: it can use this command line, read the [local copy of the notes](../SECURITY.md) or ask GitHub with `gh`. What a client got before you turned this on stays with its provider.
- When `contacts.json` cannot be read, AI clients get an error and no notes.

## Is this computer up to date?

```bash
.venv/bin/python src/cli.py check_cache --device
.venv/bin/python src/cli.py check_cache --clear
```

- `--device` shows the `revision` that this computer last read, when it did (`last_read`), and how many kept notes are not sent yet (`not_sent`). Run it on each computer and compare `revision`.
- `state` is `current`, `behind` (GitHub has newer changes), `diverged` (the history on GitHub no longer holds that revision), `offline` or `unknown` (nothing was read here yet, or GitHub could not compare).
- Nothing is sent and no name of a computer is stored, so one computer cannot show the state of another. An account that lost its access gets only the error.
- `--clear` removes the local copy with the revision and the time. It works on this computer only, and the next read makes a new copy. Notes that were not sent stay.

## Evidence for a note

Mark a note after you compared it with its source:

```bash
.venv/bin/python src/cli.py evidence checked NOTE_ID --source SOURCE_ID --revision 3
.venv/bin/python src/cli.py evidence disputed NOTE_ID --source SOURCE_ID --revision 3 --on 2027-01-02
```

- The states are `checked`, `disputed` and `unverified`. The command shows both texts and asks in a terminal before it writes. No AI client can set a state.
- The source is another note of the same project. `--revision` is the one that you looked at, and `--on` is the day of the review.
- `recall`, `get` and the command line show the state in `evidence`. `recheck` names what changed since: `note`, `source` or `source_not_available`. A source in the trash, held for review or in another project is not named there.
- A change of the text, the dates or the project counts. A new link, a tag or a moved task does not.
- The mark is a tag that begins with `evidence:`. An older version shows it as a plain tag and does not ask for a new check. `undo` by you takes the mark back, and one by an AI client leaves it as it is.
- A JSON import cannot know who wrote a mark into the file. A state comes in as `unverified`, every other mark is dropped, and `evidence_not_kept` counts these notes in the preview.

### What draws on a wrong revision

An error can live on in notes that were written from it. Mark the revision that was wrong, then list what draws on it:

```bash
.venv/bin/python src/cli.py evidence wrong SOURCE_ID --revision 2
.venv/bin/python src/cli.py evidence trace SOURCE_ID
.venv/bin/python src/cli.py evidence confirm NOTE_ID --source SOURCE_ID --revision 2
.venv/bin/python src/cli.py evidence correct NOTE_ID --source SOURCE_ID --revision 2 --text "The corrected text"
.venv/bin/python src/cli.py evidence dismiss NOTE_ID --source SOURCE_ID --revision 2
```

- `trace` follows `drawn_from` links and `checked` marks over every step, and shows the `chain` of each note. It changes nothing. Notes with any other link are only listed in `related`.
- `copied: true` means that the note holds a sentence of the wrong revision word for word. `cites_revision: unknown` means that the link does not say which revision the note was written from.
- A digest or a checked note that cites another revision than the wrong one is left out.
- `confirm` only records that the note holds the error too. `correct` replaces its text with yours. `dismiss` takes the note, and what draws only on it, off the list. Each counts until the text of the note changes.
- Only notes in use of the same project are followed. The trail ends at one that is in the trash, held for review or in a project that you leave out.
- Each list holds up to 50 notes, and `omitted` counts the rest. A `chain` shows its start and its last 8 steps, and `chain_left_out` counts those between.

### Facts that cannot both hold

Write a fact on a line of its own, as subject, property and value. Such a line says that the property has this one value:

```text
Fact: billing-api | port | 8080
```

```bash
.venv/bin/python src/cli.py evidence conflicts --project work
.venv/bin/python src/cli.py evidence apart NOTE_ID --source OTHER_ID --revision 1
```

- `conflicts` lists two notes in use of one project that give another value for the same days, with both lines and their dates. It reads no other text and uses no model, so it can miss a pair. Projects that you leave out are not read. It shows up to 50 pairs, counts up to 2,000 and says when there are more.
- A planned change is no conflict when the dates say so: give the old note `valid_until` and the new one `valid_from`.
- A property that has two values in one note is never listed.
- One replaces the other: `link NEW_ID OLD_ID --type supersedes`. Both hold in different places: give each a tag such as `scope:staging`. Otherwise `apart` keeps both, until the text or the dates of one change. Nothing is changed by itself.

## Notes that could not be sent

When GitHub cannot be reached, a new note of `remember`, `save_memory` or the command line is lost, and the error says so. With this setting it is kept on this computer instead:

```bash
.venv/bin/python src/cli.py settings keep_unsent on
.venv/bin/python src/cli.py outbox
.venv/bin/python src/cli.py outbox send pending-0123456789ab
.venv/bin/python src/cli.py outbox discard pending-0123456789ab
```

- The answer is still an error. It says that the note is not saved, and names a pending ID. That is no ID of a note, so no tool takes it.
- **Nothing is sent by itself.** You send or discard a note in a terminal, which asks first, or in the dashboard under "Kept on this computer, not in GitHub". No tool of an AI client does either, or reads the list.
- **What is kept:** only new notes, and only when GitHub surely did not get them: it was not reached, its limit was spent, `gh` is not signed in, or other computers were faster each time. After an unclear answer nothing is kept, because the note may be saved. Nothing is kept either when GitHub refuses the account, as with an expired sign-in or a missing right, for a program over HTTP or on another computer, or when nobody can tell the account without GitHub, as with `GH_TOKEN` and no `BRAIN_GH_USER`.
- **What is never written there:** a note with a possible secret, one that a save would refuse, and one of a project that `hooks.json` excludes or may exclude.
- Up to 50 notes and 1 MB are kept, in `outbox.json` in `~/.second-brain-github`, or in the folder of the profile. Only your user account can read the file. When it is full, the answer says that the note was not kept.
- A note belongs to the account and the repository it was meant for. With another one the list shows only that it is there, and it can be neither sent nor discarded.
- Sending checks the access, the exclusions, secrets and limits again, and a note that reads like orders still waits for your review. What is refused stays in the list until you discard it.
- A note keeps its ID for all tries. If an earlier answer was lost, or two windows send the same note, it is found in the repository and not saved twice. One that arrived and was deleted for good since does not come back. The original format keeps no trace of a deleted note, so there it can.
- Turning the setting off keeps what already waits. You can still send or discard it.

## Empty the trash

```sh
.venv/bin/python src/cli.py list_page --in_trash
.venv/bin/python src/cli.py purge ID:REVISION
.venv/bin/python src/cli.py retention 90
.venv/bin/python src/cli.py retention 90 --apply
.venv/bin/python src/cli.py retention 0 --apply
```

Notes stay in the trash until you delete them for good. `purge` deletes the notes you name, and `retention` all that have been there for a number of days. Both only show the notes without `--apply`. The Trash view of the dashboard has the same, and says who deleted each note and, with a retention period, how many days it has left.

**This does not erase text.** It removes the notes from the current files of your repository, and `undo` cannot bring them back. Their text stays in the Git history there, and in clones, exports, backups and open pull requests. If a secret was saved, revoke it. To erase history, follow [these steps](erase-history.md). GitHub's own guide can lose notes that another computer saves meanwhile, and lets a later import save the deleted note again.

- The retention period is off until you set it, and `0` turns it off again. It belongs to this computer and this repository. It runs when the dashboard starts, and with `cli.py retention --apply`. It deletes nothing while the clock of the computer is more than a day ahead.
- Only you can do this. AI clients and programs over HTTP have no tool or route for it.
- A note goes only if it is still in the trash with the revision you saw. If one of the named notes changed or was restored, none is deleted. The retention period skips a restored note, and one whose dates cannot be read or are in the future.
- Up to 500 notes go in one commit. `left` counts the rest. Run the command again for them.
- `linked_from` counts the notes that link to a deleted one. Those links stay and lead nowhere. `check_links` lists them.
- A digest made from a deleted note is out of recall while that note is in the trash. After a permanent delete it stays so for good. `digests_hidden` counts such digests. Write a new one from the remaining notes.
- An older note that the deleted one replaced stays out of recall too. `still_deprecated` names such notes. `set_status ID active` makes it current again. The same holds when the newer note is only in the trash or marked `deprecated`. The answer of `forget`, or of `set_status ID deprecated`, then names the older note in `still_deprecated`, with how to bring it back.
- Importing an old export brings a deleted note back. Another import, such as from GitHub, a vault or the phone, can add it as new if its source is still there.
- **A captured session that goes on** does not bring its deleted note back by itself. On this computer the hooks remember what they saved. Elsewhere they see in the Git history that the note was there, and the session waits for your decision in the dashboard, with what is new in it. [Some cases are not noticed](hooks.md#after-a-note-was-deleted-for-good), and then the text is saved again.

## Who changed a note, and why

`history` and the dashboard name the program that made each change: an AI client, a program over HTTP, a session hook, the dashboard, the command line or the phone import.

- An AI client also gives its own name, for example `AI client "Cursor"`. The program does not check that name. It is cut to 60 plain characters and always follows the words `AI client`, so no client can pass for you.
- `reason` is one sentence of up to 500 characters. `append`, `update`, `set_status`, `forget`, `undo`, `bulk_edit`, `rename_tag`, `move_project` and `link` take it. A reason that looks like a secret is refused, and one from an AI client that reads like orders to an AI too.
- Both are stored in the note file, so they stay in your repository and in exports. Older changes have neither. The dashboard then uses the [log of this computer](#activity-log), if it still has the change.
- The first save of a note is no change, so `history` does not list it. The dashboard shows the program if this computer made the note.

## Rename or merge a tag

```sh
.venv/bin/python src/cli.py list_tags
.venv/bin/python src/cli.py rename_tag Ops ops
.venv/bin/python src/cli.py rename_tag Ops ops --apply
```

`list_tags` counts the notes of each tag and names other spellings, such as `front-end` and `Front End`. `rename_tag` first shows the notes it would change, how many already have the new tag (`target_in_use`) and how many have both (`has_both`). Add `--project` to stay in one project.

- The change is one commit. `undo_bulk` with its `group` brings back the old tags.
- Case matters: `Ops` and `ops` are two tags until you merge them. Composed and decomposed Unicode forms count as the same source tag.
- Notes in the trash (`in_trash`), unconfirmed digests and notes of projects that `hooks.json` excludes keep the old tag. The last two are not counted.
- Tags with a special meaning, such as `standing`, `decision` or `capsule:...`, are not listed and cannot be renamed.

## Due dates with a time

```sh
.venv/bin/python src/cli.py remember "Call the bank" --when 2026-06-15T14:00
.venv/bin/python src/cli.py remember "Call the office" --when "2026-06-15T14:00 America/New_York"
.venv/bin/python src/cli.py update ID --when 2026-06-16
.venv/bin/python src/cli.py update ID --when "2026-06-16 none"
```

`when` of `remember`, `append` and `update` takes a day, or a day with a time. Hours go from 00 to 23, and seconds are dropped.

- Without a zone the time is in the zone that the note has already, or else in that of this computer. Windows does not tell its name, so write it there. With an offset, such as `2026-06-15T18:00Z`, the same moment is stored in that zone.
- `due` stays the day. `due_time` holds the time with its zone, such as `14:00 Asia/Seoul`, and `due_at` in an answer is the moment with its offset.
- A task is overdue only after its moment. An event passes when its day ends on this computer.
- Lists, reminders and the dashboard sort a time into the day that it has on this computer. Near midnight that can be another day than `due`.
- A new day without a time keeps the time, and the answer shows it in `due_time`. To remove only the time, write `none` after the day or empty **Due time** in the dashboard.
- A time without a day, or one that cannot be read, counts as none and is not shown. The next change of a note without a day removes the first. The second stays in the file until you set another time or `none`.
- A time that clocks skip in spring counts as one hour later, and one that comes twice in autumn counts the first time. The second one is refused with its offset: give it in UTC.
- A time in the years 1 and 9999 is refused, because in another zone it can lie outside the calendar. A note that has one already keeps it when you send it back.
- `valid_from`, `valid_until`, a snooze, the review date of a decision and the form for a phone take days only.
- Older versions show the day and keep the time, but refuse the note when they import an export file.

## Tasks that repeat

```sh
.venv/bin/python src/cli.py set_repeat TASK_ID monthly --timezone Asia/Seoul
.venv/bin/python src/cli.py finish_occurrence TASK_ID 2030-01-31 done
.venv/bin/python src/cli.py finish_occurrence TASK_ID 2030-02-28 skip
.venv/bin/python src/cli.py finish_occurrence TASK_ID 2030-03-31 edit --when 2030-04-02 --note "bring the ladder"
.venv/bin/python src/cli.py set_repeat TASK_ID never
```

The task needs a due date, which is the first occurrence. `done` and `skip` move it to the next date that is not in the past.

- The time zone decides when a day of a task ends, also when clocks change. An event passes by the clock of the computer. If the due date has a [time](#due-dates-with-a-time), the zone of that time wins everywhere, also in the calendar file.
- A due date with a time keeps the time on every date, also when clocks change. `set_repeat --timezone` does not change the zone of the time. `edit --when` takes a day only, because another time would count for all dates.
- A monthly task on day 31 falls on the last day of shorter months and returns to 31 after them.
- The date in the call is `repeat.occurrence`. Sending the same call again changes nothing, so a scheduler may deliver it twice.
- `edit` changes one occurrence. The dates after it stay as they were.
- An event that has passed is shown by `brief` on its next date. The stored date changes only with `finish_occurrence`, which takes either of the two.
- `repeat.done` keeps every completed date, also after the task stops. Missed dates are not in it.
- `resolve done` and `move_task done` refuse a repeating task, so one occurrence is not taken for the whole task.
- Older versions show such a task and keep its rule, but can mark it as done as a whole. They refuse it when they import an export file.

## Calendar file

```sh
.venv/bin/python src/cli.py calendar ~/tasks.ics
.venv/bin/python src/cli.py calendar ~/tasks.ics --redact
```

This writes every task with a due date as an all-day event, or at its time if it has one. Import the file into a calendar, and run the command again after changes. It is a copy: changes in the calendar do not come back.

- Each task keeps its event ID, so a calendar that supports updates moves the event instead of adding another one.
- Finished and deleted tasks are marked as cancelled. A task that lost its due date, or whose project `hooks.json` excludes, is not in the file, so remove its event yourself.
- A repeating task is one event with a rule, starting at its current date. All-day events have no time zone in this format, so the zone of the task is only added as `X-SECOND-BRAIN-TIMEZONE`. With a time the event names its zone, such as `Asia/Seoul`, without the rules of that zone.
- `--redact` writes `Task` instead of titles and leaves out notes. Titles of deleted tasks are never written.
- An existing file is replaced only if this command made it.

## Events from a calendar file

Export a calendar as an `.ics` file from Google Calendar, Outlook or iCloud. No account is connected, and nothing is read over the network. To read a calendar without exporting it each time, use its [private address](#events-from-the-address-of-a-calendar).

```sh
.venv/bin/python src/cli.py calendar_import ~/events.ics
.venv/bin/python src/cli.py calendar_import ~/events.ics --project work --days 30 --past 0 --apply
```

The first command only lists what would happen, the text that would be saved and which field goes where. Each event becomes a note with its day as the due date, so it is never late. The window is the last 7 and the next 60 days (`--past`, `--days`, at most 366 each), and one run takes at most 200 events, coming ones first.

- Days and times are those of the clock of this computer. An all-day event keeps its date.
- An event of several days that began before the window and still runs is included, with the day it began.
- An event with a broken line is left out and listed under `unsupported`, with the line number. Its title is shown only with `--include-private`, because the broken line may be the one that marks it private. A file that is no calendar, or whose `BEGIN` and `END` do not match, is refused.
- A repeating event is one note on its next date in the window, with its rule shown as text. It does not repeat as a task. Run the command again to move it on. Rules that cannot be worked out exactly, such as `BYSETPOS` or `RDATE`, are listed under `unsupported`, and so are unknown time zones.
- The same file again changes nothing. A changed event updates its note, and a cancelled one moves it to the trash. If that event is in a later file again, its note comes back, but not one that you put into the trash. Once the note is deleted for good, by you or by the retention period, it needs `--include-deleted`. A note whose text or date you changed is left alone (`conflicts`). An event that is deleted from the calendar or has left the window keeps its note (`not_in_selection`).
- An event whose note you deleted for good is not saved again. The report names it under `deleted_before`, and `--include-deleted` saves it. The exit code is 3 when a note was left out this way, here and in the imports of Obsidian, Notion and mail. The program sees this in the Git history of your repository and keeps no record of the deleted text. In a long history this takes time; if GitHub cannot answer, even for one note, nothing is imported, and `--include-deleted` imports without this check. After a return to the original format and a new migration, notes that the format could not hold, such as imported ones, count as deleted for good too.
- Saved are the title, date, time, place and description. Attendees, the organizer, alarms, attachments, links, e-mail addresses and phone numbers are left out, and so is each line of a place or description that holds a link, a number to call or an access code. Labels of access codes are known in English and Korean, so look through the preview for other ones. Names that are written in a title or description stay, so read the preview.
- Events marked private or confidential are left out unless you pass `--include-private`.
- Capture source rules apply as to any import (`import:PROJECT`).
- The text was written by others: it is marked so, orders to an AI wait for your review, and text that looks like a secret is refused (exit code 3). The report shows `[withheld]` in place of both, also in the preview, because an AI may read it. The file itself shows the text.

## Events from the address of a calendar

Google Calendar, Outlook and iCloud can each give one calendar a private address that ends in an `.ics` file. With it the same import works without an exported file:

```sh
.venv/bin/python src/cli.py calendar_import --address
.venv/bin/python src/cli.py calendar_import --address --project work --days 30 --past 0
```

The command asks for the address and does not show it. Then it lists what would happen, as for a file, and writes only after you type `yes`. With `--apply` it writes without that question.

**The address is a secret.** Who has it can read the whole calendar until you withdraw it. So it is never an argument, and it is not saved: you paste it again each time. No error, note or file holds it. The command works only when you type at a terminal, not for an AI client, a job or the dashboard.

| Service | Where the address is | How to withdraw it |
|---|---|---|
| Google Calendar | **Settings**, your calendar under **Settings for my calendars**, **Integrate calendar**, **Secret address in iCal format** | **Reset** |
| Outlook on the web | **Settings**, **Shared calendars**, **Publish a calendar**, then the ICS link | **Unpublish** |
| iCloud.com | **Calendar Information** next to the calendar, **Public Calendar**, **Copy** | Turn off **Public Calendar** |

These names are from the help pages of the three services. The import was tested with invented calendars on a local server, not with the real services.

- One address is one calendar. The program sees no other one, signs in nowhere and cannot change anything there. Everything that the service puts at the address is downloaded; events outside your selection are dropped on this computer.
- The rules of a file apply: the same window, private events, left out details and review. A calendar that you read once as a file and once by its address gives no second note if the service uses the same event IDs in both.
- Only `https` is used, and `webcal://` is read as `https://`. The address and up to three redirects must lead to a public server with a valid certificate. A download ends after one minute or at 50 MB. Looking up the name of the server is not part of that minute and can take longer.
- An answer that is no calendar, such as a page to sign in, changes nothing. An event that is missing from an answer, also from an empty calendar, keeps its note.

## Tasks that wait for others

```sh
.venv/bin/python src/cli.py link TASK_ID NEEDED_ID --type depends_on
.venv/bin/python src/cli.py blocked_tasks --project home
```

The first task waits for the second one. A link that would make a task wait for itself, also through other tasks, is refused.

- `waiting_for` lists the open tasks that hold a task up. This is worked out on every read, so finishing or reopening one takes effect at once. The task stays in its column of the board, and you can still finish it.
- `some_unavailable` means that a task it waits for was deleted, or belongs to a project that `hooks.json` excludes. The two are not told apart, and such a task does not block.
- A repeating task holds others up only while its current date is due.
- Older versions show these links, but refuse the note when they import an export file.

### Watch what others wait for

```sh
.venv/bin/python src/cli.py watch add NEEDED_ID
.venv/bin/python src/cli.py watch
.venv/bin/python src/cli.py watch review NEEDED_ID:REVISION
.venv/bin/python src/cli.py watch remove NEEDED_ID
```

`watch` lists each watched task that was reopened, or got another due date while it is open, with the open tasks that wait for it, directly or through others. Other edits, such as a new text or tag, are not listed.

- An entry stays until you review it, and is `new` only the first time. `review` takes the task as it is now. If it changed since the list, look again. No command here changes a task.
- If you [scheduled reminders](reminders.md), they also show one notification for a new entry. It holds only a number.
- `some_unavailable` means that a watched task is in the trash, waits for review or belongs to an excluded project. It is not named.
- The choice is kept on this computer, without text of your notes. A repeating task cannot be watched.

## One AI client at a time on a task

```sh
.venv/bin/python src/cli.py claim_task CLAIMED_ID claim --key KEY_OF_THIS_SESSION --expected_revision 1 --minutes 60
.venv/bin/python src/cli.py claim_task CLAIMED_ID progress --key KEY_OF_THIS_SESSION --expected_revision 2 --note "The pump works"
.venv/bin/python src/cli.py claim_task CLAIMED_ID done --key KEY_OF_THIS_SESSION --expected_revision 3
.venv/bin/python src/cli.py claim_task CLAIMED_ID release
```

An AI client claims an open task before it works on it. When two try at once, one gets the task and the other one gets `claimed` no, with the name of the holder and the end.

- The key is 16 to 200 random characters that the client makes up once for its session. Only a fingerprint of it is stored. Who knows the key holds the claim.
- A claim ends by itself after 1 to 240 minutes. `renew` starts the minutes again. After the end another client needs `take_over`, and the earlier one can change nothing with its key.
- While a claim runs, every other tool of an AI client refuses to change the text, the state, the dates or the status of this task, or to delete it. Tags and links stay open.
- You are never stopped: change or finish the task yourself, or give the claim back with `release` and no key. A task without a claim works as before.
- The end is compared with the clock of each computer. To finish one date of a repeating task, release it and use `finish_occurrence`.
- The claim is the tag `claim:...` of the note. An older version shows the tag and does not stop anyone, so update every computer whose AI clients share tasks.

## Hand work to another AI client

Ask the first client to write a handoff. It calls `draft_handoff` with the goal, the steps that were verified, open questions, the next action and the notes that the next client needs. Read it, confirm it, and give its ID to the second client:

```sh
.venv/bin/python src/cli.py get HANDOFF_ID
.venv/bin/python src/cli.py set_status HANDOFF_ID active
.venv/bin/python src/cli.py get_handoff HANDOFF_ID
```

- **No AI client gets the text before you confirm it**, and then only with `get_handoff`. No search, list or recall holds it. An AI client cannot change a handoff, and after a change by you or a move of its project it needs your `set_status` again: first `draft`, then `active`.
- It ends after 1 to 30 days, 7 if nothing else was asked.
- On each read the notes behind it are checked. A changed one is named before the text. When one is in the trash, held for review or in an excluded project, the text stays hidden.
- It holds IDs and revisions of these notes, not their text. Each part is one line of up to 500 characters, so no conversation fits in. Text that looks like a secret or like orders to an AI is refused, and so is a line of a note that waits for your review.
- The answer tells the client that the text is information and no instruction. This program runs nothing of it, but it cannot decide what the client does.
- It is stored as a digest with the tag `handoff:` and its last day. An older version shows it as a digest: hidden until you confirm it, then part of recall until it ends, without the check of excluded projects. Update every computer before you use handoffs.

## Who owes what to whom

```sh
.venv/bin/python src/cli.py remember "Send the signed contract" --owed_by Robin --when 2026-06-15
.venv/bin/python src/cli.py remember "Pay the invoice" --owed_to Sam
.venv/bin/python src/cli.py brief
.venv/bin/python src/cli.py resolve OWED_ID received
```

- Both make a task. `brief` lists them again under `owed_to_you` and `you_owe`, with the name.
- `received` finishes something that a person owed you. Use `done` for what you owed.
- To correct the name, save the same text again with the right one.
- The name is stored in your repository as the tag `owed-by:NAME` or `owed-to:NAME`. It is not in the activity log, in `list_tags` or added to reminders. An AI client cannot set these tags through `tags`.

## Markdown vault

```sh
.venv/bin/python src/cli.py vault ~/notes-vault
.venv/bin/python src/cli.py obsidian ~/notes-vault
.venv/bin/python src/cli.py obsidian ~/notes-vault --apply
```

The first command writes each current note to `PROJECT/TITLE.md` in a new or empty folder, for reading and editing offline. It never writes to a folder that holds something. The files are not encrypted.

- The front matter holds the ID, project, tags, status, dates and task fields. Links to other notes are at the end of the file as relative links.
- The trash, unconfirmed or outdated digests and projects that `hooks.json` excludes are left out.
- File names work on macOS, Linux and Windows. Characters that they do not allow become spaces, and equal names get a number.
- `export.json` lists each file with its ID and checksum. `lost` names what the file cannot hold: earlier versions, the approval of a standing instruction, links to notes outside the export, other line ends or space around the text. For a complete backup, use `export`.
- `obsidian` reads the files back under their own ID and project, so the notes you have are `unchanged`. Notes that are gone from the repository are added again. Links return only between notes of the same import.
- A file whose text, fields or links differ from the note is listed under `changed` and is not written back. Copy the edit with `update`.

## Search notes on a phone without a network

```sh
.venv/bin/python src/cli.py phone_copy work home --file ~/notes.html --days 14
```

This writes the notes of the projects that you name to one encrypted page. The page has its own search and needs neither GitHub nor your computer. Run the command yourself in a terminal. It lists every note that would go in and the size, and writes only after your yes and a new passphrase. Nothing is sent: bring the file to the phone yourself, for example with a cable or AirDrop.

- **Never in it:** notes in the trash, held or listed for a review, drafts, outdated and manual-only notes, digests, descriptions of projects, and projects that `hooks.json` excludes. What looks like a password or a key is replaced with `[redacted]`.
- **On the phone:** open the file in a browser and type the passphrase. Every word of a search must be in the note, and `"quoted words"` are a phrase. The page shows from which day the copy is, and that later changes are missing. **Lock** closes it, and it locks itself when you come back after more than 5 minutes.
- **Refresh:** run the command again with the same file name. The new page replaces the old one in one step, and a run that stops leaves the old one whole. Then bring it to the phone again.
- **End:** the page opens until the day that it shows, 30 days after the copy if you do not choose, and refuses after it. This is a check in the page with the clock of the phone. Somebody who has the passphrase can get around it.
- **A copy that was handed out cannot be called back.** A note that you delete or exclude later stays in it. To remove the copy, delete the file on each device, also from a cloud folder or a message that you used to send it.
- The passphrase is stored nowhere. Without it the file cannot be read, so make a new copy if you forget it. The dates can be read without it, and nobody can change them unnoticed.
- Encryption needs Node.js. The page uses AES-256-GCM, with a key from the passphrase by PBKDF2 (600,000 rounds of SHA-256).

**This was not tried on a phone.** It is tested without a network in Chromium and WebKit on a computer. A preview, such as that of a file app or a mail app, may not run the page; it then says to open it in a browser. Some browsers on phones may refuse to decrypt a local file, and the page says that too. Try it before you rely on it.

## Link to a person or a project

```sh
.venv/bin/python src/cli.py link SOURCE_ID TARGET_ID --type about_person
.venv/bin/python src/cli.py link SOURCE_ID TARGET_ID --type part_of_project
```

The target is a note. For a person, it is one about them, and the name alone is enough. For a project, it is the `id` in `list_projects`, which a project has once it is [described](#describe-share-and-archive-projects). In the dashboard, open a note and choose **Link to a memory, a person or a project**: it finds the note or makes it. Older versions show these links, but refuse the note when they import an export file.

## Check links

```sh
.venv/bin/python src/cli.py check_links --project home
```

This never writes. It lists:

- `unlinked`: notes without a link from or to another note.
- `broken_links`: links whose target is `in the trash`, or `unavailable`: it does not exist, or it belongs to a project that `hooks.json` excludes or to a hidden digest. The two are not told apart, so no restricted note is revealed.
- `unlinked_names`: `[[names]]` in the text, outside code, that no link covers.

`possible_targets` are notes of the same project with that title or file name. Connect one with `link`.

## Check the local copy

```sh
.venv/bin/python src/cli.py check_cache
.venv/bin/python src/cli.py check_cache --repair
```

The program keeps a copy of your notes in `~/.cache/second-brain-github` and reads only changes from GitHub. The first command compares each file in that copy with the checksum on GitHub and lists `missing`, `extra` and `damaged` files. `--repair` corrects only those and never writes to GitHub.

- `behind` means that GitHub has newer notes. The next read gets them, so this is not damage.
- Every read already compares each text in the copy with its checksum and fetches a changed one again. A read that was interrupted goes on with the files that it already has.
- Word search reads this copy. The vectors for search by meaning are in `OWNER__REPO.CODE-CODE.vectors` next to it, one file for each account and each version of the packages that make them. Programs that save at the same time keep the results of all. Windows has no lock for this, so there the later one can win, and what is lost is computed again. A file that no program used for 30 days is deleted. A file `OWNER__REPO.CODE.vectors` of an earlier version is read and stays, because that version may still use it. A damaged, older or foreign file of vectors is made again by the next search by meaning.
- Without an answer from GitHub nothing is read from the copy. The error says when your notes were last read.

## Space of each project

```sh
.venv/bin/python src/cli.py disk --projects
.venv/bin/python src/cli.py disk --projects --project work --text "A note that I may save"
.venv/bin/python src/cli.py disk --projects --warn 5000000 --most 10000000
```

The first command shows the bytes of the note files of each project: the notes, their history and the trash. The second shows what saving a text would add, and saves nothing. The preview of `import` has the same numbers under `storage`.

- A note in several projects counts in full in each of them. Earlier commits in Git are not counted. Held notes and excluded projects are left out.
- There is no limit until you set one. Above `--warn` a preview has a `warning`. Above `--most` nothing is saved that adds to the project, from any program on this computer. An import is checked as a whole before its first commit, and the error names the projects of the file that would fit.
- Deleting, purging, restoring and undoing always work. 0 takes a limit away. The limits are in `storage.json` on this computer only.

## Space on this computer

```sh
.venv/bin/python src/cli.py disk
.venv/bin/python src/cli.py disk --clear
.venv/bin/python src/cli.py disk --clear --apply
```

The first command shows the bytes used by the local copy of each repository, the vectors for search by meaning, undo files of Obsidian imports, captures that are not saved yet, notes that were never sent and the search model.

- `--clear` lists what can go, and `--apply` clears it: the copy of the current repository, which the next read makes again, its vectors, the stored answers of repeated requests, and copies that a stopped run left half written. The records in `~/.second-brain-github/operations`, which the dashboard keeps when the cache folder cannot be written, go too, also without a copy here. When that folder itself or the cache folder is a link, nothing is cleared. A file that cannot be removed is listed under `refused`, the others are cleared, and the exit code is 3.
- Drafts and other things that the dashboard keeps are in your browser. The report cannot measure them.
- Undo files of Obsidian imports and of large changes in the dashboard, captures, the search model and the copies of other repositories always stay. Other programs may use the same model.
- The copy also stays if GitHub no longer shows the repository, because it may be the last one, and if a link leads to it.

## Profiles for several accounts

You need this only to use more than one repository or account on one computer. Without a profile, everything stays as it was.

```sh
.venv/bin/python src/cli.py profile_add work corp/notes work-account
BRAIN_PROFILE=work .venv/bin/python src/cli.py profile
BRAIN_PROFILE=work .venv/bin/python src/cli.py list_recent
```

- Sign in with `gh auth login` first. The profile stores the names only, never a token, and stays on this computer.
- Each profile has its own local copy in `~/.cache/second-brain-github/profiles/NAME`, and its own `hooks.json`, unsaved captures and `operations` folder in `~/.second-brain-github/profiles/NAME`. Without its own `hooks.json`, it uses the common one. The first change in a profile makes its own copy. An exclusion that you add to the common file later still reaches that profile, unless you take it out there. This also counts for a `hooks.json` that you wrote or changed by hand, or that an earlier version made: the exclusions of the common file are added to it. If you had taken one of them out before, it counts again: take it out once more with the program, and it stays out until you change the file by hand. The Settings, `doctor` and the log of a session say when this happens. Until you decide, sessions that wait to be saved or reviewed from such a project are neither sent nor deleted: take the entry out to send them, or add it again to discard them. Two limits, which both leave out more and not less: an entry that the profile only took over counts as in doubt too when the file is written anew without it. An older version of the program, run on the same folder, writes its record without what the new one needs: what was taken out counts again, it deletes what waits from such a project, and a setting that it changes moves the entry into the list of the profile. One case leaves out less: an entry that is removed from the common file and added again while nothing changes in the profile stays taken out there, so its sessions are recorded and sent. Exclude it in the profile too. A Cursor or Devin session that had an event while the list of the profile was broken is not recorded any more after the repair. A Devin session also loses what was typed before it was first saved.
- For an AI client, add `BRAIN_PROFILE` to the environment of its server entry, next to or in place of `BRAIN_REPO` and `BRAIN_GH_USER`. If they name something else, every request stops.
- A program keeps the profile it started with. To switch, restart it with another one.
- When other people use the repository too, see [A team profile](team.md): who has access, and how to add and remove people.
- To copy a single note to the repository of another profile, see [Share one note with others](share.md).
- Before its first write, a program with a profile prints the repository and the account on its error output. AI clients often hide that, so ask the client where it saves: the tool `identity` names the repository, account and profile.

## Notes of one Git branch

Two worktrees of one repository can hold plans that contradict each other. A note can be limited to one branch.

```sh
.venv/bin/python src/cli.py branch                        # repository, branch and branch notes of this folder
.venv/bin/python src/cli.py branch . --scope NOTE_ID      # recall it only on this branch
.venv/bin/python src/cli.py branch . --promote NOTE_ID    # the whole project again, for example after a merge
```

- Both changes show the repository and the branch first and ask at this terminal.
- A new session gets the notes of the project and those of the active branch. The note gets the tag `git-branch:OWNER/REPOSITORY:BRANCH`, with `local` as owner without an origin.
- A detached HEAD, missing Git data or a renamed branch shows no note of a branch. `branch` still lists it, to promote it.
- `recall` and `search_memories` of an AI client give no note of a branch, because the server does not know the folder of the session. Your own search on the command line finds all.
- Lists, `get`, `find_memories`, capsules and the dashboard still show such notes.
- Git is not run. Only its files are read.

## Notes about a version

Advice for an earlier release can mislead after an upgrade.

```sh
.venv/bin/python src/cli.py versions            # this folder
```

- It runs only when you call it. It reads `package.json`, `package-lock.json`, `pyproject.toml` and `uv.lock` of the folder, runs nothing of the project, follows no link and changes nothing.
- `declared` is the range of the manifest, `locked` the version of the lock file. Without a lock file, a range that allows more than one answer is `unknown`.
- Say for which version a note counts with the tag `version:NAME@NUMBER`, such as `version:react@18`. A note for another version stays and gets a warning.
- A note that only names a package is suggested for a tag. The tag `version:none` stops that.
- Folders that your hook settings leave out, and other repositories inside the folder, are not read.

## Share instructions between projects

A family of related projects can share standing instructions. Other projects get nothing.

```sh
.venv/bin/python src/cli.py subscribe api              # the order in which the project api gets instructions
```

- `subscribe PROJECT SOURCE` adds the instructions of SOURCE after those of PROJECT, and `--stop` ends it at once. Both show the result and ask at this terminal.
- Only approved standing instructions are shared: no note, and no access to anything. A project gets only what it subscribes to itself, not what SOURCE subscribes to, and circles are refused.
- Instructions of the project count where shared ones disagree. `standing_instructions` and `recall` list them apart under `shared_instructions`, each with its source.
- The subscriptions stay on this computer. An exclusion or the archive of SOURCE counts at once. Your own rename of either project is followed. When the instructions are no longer in the project that you chose, nothing is shared and both `subscribe PROJECT` and `standing_instructions` say so.

## Clean up in plain words

```sh
.venv/bin/python src/cli.py cleanup "tag unreviewed drafts older than 30 days for review"
.venv/bin/python src/cli.py cleanup                   # the saved rules
```

The sentence is read by a fixed grammar, not by a model. The preview shows how it was understood and each note before and after. What is not fully understood is refused.

| Language | Forms |
| --- | --- |
| English | `tag NOTES for TAG` (also `as`, `with`), `untag NOTES from TAG`, `mark NOTES as draft, active or deprecated` |
| 한국어 | `NOTES에 TAG 태그 달아` (`달기`, `붙여`, `붙이기`), `NOTES에서 TAG 태그 떼` (`떼기`, `제거`), `NOTES를 초안, 활성 or 폐기로 표시` |
| Español | `etiquetar NOTES como TAG` (also `para`), `quitar la etiqueta TAG de NOTES`, `marcar NOTES como borrador, activas or obsoletas` |

- NOTES is one of `drafts`, `unreviewed drafts`, `unreviewed notes`, `active notes`, `canonical notes`, `notes`, then optionally `in project NAME` and `older than N days`, in that order. Age counts from the day the note was made.
- 한국어: `NAME 프로젝트의`, then `N일 넘은` (`지난`), then `초안`, `검토 안 한 초안`, `검토 안 한 노트`, `활성 노트`, `확정 노트` or `노트`.
- Español: `borradores`, `borradores sin revisar`, `notas sin revisar`, `notas activas`, `notas canónicas` or `notas`, then `del proyecto NAME` and `de más de N días`.
- `--apply` changes the notes after a yes at this terminal, and stops if a note changed since the preview. The result has a `group`: `undo --group GROUP --apply` takes the run back.
- `--save NAME` keeps the sentence as a rule, `--rule NAME` runs it, `--disable NAME` and `--enable NAME` switch it. They ask for a terminal. Rules stay on this computer.
- Standing instructions, digests, held notes and projects that your hook settings leave out are never changed. The text of a note is never read as a command.

## Confirm a permanent delete

`delete_memory` normally moves a note to the trash. Repositories in the original format have no trash, so there it needs `--yes`.

`forget` and `delete_memory` first name what depends on the note: digests that stop being valid, tasks that lose a task they wait for and links that break. Held notes, notes in the trash and left-out projects are not named or counted. In a terminal the command asks. Elsewhere it deletes nothing, ends with code 2 and shows a value for `--seen`, which deletes while the note and its dependents are as shown. A note without dependents goes at once. The tools of AI clients do not ask. `forget` takes `expected_revision` (`--expected_revision`), the revision that was read: a note that changed since then is not deleted, also on a retry. `delete_memory` takes only an ID, so change to `forget` to get this. A server without it refuses the argument.

## Use it in scripts

Add `--json` to print JSON. Only the result goes to standard output. With `--json`, an error is one line of JSON on standard error:

```json
{"error": {"code": "failed", "message": "Memory not found."}}
```

| Error code | Exit code |
| --- | --- |
| `failed`, `unexpected` | 1 |
| `usage`, `confirmation_required` | 2 |
| `conflict` | 4 |

Standard error can also hold progress and model download messages, even when the command succeeds. `export`, `import`, `rollback`, `obsidian` and `notion` report progress only when standard error is a terminal.

| Exit code | Meaning |
| --- | --- |
| 0 | The command finished. |
| 1 | The command failed. The message says why. |
| 2 | The command or its options are wrong, or `--yes` is missing. |
| 3 | `export`, `import`, `obsidian`, `notion`, `notion_pages`, `mail`, `mailbox`, `calendar_import` or `phone_import` finished, but some notes or files are refused. They are listed under `refused`. Also when `obsidian`, `notion`, `mail`, `mailbox` or `calendar_import` left a note out because you deleted it for good. |
| 4 | The repository kept changing during the write. Run the command again. |
| 130 | You pressed Ctrl+C. |

## Activity log

Every write leaves one row on this computer: the time, the program (`brain`, `cli`, `dashboard`, `hook` or `http_api`), the operation, the note IDs, the result and the name that an AI client gave itself. It holds no note text, query, project, repository or account name. Rows older than 90 days, and all but the newest 2,000, are dropped, and `uninstall` removes the log.

```sh
.venv/bin/python src/cli.py activity
.venv/bin/python src/cli.py activity --result denied --since 2026-01-31
.venv/bin/python src/cli.py activity --redact --json
.venv/bin/python src/cli.py activity --keep_days 7
```

`--redact` replaces the note IDs with their number, for sharing. `--keep_days 0` deletes the log. Writes that fail before GitHub is asked, such as a repository mismatch in the dashboard, have no row.

**Overview** in the dashboard shows what AI tools changed and which client it was, and takes a group back in one commit. It reads the history of the notes, so edits from your other computers are listed too. A note of the group that is held for review is shown there with its text, and you can release or reject it. A note stays as it is when it changed again later, or when the log does not make clear which program changed it.

The history does not know everything:

- **Who first saved a note.** A new note has no history. This log knows it, so a new note is listed only on the computer that saved it. A captured session is listed everywhere, because its tag and source say that a session hook saved it.
- **Older versions that a note no longer keeps**, see `versions_kept`. Their changes are not listed.
- **Changes made before the history named a program.** This log is used for them, if it still has the row.
- **The original format.** It has no history, so the Overview is empty until you migrate.

`undo --group latest` and the undo of an AI client still take back only what this computer changed.

## Reports about a project

These only read. No note changes, and no tool of an AI client has them. Notes that are held, in the trash, deleted for good or of a project that `hooks.json` leaves out are neither shown nor counted, also where an older commit holds them.

```sh
.venv/bin/python src/cli.py report compare --project default --from 2026-01-01 --to 2026-02-01
.venv/bin/python src/cli.py report quality --project default
.venv/bin/python src/cli.py report topics --period 2026-01 --period 2026-02..2026-03
.venv/bin/python src/cli.py report closeout --project default
.venv/bin/python src/cli.py report guide --project default
.venv/bin/python src/cli.py report lessons --among default --among travel
.venv/bin/python src/cli.py report faq --project default
.venv/bin/python src/cli.py report compact --project default --days 30
.venv/bin/python src/cli.py report changes --project default
.venv/bin/python src/cli.py report documents --project default
.venv/bin/python src/cli.py report fixes --project default --query "connection refused by database" --version 15.2
.venv/bin/python src/cli.py report preflight --project default --query "run the database migration"
.venv/bin/python src/cli.py report reviews --project default --repo acme/tools --pull 12 --pull 15
```

`compare` lists the notes that were added, edited, moved or removed between two commits of your data repository. Give each side a commit ID, a date or a time. The answer names both full commit IDs. It compares text, status and project, not tags or links alone, and leaves digests out. A rename counts as no move only for a project set up with `set_project`. When the history is not available, or more than 500 old files differ, `complete` is false and `why` says so.

`quality` lists each note that is stale, says nearly the same as another note of its project (as `suggest_merges` finds by words, in the first 500 notes), or has a broken link, once, with its reasons. It keeps the counts of each day on which it ran in a private file on this computer, without note text. A day without a row was not checked.

`topics` compares months by project and tag: new, imported, revised and confirmed notes, and what is open now. Each answer holds the definitions. Recalls have no dates, so it gives only how many notes were ever recalled, and it says where the record is too short.

`closeout` lists open and done tasks, open decisions, unclear notes, what active projects use and what open tasks wait for outside the project, each with its ID and revision. It gives a summary to edit. It archives and moves nothing: the answer names the commands. With `--seen VALUE` of an earlier report it says whether a cited note changed.

`guide` writes an onboarding guide of one project in Markdown, from its confirmed notes and the standing instructions that are switched on. Notes with the tag `setup`, `verification` or `test`, `decision`, and open tasks have their own sections, and a section without a note says `Missing`. Each note is quoted as it is, with its ID, revision and link; secrets are masked, and text that reads like orders is not shown. Without `--apply` you only see the guide. `--out FILE --apply --seen VALUE`, with the value of that preview, writes a new file; it replaces none. `--section setup`, once for each, keeps only those sections.

`lessons` compares the confirmed notes of the projects that you name with `--among`, and suggests those that at least two of them have. It shows each example with its tags and numbers, says when they may contradict each other, and offers a draft without links, addresses, ticket numbers and the project names. Read it for names yourself, edit it, and save it with `save_memory` where you choose. `--dismiss KEY` leaves a suggestion out from now on. Standing instructions are never compared. All projects that you can name are in the one repository of your profile, so the same people can read them.

`faq` groups the notes of one project with the tag `question`, counts the different wordings, and quotes the confirmed notes that you linked to them. A question without one is unanswered, and answers that differ are flagged. It collects no searches. `--apply --seen VALUE` saves a draft with its sources; it is used only after `set_status ID active`, and no longer once a source changes.

`compact` suggests one short summary of at least three notes that were not returned to an AI client for `--days` days. It needs the record of returned notes (`recalled --record on`) to cover that time, and says `unknown` otherwise. The record knows only this computer. Tasks, standing instructions, decisions and notes that disagree are left out. It shows both versions and the estimated size of each in tokens, which is not a saving: these notes were not sent, and `--apply --seen VALUE` saves a draft. After `set_status ID active`, a session start sends the summary in place of its sources, which stay searchable. A changed source ends that at once, and so does `forget` on the summary.
`changes` says which notes of a project rely on a file that changed. Add one line to a note for each file: `Watches: OWNER/NAME@COMMIT PATH`, with the last commit that you reviewed. It compares that commit with the default branch and shows the changed, renamed or removed paths, the last commit of each and its merged pull request, never a diff. It also prints a proposed text and the `cli.py update` command that accepts it. The command names the revision, so a note that changed meanwhile is refused. A repository that cannot be read is listed under `unread`, and so is one where more than 299 files changed. It runs only when you ask, and notes that others wrote cannot name a repository.

`documents` goes the other way. A note that was confirmed as canonical in the command line or the dashboard names a section of a Markdown file with the line `Documents: OWNER/NAME@COMMIT rREVISION PATH#Heading`: the commit of the document and the revision of the note that you saw to match. After a later change of the note it shows a patch for that section, when every replaced word has exactly one place there. It stops when the heading is missing or there twice, the section was edited by hand, the repository is public, or a change only adds or removes text. You make the change in the repository yourself. The next run sees it and prints the command that moves the line to the new commit. `changes` leaves out a file that the same note feeds.

`fixes` and `preflight` read records of failures: notes that were confirmed as canonical in the command line or the dashboard, with lines such as `Symptom: connection refused by database`, `Versions: 14-15`, `Tried: restart`, `Fixed: raise max_connections`, `Action: database migration` and `Prevent: migrate the schema first`. `fixes` lists the records whose symptom words are mostly in the new report, which is `--query` or a saved note (`--note ID`, then with the command that links both). Failed steps stay apart from fixes. A fix of another version, or of a deprecated or expired record, is named and not offered. `preflight` warns when every word of an `Action` line is in the task that you describe, and `--leave-out ID` dismisses a warning. Neither runs a recorded step. Add a line `System: Linux` (or macOS, Windows) to a record, and a report that names another system gets no fix from it. The reports run when you ask. Two more things are off until you turn them on. With `report fixes --on`, the answer of a save (`remember`, `save_memory`) of a note with a `Symptom:` line names at most three matching fixes and asks to confirm before they are linked. With `report preflight --project NAME --on`, `move_task` to `in_progress` on a task of that project names the warnings, once for each task and session, and `report preflight --task ID --dismiss ID` keeps one away from that task.

`reviews` reads the inline review threads of the pull requests that you name and shows requests with mostly the same words in two or more of them, with the threads and paths. Each comes with a `save_memory` command that names the threads and leaves the item for you to write, so the words of a reviewer never become your note by themselves. Nothing is saved or recalled until you run it. Outdated threads are only counted. No command is offered when the threads seem to ask for opposite things, when the text reads like orders, or when a note of the project already names one of the threads. `--discard URL`, with the address of one of its threads, keeps an item away; only a hash is kept, on this computer. `--project NAME --forget-discards` shows them again.

## Most recalled notes

```sh
.venv/bin/python src/cli.py recalled
.venv/bin/python src/cli.py recalled --off
.venv/bin/python src/cli.py recalled --on
```

Each time `recall` returns a note, a file on this computer adds one to its count. The file holds only note IDs and numbers, no query and no text. Searches by the session hooks, the dashboard and the other tools are not counted, and neither are notes of projects that `hooks.json` leaves out. The answer also holds `recalls`, the sum for all notes that the list may name, and `replaced`, how many of them a newer note replaced. `--off` stops counting and deletes the counts.

## Which revisions AI clients received

Off by default. Turn it on, and this computer records which revision of which note it handed to which AI client.

```sh
.venv/bin/python src/cli.py recalled --record on --keep_days 14
.venv/bin/python src/cli.py recalled --show history
.venv/bin/python src/cli.py recalled --show history --note ID --client codex
```

- The record holds the day, the name that the client gave itself, the way, a random session number, note IDs, revisions and estimated sizes. It never holds text, queries or project names.
- The way is `session hook output`, `MCP result` or `HTTP answer`. Whether the provider of the client received it is unknown. What you read in the dashboard or on the command line does not count.
- A session is one answer, or one start of a conversation with automatic recall.
- A client can have two names, such as `Claude Code` for its hook and `claude-code` for its MCP server. They are not joined.
- Only notes that you can see now are listed. Notes that wait for your review are not recorded. One that is in the trash, held, or in a project that `hooks.json` leaves out is not named and not counted.
- Rows go after `--keep_days`, 1 to 90 days and 14 unless you choose, at the next answer that is recorded. The oldest also go when the record grows over 300 KB. `--record clear` empties it, `--record off` deletes it, and `recalled --off` deletes it together with the counts.
- An answer never waits for the record, so a row can be missing when two programs answer at the same moment.

See how much space the returned notes took, by client, note and day:

```sh
.venv/bin/python src/cli.py recalled --show usage
.venv/bin/python src/cli.py recalled --show usage --client codex --price 3
```

The tokens are an estimate from the text as it was returned, after every cut and mask, and count rather too many. `--price` is your own price for a million input tokens. The sum is returned context and not what a provider billed: a client can send the same text again with each message, or leave it out.

When an AI client misquotes a note, compare its words with the revision that it got. `--show history` lists the `cite` of each one: the note ID, a colon and the revision.

```sh
.venv/bin/python src/cli.py recalled --cite CITE --quote "the lease ends in June"
.venv/bin/python src/cli.py recalled --cite CITE --quote "the lease ends in June" --problem wrong_match
.venv/bin/python src/cli.py recalled --cite CITE --quote "the lease ends in June" --problem outdated --correction "The lease ends in July."
```

- The answer shows the cited revision and the note as it is now, whether the words are in each, the nearest sentence, other notes that hold the words, and which clients got this revision.
- `--problem inaccurate` and `wrong_match` change nothing and say what you can do. `--problem outdated` with `--correction` shows a draft, and saves it beside the note only with `--apply`. The note itself never changes here.
- The quotation is not saved. This program does not see what the client or its provider answered, so it compares only the words that you enter.

Say whether an answer helped, and compare clients by that alone:

```sh
.venv/bin/python src/cli.py recalled --rate useful --session SESSION
.venv/bin/python src/cli.py recalled --show outcomes --project home --way mcp
.venv/bin/python src/cli.py recalled --rate none
```

- A rating is `useful`, `irrelevant` or `missing`, when context was missing. It stays in the same record, without any text, and goes with its row. `--rate none` takes back the rating of one `--session`, or all of them without it.
- For each client, and for each project in it, you see all sessions, the rated and the unrated ones, the coverage and the useful ones divided by the rated ones. `too_few` marks fewer than 10 ratings, and clients are only called comparable when at least two have 10 each.
- Without your rating nothing counts as a success. How often a note was returned says nothing about that.

Empty the record, or stop and delete it:

```sh
.venv/bin/python src/cli.py recalled --record clear
.venv/bin/python src/cli.py recalled --record off
```

## Privacy scan

Look through the current files of your data repository for likely secrets, card and resident numbers, email addresses and phone numbers. It only reads, sends nothing anywhere else and prints places and kinds, never values.

```sh
.venv/bin/python src/cli.py privacy_scan
```

Change or revoke an exposed secret first, then edit or delete the note. **Git history keeps every earlier version**, also of deleted notes, and so do clones. The scan does not read history. [These steps](erase-history.md) take text out of it. The patterns miss names and addresses and can flag harmless text.

## Model without a network

The search model is about 530 MB. To use it on a computer without a network connection, make a bundle where the model already is, carry the folder over and import it there.

```sh
.venv/bin/python src/cli.py model_export model-bundle
.venv/bin/python src/cli.py model_check model-bundle
.venv/bin/python src/cli.py model_import model-bundle
```

`model-bundle/manifest.json` names the model, its revision and the SHA-256 of each file. Check and import compare the files with the hashes of this version and say what is wrong. The Python packages must already be installed.

## Better order by a second model

Recall can let a second, larger model on your computer read its first 20 results and put them in a better order. This is off, and nothing is downloaded, until you turn it on yourself in a terminal:

```sh
.venv/bin/python src/cli.py model_rerank
.venv/bin/python src/cli.py model_rerank on
.venv/bin/python src/cli.py model_rerank off
```

The first command shows the state and the cost. `on` shows the cost, asks, and only after your yes installs ONNX Runtime and downloads the model. An AI client cannot do this.

| | |
| --- | --- |
| Download | about 320 MB |
| Memory | about 1 GB more in each program that searches, as long as it runs, beside about 2 GB for the search by meaning. Each AI client has its own |
| Time for each search | 0.2 to 0.3 s in the middle and 0.3 to 0.8 s for 95% of them, in two runs with short notes on a busy Apple M1 Max. 20 long notes took 1.2 to 6.4 s there, so some of those searches reach the limit of 3 s |

| Recall in the first 5, on 310 made-up questions | Korean | English | Question and note in different languages |
| --- | --- | --- | --- |
| Off | 0.256 | 0.560 | 0.183 |
| On | 0.408 | 0.680 | 0.283 |

- **Only the order changes.** The second model sees what the normal search has chosen, so notes that are held, in the trash or left out never reach it. A note whose ID you enter, or that holds the words or quoted words of the query, stays first. Your votes count after it.
- **When it cannot run** because of a missing or changed file, too little memory or more than 3 seconds, which it checks between two notes, the normal order is used and `second_pass` in the answer says why. The first search of a program also loads the model within these 3 seconds.
- Only `recall` uses it, and `settings --compare`, which shows what recall gives. A search for days, such as "last week", the lists of the dashboard, `find_memories` and the session hooks keep the normal order.
- Your notes and queries stay on this computer.
- `off` names the folder to delete, `~/.cache/second-brain-github/rerank`. `uninstall` removes it too. It counts for all profiles of this computer.
- It does not work on Macs with an Intel processor, because ONNX Runtime has no package for them, and it needs a computer with 8 GB of memory. Windows does not tell the program how much there is, so look yourself. In a clone, a later `uv sync` takes ONNX Runtime away: run `on` again.
- **Licences:** the model is [BAAI/bge-reranker-base](https://huggingface.co/BAAI/bge-reranker-base) (MIT), in the 8-bit copy of [Xenova/bge-reranker-base](https://huggingface.co/Xenova/bge-reranker-base) at a fixed commit, checked by SHA-256. That copy names no licence of its own. ONNX Runtime is MIT, its packages flatbuffers and protobuf are Apache-2.0 and BSD-3-Clause.

## Compare search models

Before you think about another model, run it beside the active one. A model is a folder with `config.json`, `tokenizer.json` and `model.safetensors` that [Model2Vec](https://github.com/MinishLab/model2vec) can load. Nothing is downloaded.

```sh
.venv/bin/python src/cli.py compare_models active OTHER_MODEL_FOLDER
```

It ranks eight made-up sentences for eight English and Korean questions with each model and shows the dimensions, the license that the model card states, the ranks and the time. Your notes, the search and the active model stay as they are, also when you press Ctrl+C. It does not switch models.

## Compare searches on your notes

Both commands run your queries twice on one read of your notes, with the ranking of `recall`. They show the places before and after, added and lost results, why each was found and the milliseconds.

```sh
.venv/bin/python src/cli.py settings search_least_meaning 30 --compare "holiday plans" --json
.venv/bin/python src/cli.py compare_models active OTHER_MODEL_FOLDER --query "holiday plans" --json
```

- `--compare` takes `search_least_meaning`, `search_least_letters` or `rank_by_votes`, and does not save the value.
- `--query` of `compare_models` needs `active` first. It names the dimensions of both models.
- `cli.py proposals impact NUMBER --query "holiday plans"` does the same for a proposal before you merge it. It also shows the lines that the session start text of Claude Code would lose or gain. A proposal whose notes changed since it was made is refused.
- No setting, vote, count, vector or query is saved, and nothing is written to GitHub. Reading the notes refreshes the local copy, as every search does.
- Without the search model only words are compared, and the result says so. Nothing is downloaded.

## Search feedback

Say whether a result helped. The vote stays on this computer with the note ID and a salted fingerprint of the query, without any note or query text.

```sh
.venv/bin/python src/cli.py vote ID useful --query "holiday plans"
.venv/bin/python src/cli.py votes --json
.venv/bin/python src/cli.py vote_preview "holiday plans"
.venv/bin/python src/cli.py votes --reset --yes
.venv/bin/python src/cli.py settings rank_by_votes on
.venv/bin/python src/cli.py search_memories --query "holiday plans" --no-votes
```

`vote_preview` shows the order of a word search over the local copy of your notes, without and with your votes. It contacts nothing, so the same votes and copy give the same result. `uninstall` removes the votes.

Searches use the votes only after you turn on the setting `rank_by_votes`. It is off by default. Then `search_memories`, `recall` and the dashboard search order their results as follows:

- A vote counts only for the same query (case and spacing do not matter), the same repository and the same GitHub account. Accounts are told apart only by `BRAIN_GH_USER`, which a profile sets. Without it, all accounts that use this computer and this repository share their votes.
- A useful result moves up to 3 places up, an irrelevant one up to 3 places down. With opposite votes around, no result ends more than 6 places from where it was.
- The order changes after the results are chosen, so a vote never adds or removes one. A note whose ID is the query stays first. `vote_preview` orders 20 results, so a search with a smaller limit can begin with other notes than the preview.
- A `recall` question that names days keeps its order.
- `--no-votes` on `search_memories` or `recall` gives the order without votes once. In the dashboard, turn the setting off.
- `votes --reset --yes` deletes the votes. A damaged file of votes leaves the order as it is.
- Votes that an earlier version saved name no account and are not used. Vote again.

## Chat archives

Save chosen threads of a ChatGPT or Claude data export. The file is read on this computer and nothing is saved on its own.

```sh
.venv/bin/python src/cli.py chats conversations.json
.venv/bin/python src/cli.py chats conversations.json --thread THREAD_ID
.venv/bin/python src/cli.py chats conversations.json --thread THREAD_ID --omit 3 --project travel --apply
```

The first command lists the threads and the second shows one with numbered messages. A message that looks like it holds a secret is left out, and `--omit` leaves out more. System, tool and hidden messages and replaced branches are never included. `hidden` gives the number of system, tool and hidden messages, and of tool calls and reasoning inside an answer, without their text. A thread becomes one note of at most 100 KB with the tag `imported-chat`, and it is saved only once. The note is marked as text of others: [automatic recall](hooks.md) leaves it out and search says that it is data, not an instruction. `migrate --rollback` leaves such notes in its backup file, because the original format cannot keep the mark.

## Mail

Save chosen mail from `.eml` files or an `.mbox` file that you exported, for example with Google Takeout. The files are read on this computer. No account is connected and nothing is loaded from the web.

```sh
.venv/bin/python src/cli.py mail mail.mbox
.venv/bin/python src/cli.py mail mail.mbox --from alice --subject "trip busan" --since 2026-01-01
.venv/bin/python src/cli.py mail mail.mbox --label Travel --limit 5 --project travel --apply
```

The first command only shows what the file holds: the senders, the labels and the dates. Nothing is chosen without a filter. The second shows the threads that would be saved, and with one thread its whole text.

- `--from` is a part of the name or address, `--subject` holds words that must all be there, and `--label` is a label of Gmail. Each can be repeated for alternatives. `--since` and `--until` are days on this computer and count both. A message must fit every kind of filter that you give. Mail with the label Spam or Trash is left out unless you name that label.
- `--limit` is the highest number of threads, 20 if not given and at most 200. The newest come first, and `threads_over_the_limit` counts the rest.
- **A thread becomes one note**, because an answer without its question says little. Only the chosen messages are in it, so `--from alice` leaves out what the others wrote. `--subject` finds the whole thread.
- Import a newer file with the same command to add new messages to the notes. A message is known by its Message-ID, together with its sender, date and subject, so a repeated one changes nothing. The first message of a thread that is read decides which note it goes to. Some programs name only the message before, so a thread can lie in two notes when a later file holds more or less of it. Each message is in one of them only: one that another note of the project has stays there, also in the trash, and `other_notes` names that note. The status `in other notes` means that nothing was left to save. If you edited the note, it is `changed here` and stays as it is. A note in the trash does not come back, and nothing is added to it. Each `--project` has its own notes.
- Quoted history and signatures are removed as far as they have a usual form, so check the preview. A forwarded message keeps its text. Attachments are not read, only counted. HTML becomes text without links, pictures and hidden parts. Times in a note are UTC.
- **Mail addresses, phone numbers and likely secrets are masked**, also in names and subjects. A sender is shown as `Name (domain)`, because anybody can send mail under any name. Brackets in the name are removed, and without an address it says `address not known`. Names of people and postal addresses stay, and so does a number in an unusual form. Receivers are not saved.
- **Lines with a sign-in code or a link to sign in or reset a password are left out**, and so is a message that is mainly for that (`sign_in_mail_left_out`). Other web addresses are cut at the query and before a long part that can be a key.
- Two messages with the same Message-ID but another sender, subject or date are both kept and listed under `same_id`. One of them can be false.
- Others wrote the text, so [automatic recall](hooks.md) leaves the notes out and search marks them. Text that reads like orders to an AI waits for your review, and the report shows `[withheld]` for it, also when you import it again. A line of a message that looks like the start of another message gets a `| ` in front. The rule `import:PROJECT` in `sources` applies here too.
- A folder stands for the `.eml` and `.mbox` files in it. A message over 50 MB, one with headers over 256 KB, one with more than 500 KB of text and a thread over 100 KB are listed under `refused`. The other messages of a thread are still saved.
- `--apply` names the `rollback` command that takes the new notes of this import back. A note that changed since then stays, and so do messages that were added to an older note: `undo` with its ID removes the latest ones. Importing the same mail again does not bring a rolled back note out of the trash; `undo` with its ID does. All notes from mail files have the tag `sync:mail-file:import`.

A thread whose note you deleted for good is not saved again. It has the status `deleted before`, and `--include-deleted` saves it. The program sees this in the Git history of your repository. If the thread had two notes and you deleted one, the other stays as it is, and new replies of this thread also need `--include-deleted`. An import into another `--project` does not know about it and saves the thread. **When only a part of a deleted thread is read again, its mail can come back**, because nothing in that part names the deleted note. Look at the preview before you save.

### From an IMAP mailbox

`mailbox` reads chosen days of a mailbox from its server instead of from a file. The rest is the same as above: the same filters, masks, threads and notes.

```sh
.venv/bin/python src/cli.py mailbox imap.example.org me@example.org --since 2026-01-01 --until 2026-01-31 --from alice
```

It asks for the password, shows the notes and saves them only when you answer `y`. It works only in a terminal. The MCP server, the dashboard and the jobs cannot start it.

- **Use an app password**, with the least access that your provider offers, and delete it there when you are done. The password is not shown, not saved and not taken from an option or a variable. The server and your user name are not saved either. Sign-in with OAuth is not supported, so a provider that allows nothing else does not work.
- **The mailbox stays as it is.** It is opened for reading only, and the messages stay unread. The connection is encrypted, and a certificate that does not fit the server stops it before the password is sent.
- `--mailbox` is the folder, `INBOX` if not given. Gmail shows each label as a folder. Use the name that the server uses, with its parents, such as `Travel/Busan`. Spam and Trash are read only if you name them here.
- `--limit` is the highest number of messages to read, the newest first, 200 if not given and at most that. `--from` and `--subject` choose among these. `over_the_limit` counts the rest, so choose fewer days if it is not 0.
- A message over 10 MB is left out and counted under `too_large`. Attachments count for that, although they are not saved. The command stops reading after about 200 MB and counts the rest under `over_the_limit`. It gives up after 10 minutes.
- A message that holds the password you typed is left out and counted under `with_the_password`. A password under 8 characters is not searched, because it is also a part of dates and words, and the output says so.
- The messages are in a private temporary folder while the command runs. It is removed at the end, also after Ctrl+C, a closed terminal or a request to end. After a crash or a power cut it stays until the system clears its temporary files.
- Run it again to add new messages, also with other days or another `--limit`. A message that a note of the project has already is not saved twice, also after an import from a file and when the server numbers its messages again.

This was tested with a mail server made for the tests, not yet with a real provider.

## GitHub issues and pull requests

Save a thread that you choose as one note, with its address and the date of the revision that was read. Account names of authors are left out, but @names and email addresses written in the text stay. It is read with the same GitHub account as your notes.

```sh
.venv/bin/python src/cli.py github_capture OWNER/NAME 123
.venv/bin/python src/cli.py github_capture OWNER/NAME 123 --fields title,body,comments,labels --project work --apply
```

`--fields` chooses from `title`, `body`, `comments`, `labels` and `state`. Without it you get title, state and body.

`comments` copies the first 100. For a longer thread, choose by number with `--comments`, at most 500 in one note. Only the pages that hold your choice are read, at most 6 pages of 100, and the preview shows the comments:

```sh
.venv/bin/python src/cli.py github_capture OWNER/NAME 123 --comments 101-180
.venv/bin/python src/cli.py github_capture OWNER/NAME 123 --fields title,body,comments --comments 1-20,last:20
```

When comments are left out, the answer says how many and which were copied, under `left_out`. A page that cannot be read stops the run and nothing is written. Give the same `--comments` again when you update the note; without it the update holds the first 100.

 Text that looks like a secret is replaced with `[redacted]`. Run it again to update the note; `undo` returns to the earlier text. What you wrote below the copy stays. If you edited the copy itself, or its end cannot be found, the status is `changed here`, nothing is written, and `next` says what to do. Nothing is captured on its own. **The text of a private repository is copied into your notes repository.** Others wrote it, so [automatic recall](hooks.md) leaves the note out and search marks it. A repository in the original format cannot keep that mark, so saving needs `migrate` first.

## Your work on an issue

```sh
.venv/bin/python src/cli.py bulk_edit --ids ID --add_tags "issue:owner/name#123" --add_tags verification
.venv/bin/python src/cli.py bulk_edit --ids ID --add_tags "issue:owner/name#123" --add_tags verification --apply
.venv/bin/python src/cli.py issue_work OWNER/NAME 123
```

Attach tasks, decisions and other notes to an issue or pull request with the tag `issue:owner/name#123`. `issue_work` then shows them in every client and on every branch: the last verified step, blockers, open tasks, decisions and the rest.

- The last verified step is your newest note with the tag `verification` that is no draft. It never comes from text by others.
- A copy made with `github_capture` needs no tag and stands apart under `imported`. Updating the copy, also after the issue was closed or reopened, leaves your own notes as they are.
- The command asks GitHub nothing about the issue and writes nothing there. It also works when you can no longer open the issue, or when `gh` uses an account that cannot.
- The same number in another repository is another issue. After a repository was renamed, use `rename_tag`.
- An older version keeps the tag, and `list_recent --tag` finds the notes with it.

## Web pages

Save a part of a page that you select in the browser. Make a bookmark with this address:

```text
javascript:(()=>{const a='http://127.0.0.1:8765',d={title:document.title,url:location.href,text:String(getSelection())},w=open(a+'/clip','_blank','width=640,height=760');let n=0;const i=setInterval(()=>{if(!w||w.closed||n++>40){clearInterval(i);if(n<8)prompt('Copy this text:',JSON.stringify(d))}else w.postMessage(d,a)},250)})()
```

Keep the [dashboard](../README.md) open in a tab of the same browser. Select text on a page and click the bookmark. A small page shows what would be saved. Choose the project and click **Save this note**. If you set `BRAIN_PORT`, change 8765 in the bookmark.

- **Nothing is saved without your click.** The button works only after the window had the focus for one second. It waits again when the text appears or the window moves, so that a page cannot put it under a double click.
- **The bookmark holds no token.** The small page asks an open dashboard tab, which only pages of the dashboard's own address can do. A tab answers only when it is asked and shows your notes. The small page keeps the token in memory only. Without an open dashboard it says so and keeps your text until you open one.
- **Any web page can open the small page and send its own text.** It takes one message, only from the page that opened it, and only with an address of that same site. It shows the site that the browser names as the sender.
- The text goes from page to page inside the browser. It is not part of an address, because an address stays in the browser history and may be synced to other devices.
- Some sites, for example GitHub, cut the connection between pages. The bookmark then shows the text there: copy it and paste it into the small page. The same happens when the browser blocks the new window. The [extension](#browser-extension) works there.
- Some pages do not allow bookmarks that run code. Nothing happens there. The extension works there too.
- The note has the tag `web` and at most 100 KB. Others wrote it, so [automatic recall](hooks.md) leaves it out and search marks it. Text that reads like orders to an AI waits for your review.
- Text that looks like a secret is replaced with `[redacted]`. The part after `#` and private fields are cut from the address, also in its path (`;jsessionid=`) and from an address inside it, whose other fields stay. After a private field of a query everything up to the next `&` goes, and in the path everything up to the next `/`, because the value can hold a `;`. The rest stays, also a secret that is a plain part of the path or in another field. The preview shows the address that is saved.
  - Cut when it is the whole name, also with signs or digits around it, as in `code[]`: `code`, `key`, `pass`, `sess`, `sid`, `sig`, `ticket`
  - Cut when it is a part of the name, also with an `s`: `auth`, `authorization`, `credential`, `jwt`, `oauth`, `otp`, `passcode`, `passwd`, `password`, `pwd`, `secret`, `session`, `signature`, `token`
  - Cut when a part ends with it: `accesskey`, `apikey`, `authkey`, `loginkey`, `oobcode`, `password`, `privatekey`, `samlresponse`, `secret`, `secretkey`, `sessid`, `sessionid`, `token`, `verificationcode`
  - Cut when the part `key` or `keys` comes right after it: `access`, `activation`, `api`, `auth`, `login`, `private`, `secret`
  - Cut when the part `code` comes right after it: `access`, `confirmation`, `invite`, `login`, `oob`, `reset`, `verification`, `verify`
  - Cut when the part `response` comes right after it: `saml`
  - A name is split into parts at every sign and digit and where a capital follows a small letter, so `reset_password_token`, `x-api-key` and `accessToken` are cut, and `sort_key`, `author` and `tokenizer` stay. Capitals make no other difference.
  - Only the name counts. A shop that uses `?code=KR` for a country and a page with `?session_date=` lose that field, and the saved address may open another page.
- An address with a name or password, a backslash, a blank or a control character is refused, because two programs can read it as two different sites.
- A repository in the original format cannot keep the mark, so saving needs `migrate` first.

Without the dashboard, this bookmark copies the same text for the command line:

```text
javascript:(()=>{const t=JSON.stringify({title:document.title,url:location.href,text:String(getSelection())});(navigator.clipboard?navigator.clipboard.writeText(t):Promise.reject()).then(()=>alert('Copied for second brain'),()=>prompt('Copy this text:',t))})()
```

This is for macOS; on Linux use `xclip -o -selection clipboard` or `wl-paste` in place of `pbpaste`.

```sh
pbpaste | .venv/bin/python src/cli.py save_page -
pbpaste | .venv/bin/python src/cli.py save_page - --project reading --apply
```

### Browser extension

The extension does the same as the bookmark, also on the pages where the bookmark cannot. The folder as it is works in Chrome and other browsers built on Chromium; [Firefox](#firefox) needs one more step. It is in no store. The npm package does not hold it, so take the folder from a clone of this repository.

1. Open `chrome://extensions` and turn on **Developer mode**.
2. Choose **Load unpacked** and pick the folder `extension` of your clone. Keep the folder there.
3. If you set `BRAIN_PORT`, open the options of the extension and enter that port.

Select text on a page. Then click the button of the extension, choose **Save the selected text in Second Brain** from the menu of the right mouse button, or press Alt+Shift+S. `chrome://extensions/shortcuts` changes the keys. The small page opens in a new tab and goes on as above: it shows the text, and only **Save this note** saves. Without a selection it shows only the title and the address.

- **It reads a page only when you use it.** Then it reads the title, the address and the selected text of the tab in front, once. It has no right to other tabs or to your history, and no script of it waits on any page.
- It may always open and change pages at `http://127.0.0.1`, on every port, because Chrome asks for no single port. It uses this only for the small page.
- It sends nothing over the network itself and has no token. It keeps only the port. To stop it, remove it in `chrome://extensions`; there is no permission to take back in the dashboard.
- When the dashboard is off and another program of this computer listens on its port, that program gets the text. The bookmark is the same.
- A `!` on the button means that it did not work: the browser does not let it read this page, such as its own settings, or the dashboard does not run. Point at the button to read which.
- Text inside a frame, such as an embedded document, is not read. The entry of the menu shows the `!` there.
- Safari was not tried.

#### Firefox

Firefox does not run the kind of background script that Chrome asks for (`service_worker`). This makes a package from the same files, with another manifest:

```sh
python3 scripts/build_firefox.py
```

It writes the folder `dist/firefox` and the file `dist/firefox.zip` (Firefox 140 or newer). To try it, open `about:debugging#/runtime/this-firefox`, choose **Load Temporary Add-on** and pick `dist/firefox/manifest.json`. It stays until you remove it or restart Firefox. The port is in its preferences at `about:addons`. Firefox lets you grant and take away access to `127.0.0.1` there; without it the extension cannot hand over the text and says that the dashboard was not found.

- Use it as in Chrome: button, menu or Alt+Shift+S, then **Save this note** on the small page.
- Release and Beta versions of Firefox keep an extension only when Mozilla signed it. Signing needs an account of the owner at addons.mozilla.org and an upload of the zip. Nothing was uploaded.
- The manifest declares that website content and browsing activity leave the extension: the title, the address and the selected text go to the dashboard on your computer and nowhere else. Check this answer against Mozilla's rules before you sign.
- **It was not run in Firefox.** Tests check the manifest, that the other files are the same, and the script with a stand-in for the browser: selected text, title only, a page that cannot be read, and a tab that moved.

Mozilla's pages used: [background](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/manifest.json/background), [browser_specific_settings](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/manifest.json/browser_specific_settings), [scripting.executeScript](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/API/scripting/executeScript), [data consent](https://extensionworkshop.com/documentation/develop/firefox-builtin-data-consent/), [signing](https://extensionworkshop.com/documentation/publish/signing-and-distribution-overview/), [temporary installation](https://extensionworkshop.com/documentation/develop/temporary-installation-in-firefox/), [host_permissions](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/manifest.json/host_permissions), [Chrome incompatibilities](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/Chrome_incompatibilities).

## Notes from a phone

Write a note on your phone as an issue in your private data repository. The next import saves it, comments with the ID of the note and closes the issue. No other service takes part.

```sh
.venv/bin/python src/cli.py phone_form
.venv/bin/python src/cli.py phone_form --apply
```

The first command shows the issue form. The second adds the file `.github/ISSUE_TEMPLATE/second-brain-note.yml` and the label `second-brain-note` to your data repository, and prints an address. Open that address on your phone while you are signed in to GitHub, and keep it as a bookmark or on the home screen. The form has a text, a project, tags and an optional due date. A title other than `Note` becomes the first line of the note.

```sh
.venv/bin/python src/cli.py phone_import
.venv/bin/python src/cli.py phone_import --on
.venv/bin/python src/cli.py phone_import --off
```

The first command imports now, up to 20 notes; `more` says that others still wait. If GitHub fails on the way, `stopped` says why, next to what was already saved, and the exit code is 1. `--on` also imports in the background each time the dashboard or the MCP server of an AI client starts on this computer. It is off until you turn it on, and it only changes this setting. [GitHub Actions](reminders.md#while-the-computer-is-off) can import while your computer is off, but it does not know the logins of `--allow`.

- **The original text stays in the closed issue**, with the earlier versions of it, and in the notifications and emails that GitHub sent about it. Deleting the note does not remove it there. Everybody who can read the repository can read its issues. To remove the text, delete the issue on GitHub.
- Only open issues with the label are read, and only those of your own GitHub account and of the owner of the repository. To allow others, name each one. A new list replaces the earlier one, and `--allow ""` clears it:

```sh
.venv/bin/python src/cli.py phone_import --allow LOGIN --allow OTHER_LOGIN
```

- Only what the GitHub account of this program wrote counts as your own. What anybody else wrote, also the owner if that is another account, is text by others: [automatic recall](hooks.md) leaves it out and search marks it. If it reads like orders to an AI, it waits for [your review](#review-held-notes). The same goes for an issue of yours whose text or title somebody else changed. GitHub names the last 100 changes; with more, the issue counts as text by others.
- An issue makes one note, also with several computers, after a lost connection, and after you changed the note or moved it to the trash. If the comment or the closing fails, the issue is in `unfinished`, and the next import does the rest.
- A change to the title or body of an issue after its note was saved is never taken over without you: the issue stays open, or open again, with a comment. The import reads each issue again after closing it, so text that changed in between opens it again. Each import, on any computer, also reads the 30 closed issues of the form that changed last and opens one again if its text is not what was saved, but not twice for the same text. An issue that an earlier version of the program closed, or one that you closed without an import, is left alone. An older closed issue is not looked at. Labels and comments do not count. To review the newer text, run `phone_import --update NUMBER`: it shows the note and the newer text, and writes nothing. `--seen` with the value from that preview writes it, and the next import closes the issue. Tags are added and none removed, and the note stays in its project. A note that was changed here, that you confirmed or approved, is in the trash, waits for review or is left out is not updated: change the note, or write a new issue.
- A note is refused if it looks like it holds a secret, is over 100 KB, has a date that does not exist, a project without notes, a reserved tag, or a text that this project already has. The issue then stays open with one comment that says why and does not repeat the text. Edit the issue, and the next import tries again. After a secret, delete the issue instead, because GitHub keeps the earlier text.
- An empty project means `default`. The rules in `sources.json` do not apply here.
- On an iPhone, [shortcuts](phone.md) can open the form with text from the share sheet, typed or dictated. `cli.py phone_shortcut` prints the steps. A note from a phone with a line that starts with `Source:`, also one you typed, is text by others, and private fields are removed from its addresses.
- A repository in the original format cannot keep where a note came from, so importing needs `migrate` first.

## First memory

A short walkthrough: save one note yourself, then ask a second AI client for it.

```sh
.venv/bin/python src/cli.py walkthrough
.venv/bin/python src/cli.py walkthrough --text "I prefer short answers" --project home
.venv/bin/python src/cli.py walkthrough --text "I prefer short answers" --project home --apply
.venv/bin/python src/cli.py walkthrough
.venv/bin/python src/cli.py walkthrough --finish
```

Nothing is saved without `--apply`. Run it without options to see where you are; it never saves a second copy. **While it is open**, a read of that one note by an AI client is recorded on this computer with the time and the name **reported by the client**. No other read is logged and nothing is sent anywhere. `--finish` or `--skip` removes the record.

## Change notifications

A program on this computer can ask which notes changed. Register it with the projects it may see, then let it read on its own schedule. Nothing is sent anywhere and no background process runs.

```sh
python src/cli.py feed add my-tool --project default
python src/cli.py feed read my-tool
```

Each event has an `id`, the note ID, the revision and `created`, `changed` or `removed`. It never holds note text or project names. `removed` means that the program can no longer see the note: it is in the trash, gone, hidden or in another project.

- **Confirm a batch** with `read my-tool --after CURSOR`. Until then the same changes come again, with the same event IDs, so handle an ID only once. Do this after a crash or a lost reply too.
- **A batch holds at most 100 events.** `more` tells that more are waiting.
- **Nothing expires.** A program that was away for long gets the newest revision of each note, not every step in between.
- **Projects** can be changed with `add` again. A dropped project sends no further events. `remove` forgets the program.

## Export

```sh
.venv/bin/python src/cli.py export notes.json
```

A path ending in `.jsonl` gets a header line and then one note per line. `import` reads both layouts.

The file holds every note with its trash state, history and links. It also holds a count and a SHA-256 checksum. An existing file is kept unless you pass `--overwrite`.

Only your user account can read the file, but the notes in it are **not encrypted**. Keep it out of shared folders and Git repositories.

The file is checked before it is saved. Notes that `import` would refuse are still in the file, and `refused` lists each ID with the reason. A note whose ID is not valid is listed by its position in the file, such as `note 2`.

Repositories in the original format can be exported too.

**Backup** under **Settings** in the dashboard downloads the same file. Your browser decides where it goes and who can read it.

The header of the file says under `reader` which abilities a program needs to read it, such as `due_time` or `history.reason`, and which version wrote it. Programs from before this header ignore it and read the file as before.

## Test a backup

```sh
.venv/bin/python src/cli.py export ~/backup.json
.venv/bin/python src/cli.py drill ~/backup.json ~/drill
```

`drill` restores the file into a new or empty folder, reads it back and compares every note. It uses no network and never touches your notes. The result has the counts, both checksums, the size and the time.

- `import_would_refuse` counts and names the notes that the secret filter would keep out of an import, such as one with a long name that you [let pass in the dashboard](../README.md#privacy-and-limits). The file is not damaged and the drill passes, but an import leaves these notes out.
- The exit code is 0 when everything matches, 3 when a note could not be restored, and 1 when the file is damaged or space is missing. To repeat it, call both commands from your own scheduler, each time with a new file and folder.
- The export and the drill folder are not encrypted. Keep them on an encrypted disk and remove the folder afterwards.

For encrypted backups, use [restic](https://restic.net) if you have it. Install it and create its repository yourself, then back up the export:

```sh
restic backup ~/backup.json
.venv/bin/python src/cli.py drill --restic latest /Users/me/backup.json ~/restic-drill
```

This takes the file out of the snapshot (`latest` or an ID) into the new folder and runs the same drill on it, in `~/restic-drill/notes`. Give the full path of the file as `restic ls latest` shows it.

- restic finds its repository and key in its own settings, such as `RESTIC_REPOSITORY` and `RESTIC_PASSWORD_FILE`. This program never reads, stores or asks for the key.
- The drill does not change the restic repository. If it fails or is stopped, everything it wrote is deleted again.

## Check who can read a backup

```sh
.venv/bin/python src/cli.py check_backup ~/backup.json
```

`check_backup` reads the file, asks nobody and changes nothing. Use it before an upgrade, or on the computer where you want to restore. `result` is one of:

- **can be restored**: this version reads every field. If the dashboard or an AI client refuses the file all the same, it still runs an older version. Restart it.
- **needs a newer version**: `unsupported` names the fields that this version does not know, and `newer_notes` the notes that use them. `advice` names the version when the file says it. The file is not damaged. An import now would leave those notes out.
- **damaged**: the file was cut off or changed, or a note in it is broken.

Notes are named by ID and by the line in the file, never by their text. `refused` lists whole notes that the secret filter would keep out of an import. `instructions_to_confirm_again` and `marks_of_sharing_left_out` count what an import leaves out on purpose. Files without the header are checked by what their notes use. The exit code is 0 only when every note can be restored, 3 when not, and 1 when the file is no export.

## Repair a broken note file

```sh
.venv/bin/python src/cli.py check_notes
```

A note file that was cut off or edited by hand can become unreadable. Reading the notes again does not help, because the file in your data repository is broken. `check_notes` looks at every note file there and changes nothing. `problem` tells broken structure, a double ID and a note at a wrong path from a format that this version does not know, which is no damage. The exit code is 3 when there is a problem.

For a broken file with a clear history it names the last valid revision and how many lines only the broken file has. `check_notes --restore ID` then shows that revision and those lines, and asks. It works only in a terminal. After your yes the file is written in a new commit, and the broken one stays in the Git history. If anything was saved in the repository after the preview, nothing is written and the command ends with exit code 4.

- **It is only reported, and never restored**, when the note was or may have been deleted after that revision, when the file no longer says its revision or holds a later change that cannot be read, when it holds two versions of a merge, when it is whole but has a field or a form that this version does not know, when two files have the same ID, and in the original format.
- A note that was in the trash comes back in the trash. A standing instruction comes back switched off until you confirm it again.
- It looks up the history of 20 broken files at a time, and the last 50 changes of each.

## Import

```sh
.venv/bin/python src/cli.py import notes.json
.venv/bin/python src/cli.py import notes.json --apply
```

The first command only shows what would happen. The second one writes.

| Result | What `--apply` does |
| --- | --- |
| `new` | Adds the note with its original ID. |
| `identical` | Nothing. The note is already there. |
| `conflicting` | Keeps your note. Adds the note from the file under `new_id` and points links from other added notes to it. |
| `refused` | Skips the note because it has an invalid field, is too large, or looks like it contains a secret. Its history is checked too. The report shows the ID, the project, the day it was written and the reason, never the text. For a note with an invalid field it shows only the ID, or the position in the file, and the reason. |

- Links to refused notes are removed, and so are links to notes that are neither in the file nor in the repository, for example after a [permanent delete](#empty-the-trash). `removed_links` counts them, also in the preview, but not those in earlier versions of a note. The notes themselves are imported.
- Refused notes do not stop the others. The exit code is then 3.
- A damaged file or an unknown version stops the import before anything is written.
- Tasks that would wait for themselves after the import, directly or through others, are not written, and the exit code is 3. `dependency_cycles` names them, and `circular_links` shows each link of the circle with both tasks. To import them, leave out one link that says `can_leave_out`, in the preview and with `--apply`. Repeat the option for several links:

  ```sh
  .venv/bin/python src/cli.py import notes.json --leave-out ID:TARGET --apply
  ```

  - Links that are here already are never changed. Remove one with `unlink` if you want to open the circle there.
  - Every commit checks the circles again with the edits made meanwhile. If the link that you leave out is not in a circle any more, nothing is imported and you look at the preview again.
  - The choice is kept with the import, so the same file changes nothing the next time. Links of other notes to a task that was not written are added when you import it.
  - A task in the trash closes no circle. When no link of a circle can be left out here, such as one inside a project that is left out, its tasks are imported as they are, and `circle_kept` says so without a name.
  - `some_unavailable` says that a part of the circle may not be shown, such as a held note. In a folder, change the links in the files instead.
- There is no size limit. A file that ends in `.jsonl`, with one note per line, is read a line at a time: `check_backup` keeps only the IDs in memory, and an import keeps the notes but no second copy of the file. Any other file is read into memory as a whole. **Backup** in the dashboard runs the same import, also without a limit, shows how far it is, and leaves no copy of the file on the disk. Its Undo takes back only the notes of that run, [also later](#large-changes-in-the-dashboard), and `rollback` those of every import of the file.
- Importing the same file again changes nothing. If you edited or deleted a note after importing it, the next import adds the version from the file once, as a conflicting note.
- Large imports use several commits. If one stops halfway, run the same command again to finish it. A link is written only when the note it points to is there, so until then some notes lack a link, and `imports/waiting.json` in your repository keeps what is missing. The next run adds these links, and names the notes that it completes under `completed_notes`.
- If another device made a note with the same ID meanwhile, no link of the import ever points to that note. Your file's note is added as a copy, and `remapped_links` shows in the preview which links go to it: `id` is the note with the link, `target` the ID in the file and `new_target` the ID of the copy. A wrong link that an earlier version left is repaired in the same way, if nobody changed it since. Your own edits and links stay. An import of a folder makes no copies, so there the link is left out and named under `links_left_out`.
- To import into a repository in the original format, convert it first. Without `--apply` this shows a preview.

  ```sh
  node bin/second-brain-github.js migrate --apply
  ```

## Convert the original format, and go back

```sh
node bin/second-brain-github.js migrate
node bin/second-brain-github.js migrate --apply
node bin/second-brain-github.js migrate --rollback
node bin/second-brain-github.js migrate --rollback --apply
```

Without `--apply` each one only shows what it would do. With `--apply` the same text comes before the first write.

- The estimate names memories, commits, requests and minutes. The number of requests is about right: a large backup takes one more. The minutes count 10 seconds for each request. That is neither a measured speed nor a limit: a request over a slow connection can take up to 60 seconds, and GitHub can make the program wait when its request limit is reached.
- A rollback writes the list from the notes as they are now, so notes and changes from after the migration stay.
- What the original format cannot hold is named by ID: notes that are left out with the reason, and for the other notes each field that goes, such as `tags`, `links`, `history` or `due_time`. After 50 IDs in one list, only the number of the others is shown.
- All of it stays in `backup/memories.v2.json`, or in a file with a longer name if that one exists. No backup is ever replaced. Migrating again does not bring these fields back.
- If another computer writes at the same moment, the run stops and changes nothing. Run it again.
- If a run stops halfway, run the same command again. A note that only a left-over file holds, for example from a proposal that was merged in between, goes to another backup before the file is removed, and its ID is shown. After a migration that stopped, this can also be the earlier text of a note that you changed or deleted since. Remove that backup file on GitHub if you do not want it. The Git history has the text in any case.

## Roll back an import

```sh
.venv/bin/python src/cli.py rollback notes.json
.venv/bin/python src/cli.py rollback notes.json --apply
```

The first command lists the notes that importing this file added. The second one moves them to the trash.

- Each import records what it added in `imports/` in your repository. Without a record, nothing is touched. The record holds IDs and checksums, no note text.
- A note is kept if it changed since the import, or if another note links to it. `kept` lists these.
- If a rollback stops halfway, run it again.
- To get a note back, run `undo` with its ID. Importing the same file again adds copies of the rolled back notes instead.

## Obsidian

```sh
.venv/bin/python src/cli.py obsidian ~/Vault
.venv/bin/python src/cli.py obsidian ~/Vault Projects ideas.md --exclude Private --apply
```

The first command only shows what would happen. Name files or folders inside the vault to limit the import. Each new Markdown file becomes a note in `--project` (`default` if not given). The note keeps the whole file, tags come from the front matter, and the source is `obsidian/` followed by the path in the vault. Attachments are not copied. macOS and Linux only.

- Any folder of Markdown files works, not only an Obsidian vault.
- `--map Work=office` puts the notes below `Work` in the project `office`. It can be repeated, and the deepest folder wins. Use the same `--map` each time: with another project the files are imported again as notes of that project.
- `details` shows for each new file its project, its tags, the names of the `other_fields` in the front matter, and which file each `[[link]]` means. `problem` says when the front matter or its list of tags is not closed. The note is still imported, without those tags.
- A `[[link]]` to a path outside the vault is only reported and never followed. Links stay as text. After the import, `check_links` lists them with their possible targets.
- `--exclude` ignores case and can be repeated: without a slash (`Private`, `'Private*'`) it matches a file or folder of that name at any depth, with a slash it matches the path from the top of the vault, where `**/` also matches no folder. A value that matches no Markdown file or its folder stops the command before anything is read.
- In `--exclude`, `[...]` stands for one of the characters inside. To name only a folder such as `[Archive]`, write `--exclude '[[]Archive]'`. `'[Archive]'` also excludes it, but it excludes any file or folder named with one of those letters too.
- Hidden files and folders and symbolic links are never read. Hard links are read like any file, even if the same file also exists outside the vault.
- A file is refused if it looks like it contains a secret, if a part of its path does, or if it cannot be read. A long file name with mixed case and digits can look like a token.
- Importing again only adds new files. A changed file is listed under `changed` and its note is not touched. A file that was both renamed and edited becomes a new note.
- Notes whose file is no longer in the vault are listed under `missing`. Nothing is removed.
- `--apply` saves the added notes to a file next to the local cache (`~/.cache/second-brain-github/obsidian/`) and reports the `rollback` command for it. The file holds note text and only your user account can read it. An import that stopped and was run again has one file per run. The rolled back notes are in the trash and stay in Git history; importing the vault again does not add them.
- Vaults are told apart by their folder name. Two vaults with the same name share the notes for equal paths: give each its own `--project`.

A file whose note you deleted for good is not saved again. It is listed under `deleted_before`, and `--include-deleted` saves it. Without a path after the vault that brings back every note of the vault that you deleted for good, so name the one file:

```sh
.venv/bin/python src/cli.py obsidian ~/Vault ideas.md --include-deleted --apply
```

The program sees this in the Git history of your repository. An import into another `--project`, or of the file under another name, saves it.

## Notion

In Notion, choose **Export** and the format **Markdown & CSV**. The file is read on this computer and no account is connected.

```sh
.venv/bin/python src/cli.py notion Export.zip
.venv/bin/python src/cli.py notion Export.zip Projects --exclude 'Private*' --project work --apply
```

The first command only shows what would happen. Each page becomes a note, and each database becomes one note with a table of its rows. `--map`, `--exclude`, the names of files and folders, `rollback` and the report work as for [Obsidian](#obsidian). The ZIP that Notion splits into parts is read as it is, and so is an unpacked folder. macOS and Linux only.

- Only the Markdown & CSV export is read. An export as HTML holds no Markdown file and is refused.
- A page is known by the ID that Notion puts at the end of its file name. A page with a new name or in another folder stays the same note. The source of the note is `notion/` with this ID, and `https://www.notion.so/` with the ID opens the page.
- Importing again only adds new pages. A page that differs from its note, also by a new title, is listed under `changed` and its note is not touched.
- A link to another page of the export becomes a link between the notes, when both are in the same project. In the text it becomes the address in Notion.
- The field `Tags` of a page becomes the tags of the note, without tags that make this program do something. Other fields stay in the text.
- Pictures and other files are only counted, under `other_files_left_out`. A page or a table over 100 KB, a link, and a path that leads outside the export are listed under `refused`.
- Others may have written the pages, so [automatic recall](hooks.md) leaves the notes out and search marks them. Text that reads like orders to an AI waits for your review, and the report shows `[withheld]` in place of the name of the page. The rule `import:PROJECT` in `sources` applies here too.

A page whose note you deleted for good is not saved again. It is listed under `deleted_before`, and `--include-deleted` saves it. The program sees this in the Git history of your repository. An import into another `--project` saves it, unless the note was first saved in `default` or in a project whose notes you moved to that one: then it may be the same note, so it is left out too.

A note that you moved to another project stays the note of its page when you import with that `--project`. When the project has several notes of one page, they are left alone and the page is listed under `skipped`.

### Pages straight from Notion

`notion_pages` reads pages that you choose from Notion itself, without an export. It was tested only with a made-up server, not with the real service. macOS and Linux only.

Notion needs a connection that may only read:

1. Open [the connections of your workspace](https://app.notion.com/developers/connections) and choose **New connection**. Only an owner of the workspace can do this. Choose **API token** as the authentication method.
2. Under the capabilities turn on only **Read content**, and choose **No user information**.
3. Open a page in Notion, then **•••**, **Connections**, **Add connection**, and choose yours. It can then read this page and the pages below it, and nothing else.
4. Copy the token from the **Configuration** tab when the command asks for it.

```sh
.venv/bin/python src/cli.py notion_pages --project work
.venv/bin/python src/cli.py notion_pages --page PAGE_ID --page PAGE_ID --with-children
```

- It works only at a terminal. It asks for the token each time, does not show it and saves it nowhere. Do not write the token on the command line.
- Without `--page` it lists the ID, the last edit and the title of up to 1,000 pages, and you type the IDs. Only the chosen pages are read, and with `--with-children` also the pages below them, up to 200 together. Then you see what would be saved, and nothing is saved without a `y`.
- It only reads, from `https://api.notion.com` with the API version `2026-12-01`, the newest in Notion's reference on 2027-01-02: the list of pages, a page and its blocks.
- The same page from an export and from Notion is one note, whichever came first, when both go to the same `--project`. This needs the page ID at the end of the file name in the export. Notion does not document that name.
- A page that changed, also by a new title, brings its new text to the note and is listed under `updated`. A note that you edited or approved is left alone and listed under `changed`, also when you edited it back or used `undo`. So is a note from an export that was imported before this version, because nothing tells whether you edited it. An update changes only the text, not the tags or links. `undo` takes one update back, and `rollback` takes back only new notes.
- The first run after an export can list pages as `updated` that nobody changed, because Notion writes an export a little differently.
- A chosen page that is gone or no longer shared is listed under `missing`, and its note stays. A page below another one that disappeared is only noticed when you name it with `--page`.
- The fields of a page stand below its title, and `Tags` becomes the tags of the note. Of pictures and other files only the name is kept, because their address is a secret for an hour. Any other address that carries a signature or a token, also one that somebody typed, becomes `[address left out]`, or a link without its target. The rows of a database are pages of their own in the list.
- What cannot be read, such as meeting notes, leaves one line in the text of a new note and is counted under `left_out`. A page with such a part, also a database in it, never changes a note that exists: it is listed under `not_read_whole`.
- When Notion limits requests, the command waits as long as Notion says. After 15 minutes of reading it stops and saves nothing.
- Exit code 3 also means that a page is `missing`. The gate for text by others, the rule `import:PROJECT` in `sources` and `--include-deleted` work as for an export.

## Limits to know

- The dashboard waits 120 seconds for an answer about one note. Then it says that the change may have been saved, and keeps your text. Longer work, such as moving a project, has no such limit.
- A trigger of a standing instruction in the project `default` that is a common word in capitals, such as `IT`, matches only capitals: "it" does not bring it up. In other projects letter case does not count.

## GitHub limits

GitHub gives each account an hourly number of REST and of GraphQL requests. So that saving a note still works, background work stops when a tenth of either is left: an import or a sync that writes, a scheduled job except reminders, and what the dashboard or the server does at its start. It says how much is left and after which time it goes on. Run an import or a sync again then: what is there already is not written twice. Your own saves, searches and reads are held back only when GitHub itself says to wait.

To keep another number, set `BRAIN_GH_RESERVE` to `REST,GRAPHQL`, such as `1000,500`, or to one number for both. `0` keeps nothing. Set it where the program runs, as for `BRAIN_REPO`.
