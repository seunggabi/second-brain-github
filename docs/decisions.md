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

`whole` looks at both kinds together, with the right, mixed and wrong ones. The page shows the same above the groups.

- Below 10 such decisions it only says how many there are.
- From 10 on, one sentence says whether you were right less often than you expected, more often, or about as often. When chance could
  explain a difference of 10 points or more (the 80% Wilson interval), it says that there are too few decisions to tell.
- The Brier score is the mean squared distance between confidence and outcome: 0 is best, and always saying 50% gives 0.25.
- `tags` names up to five tags whose decisions were right less or more often than you expected, from 5 decisions with the tag on.
  The more tags you use, the wider the gap has to be. Still, with 5 to 50 tags chance alone named one in 11 to 17 of 100 made-up runs, so take a tag as a hint.
  Tags that the program sets do not count, nor those of a decision that someone else wrote. Tags of archived projects and of projects that
  `hooks.json` excludes never appear, also when you name the project. When `hooks.json` cannot be read, no tag appears.
- A confidence below 50% counts as that sure of the opposite: 10% for something that did not happen was right.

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

**Triggers** match by words only in `standing_instructions`, on purpose. A match by meaning brought up instructions that did not fit, and an instruction
in the wrong place can allow something you never meant. Add the words you use as triggers.

`recall` with a project also returns one instruction when a trigger of it is in the question, the one with the most
matching triggers, as `standing_instruction`. When no trigger is in the question and the local search model is ready, the
instruction whose trigger is closest in meaning comes, if it is close enough, with `matched: "similar meaning"`: a question
about plane tickets brings up the one for `flight`. When a second one of the same project fits in the same way, it comes as `more_instructions`,
except for a project that `hooks.json` excludes. Without a project, `recall` looks only at the instructions of the project
`default`, where notes without a project are, so save one there if it applies everywhere. A trigger there
cannot consist only of common words such as "the" or `이`. One that was confirmed in `default` before this rule keeps its trigger, also after a snooze or a stop. If its text or triggers
change, it needs another trigger, unless its history still shows in `default` that it was resumed, stopped or marked as outdated. The trash, a link that replaces it and a stop by an older version
on a history without its first version are no proof that it was on: then give it another trigger too. When `recall` names another project, up to two instructions of `default` that
fit come too, as `general_instructions`: those with the most matching triggers first, or the closest in meaning when no trigger is in the question, and the
older one of equal ones. None comes when `default` is archived or excluded in `hooks.json`. They are your own confirmed rules for all projects. Where one disagrees with the instruction of the named project, that one counts. Instructions of a third project never come. `recall` leaves out instructions without a trigger, because those would come with
every answer, and texts that someone else wrote.

The match by meaning misses more than it finds, so that few wrong ones come. On made-up questions that mean a trigger in other
words, it found 11 of 33, on which its two limits were chosen, and then 7 of 20 others. Of 74 questions that do not fit it took
one, which holds the trigger as a part of a word, so it also matches by words. `python benchmarks/search.py` repeats this.

The Decisions page of the dashboard has **Try standing instructions**. It shows which instructions of one project a sample
request would bring up, how many trigger phrases match and why the others are left out, also for one that is not saved yet.
It only reads.

## Older versions

Older versions keep the `approved` field and do not drop it when they edit or deprecate a note, so a change taken
back there (deprecate and reactivate, edit and revert) switches the instruction on again. Their `import` refuses a
note that has the field as unknown, and their `export` reports such a note as refused. Upgrade every computer before
relying on standing instructions.
