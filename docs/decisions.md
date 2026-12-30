# Decisions and standing instructions

## Decisions

`record_decision`, `resolve_decision`, `list_decisions` and `calibration`. A decision is an ordinary note tagged
`decision`, so a note tagged by hand with `confidence:N`, `outcome:X` and the source `stated` or `inferred`
counts in the calibration too.

## Standing instructions

`add_standing_instruction`, `standing_instructions` and `set_standing_instruction`.

A tag does not switch an instruction on. `add` and `resume` store a hash of the project, text and triggers in
the note's `approved` field. Stopping, deprecating, forgetting, expiring, editing, appending to, moving, undoing or importing the note switches it
off until `add` or `resume`, even if the change is taken back. Only a snooze ends by itself, on the date you chose.
Adding the text of an existing note of that project turns that note into the instruction.
`undo`, including a restore from the trash, brings back earlier content but never the approval.

**Limit:** the server cannot tell whether you asked for a call. An AI client can call the add or resume tool on
its own. Review what `standing_instructions` returns, and use your client's tool permissions to require
confirmation.

## Older versions

Older versions keep the `approved` field and do not drop it when they edit or deprecate a note, so a change taken
back there (deprecate and reactivate, edit and revert) switches the instruction on again. Their `import` refuses a
note that has the field as unknown, and their `export` reports such a note as refused. Upgrade every computer before
relying on standing instructions.
