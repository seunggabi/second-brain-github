# Command line

Run every memory tool from a shell, save all notes to one file and load them into another repository. Install the project and set `BRAIN_REPO` as described in the [README](../README.md), then run these commands from the project directory.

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

The result has `results` and `next_cursor`. Pass `next_cursor` to `--cursor` with the same filters (`--project`, `--tag`, `--in_trash`) until it is `null`. Notes added, edited or deleted between pages do not make other notes repeat or disappear. Notes added after the first page are not included.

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

Standard error can also hold progress and model download messages, even when the command succeeds. `export`, `import` and `obsidian` report progress only when standard error is a terminal.

| Exit code | Meaning |
| --- | --- |
| 0 | The command finished. |
| 1 | The command failed. The message says why. |
| 2 | The command or its options are wrong, or `--yes` is missing. |
| 3 | `export`, `import` or `obsidian` finished, but some notes or files are refused. They are listed under `refused`. |
| 4 | The repository kept changing during the write. Run the command again. |
| 130 | You pressed Ctrl+C. |

## Export

```sh
.venv/bin/python cli.py export notes.json
```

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
- Importing the same file again changes nothing. If you edited or deleted a note after importing it, the next import adds the version from the file once, as a conflicting note.
- Large imports use several commits. If one stops halfway, run the same command again to finish it. Do this before you export, because some links may point to notes that are still missing. In rare cases, if another device creates a note with the same ID during an import that then stops, a link can point to that note. No note text is lost.
- To import into a repository in the original format, run `npx second-brain-github migrate` first.

## Obsidian

```sh
.venv/bin/python cli.py obsidian ~/Vault
.venv/bin/python cli.py obsidian ~/Vault Projects ideas.md --exclude Private --apply
```

The first command only shows what would happen. Name files or folders inside the vault to limit the import. Each new Markdown file becomes a note in `--project` (`default` if not given). The note keeps the whole file, tags come from the front matter, and the source is `obsidian/` followed by the path in the vault. Attachments are not copied. macOS and Linux only.

- `--exclude` takes a path in the vault or a pattern such as `'Private*'`, ignoring case. It can be repeated. A value that matches nothing stops the command before anything is read.
- Hidden files and folders and symbolic links are never read. Hard links are read like any file, even if the same file also exists outside the vault.
- A file is refused if it looks like it contains a secret, if a part of its path does, or if it cannot be read. A long file name with mixed case and digits can look like a token.
- Importing again only adds new files. A changed file is listed under `changed` and its note is not touched. A file that was both renamed and edited becomes a new note.
- Notes whose file is no longer in the vault are listed under `missing`. Nothing is removed.
- Vaults are told apart by their folder name. Two vaults with the same name share the notes for equal paths: give each its own `--project`.
