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
.venv/bin/python cli.py --help
.venv/bin/python cli.py remember --help
```

## Use a tool

Each MCP tool is a command with the same name and the same parameter names. Required parameters go in order. Optional ones start with `--`.

```sh
.venv/bin/python cli.py list_recent --n 5
.venv/bin/python cli.py recall "holiday plans" --project home
.venv/bin/python cli.py link SOURCE_ID TARGET_ID --type follows
.venv/bin/python cli.py update ID --tags travel --tags family
```

Repeat a list option for each value. Use `--tags ""` to remove all tags.

Pass `-` to read a value from standard input. This keeps the note out of your shell history and also works for text that starts with a dash.

```sh
.venv/bin/python cli.py remember - --project home < note.txt
```

The first `recall` waits for the search model to download after it prints keyword results. Press Ctrl+C to skip the download.

## List every note

`list_recent` stops at 100 notes. `list_page` goes through all of them, newest first.

```sh
.venv/bin/python cli.py list_page --limit 50 --json
.venv/bin/python cli.py list_page --limit 50 --cursor NEXT_CURSOR --json
```

The result has `results` and `next_cursor`. Pass `next_cursor` to `--cursor` with the same filters (`--project`, `--tag`, `--in_trash`) until it is `null`. Notes added, edited or deleted between pages do not make other notes repeat or disappear. Notes with a newer date than the last note shown are not included.

## Rename or merge a project

A project often has the name of its folder. After you rename the folder, move the old notes to the new name:

```sh
.venv/bin/python cli.py move_project "old name" "new name"
.venv/bin/python cli.py move_project "old name" "new name" --apply
```

The first command only reports the number of notes, whether the new name is already in use, and up to five titles that both projects have. If the new name is in use, the two projects are merged and equal notes are all kept.

- Notes in the trash move too. IDs, times, links, status and history stay.
- Standing instructions, project capsules and digests follow the new name.
- Up to 500 notes are written in one commit. Larger projects, and notes of more than about 950 KB together, need more commits. If one fails, run the command again to finish.

Check these yourself:

- **There is no single undo.** `undo` takes back one note at a time, and a standing instruction then has to be resumed. After a rename you can move the project back. After a merge, moving back also takes the notes that the other project already had.
- After a merge, a project can have more than 10 standing instructions, or two notes for one capsule slot. The extra instructions and that slot are then left out.
- A note in another project can be tagged `capsule:project:old name`. It is not changed. The report counts such notes as `capsule_notes_in_other_projects`.
- **Notes that the session hooks leave out stay out.** If `~/.second-brain-github/hooks.json` excludes the old project and does not list the new name, the report says so under `exclusion` and names the entry to add. `--apply` is refused until you add it, and also while that file cannot be read. The new name must be an entry of its own, because the path of a folder does not cover another folder with the same name. A name that cannot be an entry, such as `a/b`, needs the path of its folder, and the report says that other folders are not covered. The old project counts as excluded by its name, by the path of its folder, or through `projects`. An excluded folder such as `~/work` also covers the projects directly inside it. Deeper folders are not searched: the report then says so under `exclusion_limit`, and you have to check that yourself.
- **Every computer has its own `hooks.json`.** The command checks only the one it runs on. Add the new name on your other computers **before** you move the notes.
- An Obsidian note keeps the ID it got under the old name. If you import the vault again under the new name, a file that changed since comes in as a new note.
- `refused` gives any other reason why `--apply` would be refused, such as a name over 200 characters or one that looks like a secret. If a note has a capsule tag with the project name, the new name can hold up to 112 characters.
- `damaged_files_not_moved` counts note files that cannot be read. They can belong to any project, and they are not changed.
- `hooks.json` itself is never changed. Update its `projects` if it gives a folder the old name.

Composed and decomposed spellings of one name, as macOS gives them for Korean or accented folders, are the same project without a move.

## Confirm a permanent delete

`delete_memory` normally moves a note to the trash. Repositories in the original format have no trash, so there it needs `--yes`.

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

Standard error can also hold progress and model download messages, even when the command succeeds. `export`, `import`, `rollback` and `obsidian` report progress only when standard error is a terminal.

| Exit code | Meaning |
| --- | --- |
| 0 | The command finished. |
| 1 | The command failed. The message says why. |
| 2 | The command or its options are wrong, or `--yes` is missing. |
| 3 | `export`, `import` or `obsidian` finished, but some notes or files are refused. They are listed under `refused`. |
| 4 | The repository kept changing during the write. Run the command again. |
| 130 | You pressed Ctrl+C. |

## Activity log

Every write leaves one row on this computer: the time, the program (`brain`, `cli`, `dashboard`, `hook` or `http_api`), the operation, the note IDs and the result. It holds no note text, query, project, repository or account name. Rows older than 90 days, and all but the newest 2,000, are dropped, and `uninstall` removes the log.

```sh
.venv/bin/python cli.py activity
.venv/bin/python cli.py activity --result denied --since 2026-01-31
.venv/bin/python cli.py activity --redact --json
.venv/bin/python cli.py activity --keep_days 7
```

`--redact` replaces the note IDs with their number, for sharing. `--keep_days 0` deletes the log. Writes that fail before GitHub is asked, such as a repository mismatch in the dashboard, have no row.

## Privacy scan

Look through the current files of your data repository for likely secrets, card and resident numbers, email addresses and phone numbers. It only reads, sends nothing anywhere else and prints places and kinds, never values.

```sh
.venv/bin/python cli.py privacy_scan
```

Change or revoke an exposed secret first, then edit or delete the note. **Git history keeps every earlier version**, also of deleted notes, and so do clones. The scan does not read history. The patterns miss names and addresses and can flag harmless text.

## Model without a network

The search model is about 530 MB. To use it on a computer without a network connection, make a bundle where the model already is, carry the folder over and import it there.

```sh
.venv/bin/python cli.py model_export model-bundle
.venv/bin/python cli.py model_check model-bundle
.venv/bin/python cli.py model_import model-bundle
```

`model-bundle/manifest.json` names the model, its revision and the SHA-256 of each file. Check and import compare the files with the hashes of this version and say what is wrong. The Python packages must already be installed.

## Compare search models

Before you think about another model, run it beside the active one. A model is a folder with `config.json`, `tokenizer.json` and `model.safetensors` that [Model2Vec](https://github.com/MinishLab/model2vec) can load. Nothing is downloaded.

```sh
.venv/bin/python cli.py compare_models active OTHER_MODEL_FOLDER
```

It ranks eight made-up sentences for eight English and Korean questions with each model and shows the dimensions, the license that the model card states, the ranks and the time. Your notes, the search and the active model stay as they are, also when you press Ctrl+C. It does not switch models.

## Search feedback

Say whether a result helped. The vote stays on this computer with the note ID and a salted fingerprint of the query, without any note or query text.

```sh
.venv/bin/python cli.py vote ID useful --query "holiday plans"
.venv/bin/python cli.py votes --json
.venv/bin/python cli.py vote_preview "holiday plans"
.venv/bin/python cli.py votes --reset
```

`vote_preview` shows the order of `recall` now and the order with your votes. **Search does not use the votes.** `uninstall` removes them.

## Chat archives

Save chosen threads of a ChatGPT or Claude data export. The file is read on this computer and nothing is saved on its own.

```sh
.venv/bin/python cli.py chats conversations.json
.venv/bin/python cli.py chats conversations.json --thread THREAD_ID
.venv/bin/python cli.py chats conversations.json --thread THREAD_ID --omit 3 --project travel --apply
```

The first command lists the threads and the second shows one with numbered messages. A message that looks like it holds a secret is left out, and `--omit` leaves out more. System and tool messages and replaced branches are never included. A thread becomes one note of at most 100 KB with the tag `imported-chat`, and it is saved only once.

## GitHub issues and pull requests

Save a thread that you choose as one note, with its address and the date of the revision that was read. It is read with the same GitHub account as your notes.

```sh
.venv/bin/python cli.py github_capture OWNER/NAME 123
.venv/bin/python cli.py github_capture OWNER/NAME 123 --comments --project work --apply
```

Title, state and description are included, and comments only with `--comments`. Text that looks like a secret is replaced with `[redacted]`. Run it again to update the note; `undo` returns to the earlier text. Nothing is captured on its own. **The text of a private repository is copied into your notes repository.**

## Export

```sh
.venv/bin/python cli.py export notes.json
```

A path ending in `.jsonl` gets a header line and then one note per line. `import` reads both layouts.

The file holds every note with its trash state, history and links. It also holds a count and a SHA-256 checksum. An existing file is kept unless you pass `--overwrite`.

Only your user account can read the file, but the notes in it are **not encrypted**. Keep it out of shared folders and Git repositories.

The file is checked before it is saved. Notes that `import` would refuse are still in the file, and `refused` lists each ID with the reason. A note whose ID is not valid is listed by its position in the file, such as `note 2`.

Repositories in the original format can be exported too.

## Import

```sh
.venv/bin/python cli.py import notes.json
.venv/bin/python cli.py import notes.json --apply
```

The first command only shows what would happen. The second one writes.

| Result | What `--apply` does |
| --- | --- |
| `new` | Adds the note with its original ID. |
| `identical` | Nothing. The note is already there. |
| `conflicting` | Keeps your note. Adds the note from the file under `new_id` and points links from other added notes to it. |
| `refused` | Skips the note because it has an invalid field, is too large, or looks like it contains a secret. Its history is checked too. Only the ID, or the position in the file if the ID is not valid, and the reason are shown. |

- Links to refused notes are removed. `removed_links` counts them. The other notes are still imported and the exit code is 3.
- A damaged file or an unknown version stops the import before anything is written.
- There is no size limit. The whole file is read into memory.
- Importing the same file again changes nothing. If you edited or deleted a note after importing it, the next import adds the version from the file once, as a conflicting note.
- Large imports use several commits. If one stops halfway, run the same command again to finish it. Do this before you export, because some links may point to notes that are still missing. In rare cases, if another device creates a note with the same ID during an import that then stops, a link can point to that note. No note text is lost.
- To import into a repository in the original format, convert it first. Without `--apply` this shows a preview.

  ```sh
  node bin/second-brain-github.js migrate --apply
  ```

## Roll back an import

```sh
.venv/bin/python cli.py rollback notes.json
.venv/bin/python cli.py rollback notes.json --apply
```

The first command lists the notes that importing this file added. The second one moves them to the trash.

- Each import records what it added in `imports/` in your repository. Without a record, nothing is touched. The record holds IDs and checksums, no note text.
- A note is kept if it changed since the import, or if another note links to it. `kept` lists these.
- If a rollback stops halfway, run it again.
- To get a note back, run `undo` with its ID. Importing the same file again adds copies of the rolled back notes instead.

## Obsidian

```sh
.venv/bin/python cli.py obsidian ~/Vault
.venv/bin/python cli.py obsidian ~/Vault Projects ideas.md --exclude Private --apply
```

The first command only shows what would happen. Name files or folders inside the vault to limit the import. Each new Markdown file becomes a note in `--project` (`default` if not given). The note keeps the whole file, tags come from the front matter, and the source is `obsidian/` followed by the path in the vault. Attachments are not copied. macOS and Linux only.

- `--exclude` ignores case and can be repeated: without a slash (`Private`, `'Private*'`) it matches a file or folder of that name at any depth, with a slash it matches the path from the top of the vault, where `**/` also matches no folder. A value that matches no Markdown file or its folder stops the command before anything is read.
- In `--exclude`, `[...]` stands for one of the characters inside. To name only a folder such as `[Archive]`, write `--exclude '[[]Archive]'`. `'[Archive]'` also excludes it, but it excludes any file or folder named with one of those letters too.
- Hidden files and folders and symbolic links are never read. Hard links are read like any file, even if the same file also exists outside the vault.
- A file is refused if it looks like it contains a secret, if a part of its path does, or if it cannot be read. A long file name with mixed case and digits can look like a token.
- Importing again only adds new files. A changed file is listed under `changed` and its note is not touched. A file that was both renamed and edited becomes a new note.
- Notes whose file is no longer in the vault are listed under `missing`. Nothing is removed.
- `--apply` saves the added notes to a file next to the local cache (`~/.cache/second-brain-github/obsidian/`) and reports the `rollback` command for it. The file holds note text and only your user account can read it. An import that stopped and was run again has one file per run. The rolled back notes are in the trash and stay in Git history; importing the vault again does not add them.
- Vaults are told apart by their folder name. Two vaults with the same name share the notes for equal paths: give each its own `--project`.
