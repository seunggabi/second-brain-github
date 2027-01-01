# Digests, stale notes and link suggestions

These MCP tools prepare material and record decisions. The server has no model provider: your AI client writes the summary. Nothing here writes a note on a schedule. You can schedule a [daily check](reminders.md#daily-check) that counts proposals, and a [weekly notification](reminders.md#run-it-every-hour) that notes wait for a review.

| Tool | Result |
| --- | --- |
| `digest(project, tag="", start="", end="")` | `project`, `tag`, `start`, `end`, `sources`, `omitted`, `saved` |
| `save_digest(project, text, start, end, sources, tag="")` | `id`, `created`, `status`, `confirmed` |
| `review_stale(project="", limit=20)` | `items`, `omitted` |
| `keep(id, expected_revision)` | The kept memory |
| `suggest_links(project, limit=10)` | `mode`, `compared`, `suggestions` |

## Digests

1. `digest` returns the notes last changed in the period, newest first. The end day is not included. The default is the last 7 days.
2. The client summarizes them and calls `save_digest` with the `id` and `revision` of each note it used. The other keys that `digest` returned may stay and are ignored. An unknown key is refused by name.
3. The digest is saved as a proposal. `recall`, `search_memories`, `list_recent`, `connections` and link suggestions leave it out, and `brief` only counts it. Only `digest`, `get` and the dashboard library show it. Saving a note with the same text makes a separate note.
4. Only the user confirms it, in the dashboard under **Summaries to confirm** or with `cli.py set_status ID active`. An AI client cannot, whatever tool it uses. `forget` rejects it. To retire the previous version, link the new one to it with `supersedes`.

A digest returns at most 40 notes, 2,000 characters each and 24,000 in total. `omitted` counts the rest, so choose a shorter period when it is not 0. Secrets in old notes are replaced with `[redacted]`. Sources always come from one project. Digests and drafts are never sources, so a draft has to be confirmed to be included.

`saved` lists the latest 5 digests of the project, or of the tag, with the text of the newest usable one. `source_changes` names each source that is now `changed`, `trashed`, `moved` to another project or `missing`, which includes sources that an import left out. `review_stale` lists confirmed digests with such changes.

A confirmed digest with a changed source is listed under **Needs a look** in the dashboard. **Keep** says that it still holds.

A digest is outdated when one of its sources is no longer what it was written from. It then leaves `recall`, `search_memories`, `brief`, `connections`, prompt capsules, `explore_memory` and reminders. `get`, `history`, `list_recent`, `review_stale` and the `list_page` command still list it, with the reason in `hidden_from_recall`. Nothing is deleted. A merge, a rename or a delete of a project never makes an outdated digest current, also when its source comes into the same project. So a digest can stay outdated after a rename that you take back, although its text is still right. `undo` with the ID of the digest makes it current again.

| Source | Text of the digest | To use it again |
| --- | --- | --- |
| Changed or moved | Stays readable | Write a new digest, or `keep` this one if it still holds |
| In the trash or missing | Hidden from every tool, also in earlier versions and for a proposal | Restore the source with `undo`, or write a new digest |

`forget` works on an outdated digest too. `keep` refuses one with a deleted source, and `link` and `unlink` cannot change the sources of a digest. The dashboard, on your own computer, still shows the text with the reason. A file written by `export` holds everything, including the trash.

The original format cannot mark digests, so `store.rollback` leaves out unconfirmed digests and those with a source in the trash or missing. The backup file keeps them. A digest with an edited source stays.

## Checking a digest in the dashboard

Open a digest and **Check this summary against its sources**. It shows a line of the digest next to the version of the source that was summarized. You can add a correction or mark the line as not supported.

- The note is a dated line at the end of the digest, so undo, history and export cover it, and `digest` shows it to the client that writes the next summary.
- A new digest does not contain the old notes. The dashboard lists them below every other digest of the same project and tag.
- The digest names sources, not lines, so you choose the source that belongs to a line yourself.
- While a source is in the trash or missing, no note can be added.

## Stale notes

| Reason | Meaning |
| --- | --- |
| `expired` | Its `valid_until` date has passed |
| `sources_changed` | It is a confirmed digest and a source changed |
| `unconfirmed_draft` | A draft untouched for 30 days |
| `unsupported_evidence` | You marked a line of the digest that its source does not support, and nobody checked it since |
| `temporary_wording` | Untouched for 30 days and says something like "currently" or "for now" |
| `unchanged_for_a_year` | Untouched for 365 days |
| `unchanged_for_long` | The same rule when the [setting](cli.md#settings) `old_note_days` has another number. `review_stale` names it in `old_after_days` |
| `may_have_changed` | You said how long it holds: `state` and untouched for 180 days, or `volatile` and untouched for 30. These two and `durable` replace the two rules above, so a `durable` note is never listed for its age |
| `likely_to_change` | A guess: a line gives a price or fare as it is now (30 days), a version in use, a phone plan, a home, a job or something you plan to do (180 days), or it announces a meeting, an appointment or a deadline for one clear day that has passed. One that you call ahead of you without a day, as in "I have a dentist appointment", counts as over a month after the note was written. Only for notes without a volatility and an end date, not for tasks, decisions and digests |

`likely_to_change` would rather miss a note than list one that is still right, so a line with a past form, a condition, a limit, a rule, a fine or a licence is left out, and so is a note about a novel, a film, a game or an exercise. A name alone is not read as a person: "Redis lives in Docker" looks the same as "Jonas lives in Porto". Write "my friend lives in Porto", or give the note `--volatility state`. A meeting that repeats, or a weekday without "this" or "next" and without a date, is not read as one that is ahead. A plan for a named year or month is left out, and so are Korean plans, which rarely say whose they are. A note that you `keep` is not listed for this reason again until its text changes.

Say how long a note holds with `volatility` in `remember`, `append` or `update`, for example `--volatility state`. It is stored as the tag `volatility:state`.

`recall` names the same reasons in `may_be_outdated` of a result. There, more words count for the guess than in the list, because nobody has to review a result. Nothing is stored.

| Words such as | Guess | In `recall` |
| --- | --- | --- |
| "costs $40", `가격은 3만원` | `volatile` | `likely_to_change` after 30 days |
| "phone plan", "works at", `요금제`, a version that is in use | `state` | `likely_to_change` after 180 days |
| "birthday is", "allergic to", `생일은` | `durable` | No `unchanged_for_a_year` or `unchanged_for_long` |

These are hints, not findings. For each note the user can `keep` it, `update` it or retire it with `set_status` and `deprecated`. Overdue tasks are in `brief`.

## Link suggestions

`suggest_links` compares the newest 500 notes of a project, without drafts, and never writes. Call `link` for the pairs the user confirms. Without the local model it compares shared words instead of meaning, and it does not start the download. Pairs that you dismiss in the dashboard stay away only there.

## This week in the dashboard

Open **This week** below the task lists. It follows the project filter.

- **Changes** of the last 7 days by day and by kind, and the notes that changed last.
- **An older note**: one confirmed note a week that nobody touched for 60 days. Tasks, digests, text by other people and projects that `hooks.json` excludes are left out.
- **Dates in notes**: the newest 500 notes without a due date whose text names a later day. The date is set only when you pick one.
- **Projects that need a digest**: five or more notes changed since the last digest, or in the last 30 days when there is none. Ask your AI client to write it with `digest` and the period shown. Digests of a tag are not counted.
- **Summaries to confirm**: digests that an AI client proposed. Confirm or reject each one. One with a source that changed, was marked wrong or is gone cannot be confirmed, here, in the project summary or with `set_status`.
- **Patterns**: groups of three or more notes of one project that belong together. With the local search model they are compared by meaning over the last 90 days. Without it, they are the notes of this week that share words. The page never starts the download. Notes by other people are left out. A group can be wrong: the limit for "close enough" was checked on only 49 made-up notes, so read the notes before you save. **Save as a summary** makes a confirmed digest with links to its notes, so it leaves recall when one of them changes. For a written summary, ask your AI client to use `digest` with the same period.
- **Links to consider**: the pairs of `suggest_links` with a confidence, by meaning when the model is there and by shared words otherwise. Nothing is linked before you accept a pair, one or several at once. `cli.py proposed_links PROJECT` lists the same pairs, and `--accept ID:ID` with `--apply` links them. A pair that is not proposed any more is refused, and the others are linked.
- A link that began as a proposal says so in `connections` and in the note, with its confidence. A link by hand has none. **Remove link**, `unlink` and `undo --group` take it back. The history of the note holds this, so a link older than the kept versions no longer shows it.
- `cli.py settings auto_link_confidence 90` lets the program link pairs from that confidence without asking. It is off until you set it. It runs when the dashboard starts, only by meaning, with at most 50 links each time, and never for notes that others wrote, that wait for review, or in archived or excluded projects. A pair that you dismissed is left alone: **Dismiss** tells the server, and a pair that was dismissed before is told when you turn the setting on in the page. A link that was taken away is not made again as long as the history of the note shows it. A note keeps 10 to 50 earlier versions, so dismiss the pair to be sure. An automatic link leaves the date of the note as it is, so an old note still comes up for review.
- **Maintenance**: the last [daily check](reminders.md#daily-check), the search model and the writes from this computer. The page cannot see whether reminders and session hooks run.

Dismissed proposals are remembered in the browser by a code, without their text. Those of links are kept on this computer too. A pattern comes back when its notes are others.
