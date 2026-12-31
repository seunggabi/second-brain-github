# Decisions and standing instructions

## Decisions

`record_decision`, `resolve_decision`, `list_decisions` and `calibration`. A decision is an ordinary note tagged
`decision`, so a note tagged by hand with `confidence:N`, `outcome:X` and the source `stated` or `inferred`
counts in the calibration too.

The dashboard's Decisions view lists open and resolved decisions, by project. Open one to record its outcome
with an optional note. Recording again corrects the outcome.

**Reviews.** Open decisions whose review date has come are listed first, with how late they are. If the outcome is not
known yet, save a review and choose when to look again. Each review is a dated line below the text and a change of its
own in the history, and it moves the review date. The suggested time halves with each review, so an old open question
comes back more often. An outcome ends the reminders. **Reopen this decision** takes the outcome off, and the review
date counts again.

**Calibration** is shown separately for stated and inferred confidence, in five groups from 0-19% to 80-100%,
each with the number of decisions in it. Accuracy is `(right + half of mixed) / (right + mixed + wrong)`:
a mixed result counts as half right, and an unknown result is counted but not scored. A group with nothing to
score has no accuracy. Resolved decisions without a usable confidence or source are left out and counted apart.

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

**Triggers** match by words only, on purpose. A match by meaning brought up instructions that did not fit, and an instruction
in the wrong place can allow something you never meant. Add the words you use as triggers.

`recall` with a project also returns one instruction when a trigger of it is in the question, the one with the most
matching triggers, as `standing_instruction`. It leaves out instructions without a trigger, because those would come with
every answer, and texts that someone else wrote.

The Decisions page of the dashboard has **Try standing instructions**. It shows which instructions of one project a sample
request would bring up, how many trigger phrases match and why the others are left out, also for one that is not saved yet.
It only reads.

## Older versions

Older versions keep the `approved` field and do not drop it when they edit or deprecate a note, so a change taken
back there (deprecate and reactivate, edit and revert) switches the instruction on again. Their `import` refuses a
note that has the field as unknown, and their `export` reports such a note as refused. Upgrade every computer before
relying on standing instructions.
