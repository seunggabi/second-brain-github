# Migration and concurrency check on real GitHub

Script: `scripts/live_check.py`. It is not part of the npm package.

```bash
GH_TOKEN="$(gh auth token --user OWNER)" uv run python scripts/live_check.py OWNER/private-test-repo
```

It refuses a repository that is not private or has no `test` in its name. Use a disposable repository with synthetic notes only: rollback removes tags, links, status and the trash from the current files.

## Result

One run on 2026-12-31 against a private test repository: 29 passed, 1 failed, 47 commits, 231 s.

The repository was not fresh. It started in format 2 with 461 synthetic notes from earlier checks. Format 1 was reached with the product's own rollback, and each run uses its own project names.

| Area | Result |
|---|---|
| Multi-file create, read, update, delete, link, search | pass |
| Legacy CRUD, client from before format 2 (`a4a8263^`) | pass |
| Legacy CRUD, current client on format 1 | pass |
| Two writers, format 2 and format 1: 6 saves each | pass, no lost note (4 and 3 conflicts retried) |
| Two edits of one note at the same time | pass, one saved and one refused |
| Stale edit (old expected text), delete of a deleted note | pass |
| Delete based on an old read | **fail**, see below |
| Rollback after later edit and delete | pass: 464 notes, same IDs, timestamps and checksum; trash and links in the backup file |
| Migration stopped before the format switch, then resumed | pass: format 1 stayed in charge; later legacy edit, add and delete were carried over |
| IDs, `created_at`, `updated_at`, text, project before and after migration | pass: 471 notes, same checksum |
| Backup file equals `memories.json` before the switch | pass, same blob SHA |
| Legacy client after cutover | pass: read, create, update, delete and a prepared write refused, branch head unchanged |
| Over 950 KB | pass: 571 entries, 1,083,068 bytes in format 1 terms; import 10 s, cold read 4 s; update, delete, export; rollback refused without writing |

Links: format 1 cannot hold them. A migration from format 1 creates none, and a rollback keeps them only in `backup/memories.v2*.json`. Migrating again does not restore them.

## Delete based on an old read

`delete_memory` takes only an ID, so it cannot tell that the note changed since the caller read it. The design plan (`upstream-parity.md`, step 3) asks to refuse this.

```python
key = brain.save_memory("Synthetic old", "p")["id"]
brain.update_memory(key, "Synthetic newer", "p", "Synthetic old", "p")   # another client
brain.delete_memory(key)                                                 # True: the newer text goes to the trash
```

In format 2 the note can be restored from the trash. In format 1 it leaves `memories.json` and only Git history keeps it.

## Not covered

- A stop between two copy batches or in the middle of the switch or rollback commits. The stop was injected before the switch commit, with all copies in one batch.
- A real process kill or network failure, rate limit responses, and writers on different machines or accounts.
- The installer, hooks and dashboard.
- Converting a `memories.json` close to 950 KB. The large data set was imported into format 2; migration and rollback ran on about 90 KB.
- A second run on the same repository. Each run leaves 100 trashed large notes (about 1 MB) that the next rollback puts into its backup file, so the run time and reading that backup are unchecked.

The stale delete check fails until `delete_memory` can refuse a stale call, so the script exits with code 1 today.

## Clean-up and Git history

- The script removes its temporary `HOME` and cache.
- The test repository stays in format 2. Each run leaves trashed notes, import records and, when the name is taken, one more file per backup in `backup/`.
- Deleting or rolling back a note does not remove it from Git history. Every version, including trashed notes and backups, stays readable in earlier commits.
- To remove it all, delete the whole test repository in its GitHub settings. The script never does this.
