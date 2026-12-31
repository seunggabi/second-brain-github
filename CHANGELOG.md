# Changelog

Notable changes to this project. Versions follow [Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-31

The first full release.

### Added

- MCP server that keeps notes in your own private GitHub repository, with the tools `save_memory`, `search_memories`, `update_memory` and `delete_memory`.
- Keyword, semantic and hybrid search. Embeddings run on your computer.
- Local web dashboard with views for memories, tasks and trash: capture, edit, history, undo, and messages for conflicts, missing sign-in and offline use.
- Versioned storage format with tags, links, tasks, history and trash. New tools `remember`, `append`, `update`, `set_status`, `forget`, `undo`, `recall`, `get`, `list_recent`, `history`, `list_projects`, `link`, `unlink`, `connections`, `brief`, `resolve`, `move_task` and `get_prompt_capsule`.
- `move_project` renames a project or merges it into another one. It shows a report first.
- In the dashboard, mark a task as done or snooze it, and review drafts and stale notes in one place.
- `recall` marks unreviewed drafts and puts them after equally good reviewed notes.
- The text of a digest is withheld while one of its source notes is deleted.
- Command line with every memory tool, plus export and import. `list_page` goes through all notes.
- Exports with a checksum, as JSON or JSON Lines. Imports show a preview first and can be rolled back.
- Setup with `npx second-brain-github@latest` for Claude Code, Codex, Cursor and Claude Desktop (macOS), with `doctor`, `dashboard`, `migrate`, `serve` and `uninstall`.
- Opt-in session hooks that recall notes when a session starts and save a short draft when it ends.
- Opt-in desktop reminders for notes that are due.
- Obsidian import from a local vault, with a preview and a way back.
- Digests, stale note review and link suggestions: `digest`, `save_digest`, `review_stale`, `keep` and `suggest_links`.
- Decisions and standing instructions: `record_decision`, `resolve_decision`, `list_decisions`, `calibration`, `add_standing_instruction`, `standing_instructions` and `set_standing_instruction`.
- Dashboard page for open and resolved decisions, where you can record an outcome.
- Read-only memory explorer, `explore_memory`, for clients that support MCP Apps.
- Local HTTP access with a token, for programs that cannot start the stdio server. It is off until you start it.

### Changed

- A project name in composed and decomposed Unicode form is one project.
- Every tool except the original four refuses unknown arguments.
- The first search in a session is faster and needs less memory, with the same results.
- Exact word search ignores Korean particles and spacing.
- Searching for the ID of a note, or at least its first 8 characters, shows that note first.
- Hybrid search also uses shared Korean letters and puts weak matches last. `recall` leaves weak matches out, so it can return fewer notes or none.
- The search model is pinned to one revision and loaded from the local cache. A computer with another revision downloads it once, about 530 MB.
- While the search model is missing, damaged or cannot be loaded, search matches words only. `recall` returns the mode it used and, after a failure, the reason. `search_memories` in semantic or hybrid mode then returns notes without `similarity`, and reports an error only when nothing matches. A damaged model is downloaded again.
- In the versioned format, `delete_memory` moves a note to the trash instead of removing it.
- On the command line, `delete_memory` needs `--yes` in the original format, which has no trash.

Intended differences from the first four tools:

- `update_memory` with an unknown ID says "Memory not found", even if another note already holds the text.
- `save_memory` refuses text that looks like a secret, and project names over 200 characters.
- The versioned format refuses notes over 100 KB.
- Validation messages are different.

### Security

- Saving rejects text that looks like a credential or an identity number.
