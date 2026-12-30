# Decisions and standing instructions

## Decisions

`record_decision`, `resolve_decision`, `list_decisions` and `calibration`. A decision is an ordinary note tagged
`decision`, so a note tagged by hand with `confidence:N`, `outcome:X` and the source `stated` or `inferred`
counts in the calibration too.

## Standing instructions

`add_standing_instruction`, `standing_instructions` and `set_standing_instruction`.

A tag does not switch an instruction on. `add` and `resume` store a hash of the project, text and triggers in
the note's `approved` field. Editing, appending to, moving, undoing or importing the note switches it off until `resume`.
`undo`, including a restore from the trash, brings back earlier content but never the approval.

**Limit:** the server cannot tell whether you asked for a call. An AI client can call the add or resume tool on
its own. Review what `standing_instructions` returns, and use your client's tool permissions to require
confirmation.

## Older versions

Older versions keep the `approved` field when they read, edit and undo notes. Their `import` refuses a note that
has it, even only in its history (a stopped instruction), as an unknown field. Their `export` still writes such a
note but reports it as refused. Upgrade before moving notes this way.
