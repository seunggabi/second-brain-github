# Migration and concurrency check on real GitHub

Script: `scripts/live_check.py`. It is not part of the npm package.

```bash
GH_TOKEN="$(gh auth token --user OWNER)" uv run python scripts/live_check.py OWNER/private-test-repo
```

It refuses, without writing, a repository that:

- is not private, or has no `test` as a word in its name (`notes-test` works, `latest-notes` does not);
- cannot be read completely;
- has no note but holds files other than `memories.json`, README, LICENSE, `.gitignore` or `.gitattributes`, unless it has the marker file;
- holds any note, trash included, outside the projects this script makes (`live-N`, `live-N-v1`, `live-N-big`), unless it has the marker file.

Use a disposable repository with synthetic notes only: rollback removes tags, links, status and the trash from the current files.

The script adds the marker itself only to a repository without notes. For a repository with older test notes, first make sure that all of them may be lost, then add a file `live-check.md` to its root (GitHub: Add file) with exactly this line:

```text
This repository is for scripts/live_check.py. Its notes may be changed or lost.
```

The exit code is 1 when a check is `FAIL`. `NOT EXERCISED` (two writers that never collided) does not change it.

A run stopped by an error can leave the repository in format 1. Running the script again migrates it first.

## Result

Two runs on 2026-12-31, each on its own private test repository:

| | Passed | Known gap | Commits | Time |
|---|---|---|---|---|
| New repository with only a README, script with the guard described above | 29 | 1 | 48 | 202 s |
| Used repository with 461 synthetic notes from earlier checks, script before the guard | 29 | 1 | 47 | 231 s |

In both runs format 1 was reached with the product's own rollback, and each run uses its own project names. In the new repository the migration kept all 15 notes, and the 996,376 bytes in 115 entries were imported in 9 s and read cold in 2 s. The numbers below are from the used repository.

| Area | Result |
|---|---|
| Multi-file create, read, update, delete, link, search | pass |
| Legacy CRUD, client from before format 2 (`a4a8263^`) | pass |
| Legacy CRUD, current client on format 1 | pass |
| Two writers, format 2 and format 1: 6 saves each | pass, no lost note (4 and 3 conflicts retried) |
| Two edits of one note at the same time | pass, one saved and one refused |
| Stale edit (old expected text), delete of a deleted note | pass |
| Delete based on an old read | **known gap**, see below |
| Rollback after later edit and delete | pass: 464 notes, same IDs, timestamps and checksum; trash and links in the backup file |
| Migration stopped before the format switch, then resumed | pass: format 1 stayed in charge; later legacy edit, add and delete were carried over |
| IDs, `created_at`, `updated_at`, text, project before and after migration | pass: 471 notes, same checksum |
| Backup file equals `memories.json` before the switch | pass, same blob SHA |
| Legacy client after cutover | pass: read, create, update, delete and a prepared write refused, branch head unchanged |
| Over 950 KB | pass: 571 entries, 1,083,068 bytes in format 1 terms; import 10 s, cold read 4 s; update, delete, export; rollback refused without writing |

Links: format 1 cannot hold them. A migration from format 1 creates none, and a rollback keeps them only in `backup/memories.v2*.json`. Migrating again does not restore them.

## Delete based on an old read

`delete_memory` takes only an ID, so it cannot tell that the note changed since the caller read it. The runs above showed this as a known gap. `forget` with `expected_revision` refuses such a delete, and the script checks it now. That check was added after the runs above and was tried against a fake GitHub only.

```python
key = brain.save_memory("Synthetic old", "p")["id"]
brain.update_memory(key, "Synthetic newer", "p", "Synthetic old", "p")   # another client
brain.forget(key, expected_revision=1)                                   # refused: revision 2 stays
```

To change over, call `forget(id, expected_revision=...)` instead of `delete_memory(memory_id)`, with the `revision` that `get`, `recall` or `list_recent` returned. `delete_memory` still deletes by ID alone. The original format has no trash and no `forget`: run `migrate` first.

## Not covered

- A stop between two copy batches or in the middle of the switch or rollback commits. The stop was injected before the switch commit, with all copies in one batch.
- A real process kill or network failure, rate limit responses, and writers on different machines or accounts.
- The installer, hooks and dashboard.
- Converting a `memories.json` close to 950 KB. The large data set was imported into format 2; migration and rollback ran on about 90 KB.
- A second run on the same repository. Each run leaves 100 trashed large notes (about 1 MB) that the next rollback puts into its backup file, so the run time and reading that backup are unchecked.


## Clean-up and Git history

- The script removes its temporary `HOME` and cache.
- The test repository stays in format 2. Each run leaves trashed notes, import records and, when the name is taken, one more file per backup in `backup/`.
- Deleting or rolling back a note does not remove it from Git history. Every version, including trashed notes and backups, stays readable in earlier commits.
- To remove it all, delete the whole test repository in its GitHub settings. The script never does this.
