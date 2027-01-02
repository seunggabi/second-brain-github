# Security

Report a security problem privately through [GitHub Security Advisories](https://github.com/seunggabi/second-brain-github/security/advisories/new). Please do not open a public issue.

Only the latest version on `main` receives fixes.

## Good to know

- Notes live in your own private GitHub repository. By default, a local cache in `~/.cache/second-brain-github` holds a copy, and next to it a file of numbers (vectors) that the search model made from the text. Treat that file as private too: such numbers can reveal what a text is about.
- GitHub CLI keeps your credentials. This project does not write GitHub tokens to disk. The optional [local HTTP server](docs/http.md) keeps its own temporary token in a private file while it runs.
- Nothing can be reached from outside this computer unless you start that server with `--public-url` and put an HTTPS proxy in front. Then each program needs a session that you allow at a terminal of this computer. Only hashes of its tokens are kept. See [what you open](docs/remote.md#what-you-open).
- Saving rejects common secret formats, but no detector finds everything. Do not save secrets.
- Deleting a note does not erase its text, not even a [permanent delete](docs/cli.md#empty-the-trash). Copies remain in the repository's Git history and may remain in its trash and the local cache. If a secret was saved, revoke it. To take text out of the history, follow [these steps](docs/erase-history.md).
- When the cache folder cannot be written, the dashboard keeps the records of its latest changes in `~/.second-brain-github/operations`, or in `~/.second-brain-github/profiles/NAME/operations` for a profile: IDs of notes, revisions, times, and a hash of each request. In the original format the name of the project stands in place of the revision. The records hold no note text, but the hash has no salt, so somebody who can read the file could find out a short text by trying guesses. Only your user account can read them, they never leave this computer, and a record counts for 24 hours. The file goes with the first change after that for which the cache folder takes a record: an edit or an update on the page, or a request with an operation ID. `disk --clear --apply` removes it too. An empty `.lock` file stays beside it. Uninstall keeps it unless you agree to remove it.
- If this computer loses access to the repository, the local copy stays on disk. Notes are not read from it. To remove it, delete `OWNER__REPO.json` and the files `OWNER__REPO.*.vectors` (lowercase) in `~/.cache/second-brain-github`, or in the folder set by `BRAIN_CACHE_DIR`. The error message gives its full path. Also delete the `obsidian` folder next to it, which can hold note text from Obsidian imports. All repositories share that folder, so deleting it also removes the files that undo imports into other repositories.
