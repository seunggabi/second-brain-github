# Changelog

Notable changes to this project. Versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

Nothing has been released yet. This is what the first version holds so far.

### Added

- MCP server that keeps notes in your own private GitHub repository, with the tools `save_memory`, `search_memories`, `update_memory` and `delete_memory`.
- Keyword, semantic and hybrid search. Embeddings run on your computer.
- Local web dashboard with views for memories, tasks and trash: capture, edit, history, undo, and messages for conflicts, missing sign-in and offline use.
- Versioned storage format with tags, links, tasks, history and trash. New tools `remember`, `append`, `update`, `set_status`, `forget`, `undo`, `recall`, `get`, `list_recent`, `history`, `list_projects`, `link`, `unlink`, `connections`, `brief`, `resolve`, `move_task` and `get_prompt_capsule`.
- Command line with every memory tool, plus export and import.

### Changed

- In the versioned format, `delete_memory` moves a note to the trash instead of removing it.
- On the command line, `delete_memory` needs `--yes` in the original format, which has no trash.

Intended differences from the first four tools:

- `update_memory` with an unknown ID says "Memory not found", even if another note already holds the text.
- `save_memory` refuses text that looks like a secret, and project names over 200 characters.
- The versioned format refuses notes over 100 KB.
- Validation messages are different.

### Security

- Saving rejects text that looks like a credential or an identity number.
