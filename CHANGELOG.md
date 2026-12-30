# Changelog

Notable changes to this project. Versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

Nothing has been released yet. This is what the first version holds so far.

### Added

- MCP server that keeps notes in your own private GitHub repository, with the tools `save_memory`, `search_memories`, `update_memory` and `delete_memory`.
- Keyword, semantic and hybrid search. Embeddings run on your computer.
- Local web dashboard with views for memories, tasks and trash: capture, edit, history, undo, and messages for conflicts, missing sign-in and offline use.
- Versioned storage format with tags, links, tasks, history and trash. New tools `remember`, `append`, `update`, `set_status`, `forget`, `undo`, `recall`, `get`, `list_recent`, `history`, `list_projects`, `link`, `unlink`, `connections`, `brief`, `resolve`, `move_task` and `get_prompt_capsule`.
- Migration from the original storage format, with a preview and a way back.
- Command line with every memory tool, plus export and import.

### Changed

- In the versioned format, `delete_memory` moves a note to the trash instead of removing it.

### Security

- Saving rejects text that looks like a credential or an identity number.
