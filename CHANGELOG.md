# Changelog

Notable changes to this project. Versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

Nothing has been released yet. This is what the first version holds so far.

**Update all computers that use the same repository together.** An older version cannot import its own export of notes that a newer version changed: it refuses each note whose history names the program, the AI client or a reason. The notes in the repository are not affected, and the newer version imports such a file.

**Start the MCP server, the dashboard and your AI clients again after this update.** One that still runs from before can recall, but some other calls fail until then, such as the preview of a renamed project.

**The program files moved to `src/`.** If you typed the path of a file in your clone somewhere yourself, such as a hook, a schedule for reminders or the `brain` shell function, change `second-brain-github/hook.py` to `second-brain-github/src/hook.py`, and the same for the other files. Copies that setup installed keep their paths. Run setup again before you use `actions.py on`: an older copy looks for the program in its old place and changes nothing. Jobs that are already on keep running.

### Added

- `recall` brings a second standing instruction of the same project that fits, as `more_instructions`. `standing_instruction` stays the best one.
- `calibration` and the Decisions view say in one sentence whether you were right as often as you expected, with the Brier score and the tags that stand out. Below 10 decisions they only say how many there are.
- **Show formatted** ends an address before the punctuation or the Korean particle behind it, and keeps brackets in it, as in `https://en.wikipedia.org/wiki/Foo_(bar)`.
- **Large changes made here** in the Overview takes back an import, or a rename, merge or deletion of a project, also after a reload or a restart of the dashboard. A preview says what goes back, and what stays because somebody changed it since then.
- Task cards have **Snooze**. **Done**, **Snooze** and **Move** refuse when another device changed the task since the page showed it.
- The dashboard says why when a file changed between the preview and the import, when the settings for proposals cannot be read, when high search settings can be the reason for an empty answer, and when a saved search names a project that is gone.
- `review_stale`, **Needs a look** and the counts of `brief` and the reminders also name notes that are out of date by their words: a price, a version in use or a plan of long ago, and a meeting whose day has passed. A note that you keep does not come back until its text changes.
- A new setting, `set_clear_dates`, makes the one clear later day in the text of a new note its due date. It is off until you turn it on, the answer names the day and a time that was not set, and `undo` takes back only the date. A cancelled, moved or quoted day is never set, and "tomorrow" in a draft that is sent later counts from the day on which it was written.
- `recall` with a project also brings up to two standing instructions of the project `default` that fit the question, as `general_instructions`. An AI client that moves a confirmed instruction to `default` switches it off until it is resumed.
- **Settings** in the dashboard deletes a project and keeps its notes: they move to the project you pick or to `default`, after a preview, and one **Undo** brings all of it back.
- **Changed by AI tools** in the Overview is read from the history of the notes, so edits from your other computers are listed too. A new note is listed only on the computer that saved it, except for a captured session.
- The dashboard shows the core capsule beside the tasks and the decisions: its four slots, the note behind each, and why a note is not used. A note opens from there, and an empty slot sets the tags of a new note.
- An exclusion in `hooks.json` now reaches further: to Git repositories further down in an excluded folder, to a project that was renamed on another computer, and from the common file to profiles that have their own list. A folder that `hooks.json` names itself and that cannot be read never counts as allowed. A closed folder further down hides only its own name and the names mapped into it: a project inside it can still be visible, and Settings says that a folder could not be read.
- Two new settings decide how close a note must be to be found: `search_least_meaning` and `search_least_letters`. `cli.py settings` and `GET /config` also show the fixed values that decide the order of a search. With the defaults nothing changes.
- `remember` answers with `offered_dates` when a new note names one clear later day. Nothing is set until the user says yes. Birthdays, ranges and version numbers are no offer, also not in the dashboard.
- `migrate` shows before it starts about how many commits, requests and minutes it takes. `migrate --rollback` names each note that it leaves out and each field that goes, and says how many notes were written or changed after the migration. They stay.
- `setup --capture-in devin,opencode` saves a short extract of a finished session in Devin and OpenCode, off until you turn it on. Recall there also comes back after a compaction. Tested with events built from the documentation, not with the programs.
- `cli.py calendar_import` saves events of an exported `.ics` file as notes, without connecting an account.
- A due date can have a time of day with its time zone: `when` takes `2026-06-15T14:00`, and the dashboard has **Due time**. Such a task is overdue only after that moment and reminds once more then. `brief`, reminders as GitHub issues, session hooks and the calendar file show the time. `none` after the day, as in `"2026-06-15 none"`, removes only the time. `when_kind` takes `wake`.
- All settings are in one place: **Settings** in the dashboard and `cli.py settings`, each with a range and a default. New is how many earlier versions a note keeps. `GET /config` shows them, `GET /trash` says after how many days a note goes, and the dashboard says once what is new after an update.
- The dashboard speaks Korean when you choose it in **Settings**, also in errors that hold a value.
- **Ask** in the dashboard shows the notes of one project that may answer a question, with IDs that open them, or says that there is no evidence. No model writes an answer.
- **Settings** in the dashboard says how to connect a client, check an installation and update it. It can tell you about newer versions, which is off until you turn it on.
- **Show formatted** makes links only of http and https addresses. A `mailto:` address stays text. It says the site that a link opens when the words of the link do not name it.
- **Today** in the dashboard lists what others owe you and what you owe, with the name and the due date.
- A note can link to a person or a project: `link` has the types `about_person` and `part_of_project`, and the dashboard finds or makes the note that stands for them.
- `recall`, `list_recent`, `brief` and the other tools that read one project say when the project does not exist, and name the known ones.
- `update` with `valid_from` or `valid_until` set to `none` removes that date from a note.
- `recall`, `list_recent` and the library page can show only tasks, only decisions, only events or only other notes.
- A date can be the day of an event (`when_kind`). Events are never overdue, in tools, reminders, GitHub issues, session hooks and the dashboard. One that repeats is announced on each date.
- Words such as "yesterday", "last week" or "지난주" in a question put notes of these days first in `recall`. The answer names the days and marks the results from other days.
- A date that a question writes out, such as "June 5", "around June 5", "6월 5일" or "2026년 6월", does the same.
- `recall`, `list_recent` and the library page can show only lasting facts (`fact`): notes that you marked as `durable`, or whose words say so. The answer names the second as a guess.
- Among equal matches, `recall` puts your own words before text by others and session captures, then the last change first. The reason names the origin.
- `recall` guesses from the words that a price, a plan or a version is `likely_to_change`. It finds a standing instruction by meaning too when the search model is ready, and without a project it looks at those of the project `default`.
- `recall` says in `may_be_outdated` why a result may no longer be true, and with a project it brings up one standing instruction whose trigger is in the question.
- `connections` says when each link was made and with which program or AI client, also for links from before this version, as far as the history of the note shows it. A link that a merge or `undo` brings back has the time and the program of that change.
- The history of a note names the program that made each change, with the name of the AI client, and the reason if one was given. `append`, `update`, `set_status`, `forget` and `undo` take a `reason`. It is stored with the note, so it no longer depends on the log of one computer.
- `undo` takes a `group`: what a bulk change returned, or `latest` for the latest changes by AI clients. Notes that changed since then stay, with the reason.
- Notes in the trash can be deleted for good, in the dashboard or with `cli.py purge`, or after a number of days with `cli.py retention`. It is off until you set it. AI clients cannot do it, and Git history keeps the text.
- `GET /graph` returns the notes and links of the map over HTTP, also around one note (`seed`) and up to a `limit`. The map shows up to 1,000 linked notes instead of 150, says how many are left out, and its lists show 50 notes of a group at a time.
- The program proposes links with a confidence, by meaning when the model is there. You accept one or several in **This week** or with `cli.py proposed_links`, and `connections` shows which links began as a proposal. The setting `auto_link_confidence` lets it link sure pairs by itself. It is off until you turn it on.
- **Settings** shows the summary notes and the newest digest of a project, lists the first lines of its notes as a digest that waits for your yes, and moves all its notes to the trash after a question that says how many. Undo brings them back.
- **Overview** shows the top tags and the connected sources, names the AI client of a group of changes, and lets you read and release a note of the group that is held for review.
- `GET /stats` returns the numbers of the Overview over HTTP. The capsule routes send an `ETag` and answer 304 when nothing changed.
- `actions.py on` runs due reminders, the weekly review and the daily count in GitHub Actions of your private notes repository while the computer is off. It shares one list of jobs with the computer, and a due note becomes an issue. It also saves the notes that you sent from a phone.
- A change can carry an operation ID: `Idempotency-Key` over HTTP, also after a restart, or `second-brain-github/operation-id` in the `_meta` of an MCP call. A repeated request does not write twice.
- Scheduled jobs that were missed run once after the computer wakes up, and two runs at the same moment do not share a job. `reminders.py --status`, `--dry-run` and `--retry JOB` show and repair them, without note text.
- Search by meaning reads long notes in parts, so the end of a long note is found too.
- The vectors for search by meaning are kept in a private file next to the local copy, so a new process does not compute them again. `cli.py disk --clear --apply` and `uninstall` remove it.
- An interrupted read of your notes goes on where it stopped, and changed text in the local copy is fetched again. Without an answer from GitHub, the error says when your notes were last read.
- `reminders.py setup --index` checks the local copy of your notes once a day and fetches damaged parts again.
- `cli.py proposals on`, or a switch in the dashboard, turns large changes by AI clients into pull requests in your data repository: bulk edits, merges, project moves and digests. Merge one to apply it or close it to discard it.
- `cli.py phone_form` adds an issue form to your private data repository, and `cli.py phone_import` turns the issues you write with it on a phone into notes and closes them. `--on` does this whenever the dashboard or an AI client starts.
- `cli.py github_capture` stops with `changed here` when the copied part of a note was edited or its end cannot be found, so your own text is never replaced.
- `cli.py notion` imports the ZIP of a Notion export. A renamed page stays the same note, links between pages become links between notes, and a database becomes a table.
- `cli.py mail` saves chosen threads from exported `.eml` and `.mbox` files, without quoted history, addresses and phone numbers. A later export adds only the new messages.
- `cli.py chats` shows how many hidden, system and tool messages a thread has, never their text.
- A browser bookmark sends the selected part of a page to a small page of the dashboard, which previews and saves it as text by others. Without the dashboard, `cli.py save_page` does the same from the clipboard. Private fields such as `token` are cut from the address.
- Patterns in **This week** compare notes by meaning over 90 days when the local search model is there.
- `maintenance.py`, or `reminders.py setup --maintain`, counts once a day what waits for you and what is new. It changes no note.
- **This week** lists notes that name a later day but have no due date, and projects with enough changes for a new digest. The weekly reminder counts only projects that already have a digest.
- **This week** in the dashboard brings back one note a week that nobody touched for 60 days.
- `setup --recall-in` turns on recall in Gemini CLI, VS Code Copilot, Devin and OpenCode.
- The `repair` command installs the server again for the clients that already use it, without creating a repository.
- `cli.py feed` lets a registered local tool read which notes changed, without note text.
- MCP server that keeps notes in your own private GitHub repository, with the tools `save_memory`, `search_memories`, `update_memory` and `delete_memory`.
- Keyword, semantic and hybrid search. Embeddings run on your computer.
- Local web dashboard with views for memories, tasks and trash: capture, edit, history, undo, and messages for conflicts, missing sign-in and offline use.
- **Overview** in the dashboard: changes by AI tools with a preview and one undo for a group, statistics with a chart and a table, the most recalled notes, and a map of linked notes that zooms and moves with the mouse, buttons or keyboard.
- The task board filters by words, project and tag, hides done tasks and adds a task to a column.
- After saving, the dashboard says where the note went, offers dates from the text and names a similar note. Words such as `#garden` are offered as tags.
- The history of a note in the dashboard names the program that made each change on this computer.
- A note with a damaged date shows "date unknown" in the dashboard, and no longer stops the statistics.
- **Settings** in the dashboard is one place for the theme, unsaved changes, the capture of sessions, projects and backup. A backup of any size can be imported there, with progress. A project can be made before its first note.
- **Change projects** in the dashboard describes, archives, renames and merges projects after a preview.
- The dashboard has a **Refresh** button, reads your notes again when you come back to it, and shows three short hints until you close them.
- Versioned storage format with tags, links, tasks, history and trash. New tools `remember`, `append`, `update`, `set_status`, `forget`, `undo`, `recall`, `get`, `list_recent`, `history`, `list_projects`, `link`, `unlink`, `connections`, `brief`, `resolve`, `move_task` and `get_prompt_capsule`.
- `get_prompt_capsule` says why a slot is empty: `duplicate_slots`, `too_long` and `invalid_entries` name the slots and the note IDs.
- `brief` also says what waits for a decision: old notes, drafts, unconfirmed digests and held notes, and how many notes AI tools changed this week.
- `recall`, `list_recent` and `GET /list` take a date range with `after` and `before`, and `connections` can show one type of link.
- `cli.py recalled` and `GET /stats/recalled` list the notes that `recall` returned most often. The counts hold only note IDs, stay on this computer and stop with `--off`.
- `GET /digest` returns the notes to write a digest from.
- `remember`, `append` and `update` take `volatility`: `durable`, `state` or `volatile`. It decides when `review_stale` asks about a note again.
- `remember` takes `owed_by` and `owed_to`. `brief` lists what others owe you and what you owe, and `resolve` with `received` settles the first kind.
- `append` can set the due date with `when`.
- `find_memories` searches with filters for project, tag, source, status and date, and leaves out words or phrases.
- `bulk_edit` changes the tags or the project of several notes in one commit, and `undo_bulk` takes that back.
- `set_project` gives a project a description, other names and an ID that a rename does not change, and archives it. `bulk_edit` can show a note in several projects.
- Automatic notes that look like orders to an AI, or come in a burst, wait in a queue: `review_held` lists them, and only you can release or reject them, in the dashboard or with `cli.py settle_held`. AI clients cannot add such text with `save_memory` or an edit. `suggest_merges` previews near duplicates.
- `recall` with `as_of` also finds a note that was replaced later, for the days in its validity period.
- `cli.py sources` limits session capture and imports to the sources and projects that you list, after a preview.
- `list_tags` shows tags with their other spellings, and `rename_tag` renames or merges them after a preview.
- `set_repeat` makes a task repeat daily, weekly or monthly in a time zone, and `finish_occurrence` completes, skips or edits one date.
- The link type `depends_on` lets a task wait for another one, and `blocked_tasks` shows what each task waits for.
- A note tagged `search-dictionary` gives the acronyms and synonyms of its project to `find_memories`.
- `find_memories` offers a spelling when no note holds a word, and never uses it by itself.
- `cli.py vault` writes the current notes as a folder of Markdown files with relative links and a manifest of what they cannot hold. The Obsidian import reads them back as the same notes.
- `cli.py calendar` writes tasks with a due date to an iCalendar file, with `--redact` for no titles.
- When GitHub limits an account, every process that uses it waits together: up to 20 seconds, or it stops and names the time to try again. Identical reads at the same moment use one request.
- `cli.py check_cache` compares the local copy of your notes with GitHub, and `--repair` reads damaged or missing files again.
- `cli.py disk` shows the space used on this computer, and `--clear` clears the copy of the current repository after a preview.
- `cli.py drill` restores an export file into a separate folder and compares it, to prove that the backup works. With `--restic` it takes the file from an encrypted restic snapshot.
- `BRAIN_PROFILE` selects a profile with its own repository, account, local copy and settings. `cli.py profile_add` creates one, the tool `identity` names the one in use, and each has its own reminder schedule.
- A server or dashboard that still runs after `uninstall` stops answering and does not write its local copy again.
- `check_links` lists notes without links, links that lead nowhere and `[[names]]` that are not linked.
- `completions` prints completion scripts for Bash, Zsh, Fish and PowerShell, and `help_json` describes every command as versioned JSON.
- The Obsidian import puts folders into projects with `--map`, and its preview shows tags, other front matter fields, `[[links]]` and front matter that cannot be read.
- `move_project` renames a project or merges it into another one. It shows a report first.
- In the dashboard, mark a task as done or snooze it, and review drafts and stale notes in one place.
- `recall` marks unreviewed drafts and puts them after equally good reviewed notes.
- The text of a digest is withheld while one of its source notes is deleted.
- Command line with every memory tool, plus export and import. `list_page` goes through all notes.
- Exports with a checksum, as JSON or JSON Lines. Imports show a preview first and can be rolled back.
- Setup from a copy of the repository for Claude Code, Codex, Cursor and Claude Desktop (macOS), with `doctor`, `dashboard`, `migrate`, `serve` and `uninstall`.
- Opt-in session hooks that recall notes when a session starts and save a short draft when it ends.
- Opt-in desktop reminders for notes that are due.
- Obsidian import from a local vault, with a preview and a way back.
- Digests, stale note review and link suggestions: `digest`, `save_digest`, `review_stale`, `keep` and `suggest_links`.
- Decisions and standing instructions: `record_decision`, `resolve_decision`, `list_decisions`, `calibration`, `add_standing_instruction`, `standing_instructions` and `set_standing_instruction`.
- Dashboard page for open and resolved decisions, where you can record an outcome.
- Read-only memory explorer, `explore_memory`, for clients that support MCP Apps.
- Local HTTP access with a token, for programs that cannot start the stdio server. It is off until you start it.
- **Kind** in the Library has two more choices, **All but tasks** and **All but done tasks**.
- **Statistics** shows how often `recall` returned your notes on this computer, how many notes a newer one replaced, and the tags with 10 notes or more in one project and no digest. `GET /stats` has them too, and `GET /stats/recalled` and `cli.py recalled` have the first two.
- **All settings** and **Capture of sessions** say why they are empty when the first load failed, and are read again when you open the view.
- A session that capture could not save, for example without a connection, stays on this computer and is saved at the next start, after the same checks. At most 20 wait. See [session hooks](docs/hooks.md#when-saving-fails).
- `set_status` and `forget` name in `still_deprecated` the older note that the retired one had replaced, and say how to bring it back.
- `save_digest` refuses unknown keys in `sources` by name, and `recall` no longer says `hybrid` when the search model failed and only words were compared.
- A **Move** menu or a list of tasks to wait for that is open on a task card stays open, with the focus, when the board reads the list again.
- **Needs a look** and `review_stale` notice more notes that went out of date, in English who is employed at what, a job or role at a company and a plan, and in English and Korean an appointment, meeting or deadline that is ahead without a day. Write a person as I, he, she or a relative without the name: a name looks the same as a program.
- Five more settings, with the values of before as their defaults: `snippet_length`, `old_note_days`, `decision_review_days`, `trigger_least_meaning` and `burst_notes`. Only you can change them, and none can turn the hold of a burst off.
- The dashboard also speaks Spanish: choose it in **Settings**.
- `doctor` counts the captured sessions that wait on this computer, and the dashboard says when one waits for you because the answer of GitHub was lost. One that cannot be saved goes after 180 days, and `hooks.log` says so.
- A guide to [erase text from the Git history](docs/erase-history.md) by hand, with what stays anyway and what the program does afterwards. The answer of `purge` and the privacy scan now link it in place of GitHub's guide. (#310)
- When a note is refused only because a long name in it looks like a random token, the dashboard shows that part and lets you save the text as it is, once. Card numbers, labelled passwords and tokens of the formats that the filter knows are not offered when they stand alone or after `_` or `-`. The MCP tools, commands, the local API and imports have no such way. It takes a request with the session token of the dashboard, which another program on your computer could use if it can read it.
- `drill` passes a backup with notes that only the secret filter would keep out of an import, and names them in `import_would_refuse`. The report of an import also shows the project and the day of a refused note.
- **Reminders in this browser**, under Settings in the dashboard, shows due notes as push messages in place of the notification of the system. It is off until you click it, a message says only that something is due, and the push service of the browser's maker carries it, encrypted.

### Changed

- A standing instruction with a common trigger can be resumed in `default` only if it was switched on there before. A tag, an old version, a move through the trash or a stop by an older version after a move is not enough. Give an older one that you edited another trigger.
- The preview of a merge says under `exclusion_spreads` when `hooks.json` excludes another name of the old project, because the notes of the target are then left out too.
- An AI client can no longer change the text of a note that you released when orders stand only in its source or a tag, and none of the other tags or the source either. It cannot bring a version from before the release that holds orders back into use. It also cannot write a line break into a tag, a source or a project name.
- `proposals` and the dashboard name notes with the same text that a merge on GitHub or an import left.
- A synced note or calendar event that the service deleted comes back from the trash with its item. One that you put into the trash stays there, and a date that you changed stays too.
- `set_clear_dates` sets a day only when the line says that there is something to do then, so fewer wrong days get in. Look at the day that the answer names, because some are still wrong. Some good days are only offered now.
- The list of notes that are out of date by their words leaves out fines, licences, riddles, novels and films, and finds more rents, fees, versions, homes and jobs.
- The day of something cancelled and a date in the name of a file, a version or a newspaper are no offer any more. `dentist:2027-02-03` and `bday party June 5` are.
- A question such as "notes from yesterday" gives the period, and a word in single quotes does not.
- The weekly review, the cards for dates and lists of notes with an unknown time zone take less time with many notes, projects and excluded folders.
- Two programs that save search vectors at once, or that have different package versions, keep the results of both. On Windows the later one can still win when they save at the same moment.
- A project name in composed and decomposed Unicode form is one project.
- Every tool except the original four refuses unknown arguments.
- The first search in a session is faster and needs less memory, with the same results.
- Exact word search ignores Korean particles and spacing.
- Searching for the ID of a note, or at least its first 8 characters, shows that note first.
- Hybrid search also uses shared Korean letters and puts weak matches last. `recall` leaves weak matches out, so it can return fewer notes or none.
- The search model is pinned to one revision and loaded from the local cache. A computer with another revision downloads it once, about 530 MB.
- Korean words that the search model splits into syllables, such as 백업, count in search by meaning. Before, they were left out. This repairs a fault and is no clear gain: of 40 Korean questions in other words kept for the final score, 14 were found before and 16 after. Stored vectors are computed again once, at the first search after the update.
- The dashboard waits at most 120 seconds for an answer about one note, then says that the change may have been saved.
- A time that comes twice when clocks go back is refused if it is the second one, and so is a time in the years 1 and 9999.
- In the project `default`, a trigger that is a common word in capitals, such as `IT`, matches only capitals.
- While the search model is missing, damaged or cannot be loaded, search matches words only. `recall` returns the mode it used and, after a failure, the reason. `search_memories` in semantic or hybrid mode then returns notes without `similarity`, and reports an error only when nothing matches. A damaged model is downloaded again.
- In the versioned format, `delete_memory` moves a note to the trash instead of removing it.
- On the command line, `delete_memory` needs `--yes` in the original format, which has no trash.
- Undo of a renamed, merged or deleted project `default` is no longer refused because one standing instruction has a common trigger. That one comes back switched off, and the preview says so. Notes that were only added to a project come back from the trash in their place after two undos in a row.
- A project in the archive stays there when it is renamed in more than one commit, as with more than 500 notes. Before, its notes showed in every search afterwards. Between the commits of a rename or its undo, both names now count as archived, and as left out when `hooks.json` names an earlier name.
- The undo of a rename, merge or deletion leaves alone what another computer moved at the same moment, and an undo in several commits brings back as many notes as the preview says.
- After a lost answer, the dashboard offers Undo only for its own edit, and not for the same edit of another device.
- An update whose answer was lost is stored once, also when the cache folder cannot be written and the dashboard restarts. The record of the try is then in `~/.second-brain-github/operations`, without note text.
- A `move_project` that was cut off before an update of the program goes on when it is sent again with the same operation ID.

### Different from the original four tools

- `update_memory` with an unknown ID says "Memory not found", even if another note already holds the text.
- `save_memory` refuses text that looks like a secret, and project names over 200 characters.
- The versioned format refuses notes over 100 KB.
- Validation messages are different.

### Fixed and improved

- Setup recognizes its own hook when it is written with other quotes or with variables or a program that you put in front, and says where the file from before is when such a hook also held another command. A comment with the same words no longer stops setup or uninstall. A settings file on one line stays on one line, and a Cursor hooks file that was `{}` is `{}` again after uninstall. A folder that is a link to a missing folder is named for each client, also in `doctor` and the dry run. It stops setup only for a client that you use. `profile` leaves out recall and capture when it cannot read them, and setup then keeps the choice of that computer.
- On Windows, the reminder command that `reminders.py setup` prints for a profile names its cache folder. A command above 261 characters, which Windows may not take, leaves out the usual folder and is refused when it is still too long. Not tried on Windows yet.
- In a profile, setting the source rules back in the settings gives the default, every source, and no longer the rules of the base profile. A mistake in the common `hooks.json` beside a readable list of exclusions no longer stops a profile that has its own. The settings say why a project with an earlier name of another one is left out, name a folder in the place of `choices.json` or `search.json`, and say when a new number is looser than the default while its file cannot be read.
- An OpenCode session that goes on after it was saved no longer drops what came later: it goes into a second note that starts with `Later messages`.
- A note that you kept from **Needs a look** or with `keep` stays kept after an undo of a later change, a restore from the trash and more changes than the history holds.
- `recall` with `as_of` no longer returns a replaced note that you also deprecated.
- Proposals say when they got more commits, a force push or another base after they were proposed, and `merge`, `pick` and `again` stop then instead of taking what you did not see. They need `--commit` with the commit that the list or the preview named, and take no other one.
- While proposals are reviewed, a refresh of the dashboard no longer reads all notes a second time to find equal ones.
- A project rename that stopped halfway keeps its archived notes hidden when the new name was renamed again. A page that lost the answer to a commit asks for a new preview, and the message that refuses a name says to which name the rename was going.
- In Korean and Spanish, the dashboard and the page that saves a web page now translate the errors with a fixed text too, and the reasons why an import stopped or notes are refused.
- A proposal whose branch was changed is also refused for a trash time that no tool writes, a field that is set to null and a link that is there twice. **Changed by AI tools** reads every entry of a note, not only behind a recent last one.
- In a profile, a `hooks.json` that you changed by hand takes no exclusion of the common file out, so one that you had taken out before counts again once. It also counts again once after the update, and what waits from such a project is neither sent nor deleted until you decide.
- A captured session that waits on this computer follows its project after a rename. If a new project uses the earlier name by then, you decide about sessions from before it. (#212)
- A captured session whose note you deleted for good is not saved again by itself when it goes on in a fork of OpenCode or without the record on this computer. It waits for your decision, and a fork saves only its new messages. Run setup again for OpenCode. `docs/hooks.md` names the cases that are not noticed. (#244)
- A saved session that goes on where its local record is missing no longer loses what is new. The new messages wait for your decision in the dashboard. (#268)
- A session of Claude Code, Codex or Devin that goes on after it was saved keeps what is new as a note of its own, as one of OpenCode does. (#271, #276)
- A session that waits is no longer deleted when one of its folders cannot be read. It waits until the folder can be read again, and `hooks.log` and the dashboard name the folder. Before, one such session could also hide the whole list of captured sessions. (#285)
- A session could be sent although you had excluded its project: when saving it failed, its folder, repository or link was removed while it waited, and you excluded the project only after that. A short excerpt then went to your own memory repository as a draft. This was so since sessions wait on this computer (commit `a66ede2`, 1 January 2027). Now the paths and names of a folder are noted when the session ends. Sessions that wait from before the update have none, so while anything is excluded, the dashboard asks you about each of them. (#296)
- A Cursor or Devin session that waits is no longer deleted when it goes on in a folder that is gone. If nobody can tell whether a session is excluded, the dashboard names the folder and asks you. Such sessions have a limit of 20 of their own, and the list says why one cannot be saved now. What waits of a Cursor session also stays while its transcript cannot be read. (#296)
- Four more ways are closed in which an excerpt of a session in an excluded folder could go to your own memory repository as a draft. They are older than this version. (#309)
  - A Claude Code, Codex or Devin session ended again after its folder, such as a worktree, was removed and another repository appeared at the same path. The paths and names of the folders of each ended session are now kept for 180 days, without any text. What an earlier end took there is left out, and the dashboard asks you about the rest.
  - The folder was excluded while the session was being saved, also when its file had gone by then.
  - The folder was opened through a link that leads to another link, and only the one in the middle was excluded. A target with `..` after another link is followed as the system does.
  - The folder was opened through a link inside an excluded folder that leads out of it.
- Excluding one project no longer drops what Devin kept of another one in the same session. A session of which nobody can tell whether it is excluded comes to the dashboard also when the settings of the client hold no `end` hook, so the next end no longer writes over it. (#309)
- With Python 3.13 or later, an excluded folder that is a link which cannot be read is refused, as before with 3.11 and 3.12, and the message names it. Until now it excluded nothing, without a word. A session in a folder behind such a link waits. (#282)
- With Python 3.11 or 3.12, a link that cannot be read inside an excluded folder, such as `/proc/1/cwd` when `/` is excluded, no longer stops the hooks and the settings with an error. (#280)
- One moment in which nobody could tell whether a folder is excluded, such as a `hooks.json` that was not valid, no longer ends the capture of a whole Cursor or Devin session. The next event asks again, and nothing is sent until it is sure. (#313)
- A session that waits for your decision and goes on no longer adds an entry to the list at each end. The new part goes into the open question, and your answer counts only for the text that you saw. (#313)
- An OpenCode session with very long messages, such as a pasted log, no longer loses the other messages too. (#313)
- When Cursor sends the event of one turn twice, the second one no longer counts a message from a turn that had no event, which could be in an excluded folder. (#352)
- A Cursor session that goes on after it was saved, discarded or put to you as a question is captured further, as with the other clients: only its new turns, and only once. (#351)
- When the record of a Cursor, Claude Code, Codex or Devin session is gone and captures are reviewed first, the question says that some of the text may be saved already. The count of messages of a decided Cursor session is removed after 180 days. (#362)
- The list of captured sessions that wait for review shows the folder of each and why it waits. A project name that is excluded while a session is being saved counts for that session too. (#259)
- An exclusion of an earlier name of a project is kept in more places. While it is in doubt, no waiting session goes because more than 20 wait. The list of captured sessions says that such a session cannot be saved, and why, instead of offering it. The same holds when any folder of a Cursor session is excluded, not only the first one. What a Devin session has kept on this computer goes at once when you exclude its project or folder. The list of source rules no longer names the project. Apart from that, `hooks.log` of a profile names the shared `hooks.json` that has to be mended.
- A digest whose source changed, was marked wrong or is gone can no longer be confirmed, also not in the project summary or with `set_status`. The project summary says so. A confirmed one stays, and the summary says that recall leaves it out. (#287)
- The [comparison with the upstream project](docs/upstream-parity.md) also covers its release 4.2.8, and counts what is covered anew.
- `calendar_import`, `mail`, `obsidian` and `notion` no longer save again by themselves what you deleted for good. They name it, and `--include-deleted` saves it. (#288)
- An import that asks about deleted notes stops at once when GitHub refuses the sign-in, and never reads an empty answer as "not deleted". It ends with exit code 3 when it left a deleted note out. A second Obsidian file with the text of a deleted note stays out too, and a link to a left-out Notion page works again when the page is saved. (#298)
- The project summary says when a digest is left out because its source is in the trash or missing. It was silent before.
- The same search on the same notes gives the same order in every run. Until now two notes that matched the query almost equally could swap places from one run to the next. (#297)
- Before you choose a language under **Settings**, the dashboard follows the language of your browser: Korean, Spanish or English.
- The dashboard no longer loses a click because an answer draws the page while you press. **Change projects** shows a project that arrives while it is open, and saving or discarding one captured session keeps what you shortened in the others.
- What you set up on a page of the dashboard stays when an answer draws it again: text typed in another setting, lists opened with **Show more**, and the focus in the weekly review. Of two summaries of a project the newer one stays. (#316)
- Lists outside the search come in the same order in every run: what stays after an import is taken back, the projects that a move names, and the reason why a proposal is refused. A list that is cut names the same notes each time. (#307)
- On a very small screen, or at 400% zoom, the message at the bottom of the dashboard no longer covers the text field that you are in. (#314)
- When the summary of a project leaves out a digest, **Reject the one left out** moves a proposal to the trash, and the digest shown instead is called an older one. The guide says how to import again only one Obsidian file that you deleted for good. (#303)
- On a low screen a notice no longer hides the end of a text field that gets the focus, and a settings form whose button has the focus shows a value that changed elsewhere.
- `recall` tells your AI client to search again in other words, or in the other language of your notes, when nothing fits: on 60 made-up questions in another language than the note, a translated second search found 50 in the first 5 results instead of 11, but that is the best case, and no real client was tested ([numbers](docs/search.md#searching-a-second-time)).
- Small things in the project summary, the settings and the notices: the page names the period of a digest that is left out, finds a usable digest behind any number of those, and rejects none that changed elsewhere since it was shown. A setting that was refused keeps the focus, and a long notice on a low screen scrolls inside instead of covering the field.
- The demo shows a change by an AI client that you can take back, and a captured session that waits for your review. It says that it matches words only, and it starts also when `BRAIN_PROFILE` is set. The dashboard says that the search model is being downloaded only while it is, and shows the hint about whole questions once the model is ready. (#338)
- The Overview reads **Changed by AI tools** again after you change a note in its window, such as with **Restore this version**. It showed the old text and its **Undo** until the next refresh. A preview of a project delete that names notes in the way is read again after such a change, too.
- Notes and search results start higher on the page: an empty task box takes one line, the small tools below the search share their rows, and on a phone the filters take less room. After a search the page shows the first result, or that there is none, together with the search field.
- Enter held down on the Save button of a setting asks a question that was cancelled only once, and a newer notice keeps the focus of somebody who reads the older one.
- The review of a captured session has a second button, "Save and accept", so that what was read there is not reviewed again. "Save as a draft" stays the first one. The window of a draft offers "Accept" too. After a save the notice names the project and offers "Open it" and "Undo". The box below the form comes when it has more to say or to ask, and stays with the library. The question about a date in a note quotes whole words.
- The first note in an empty library shows in the list right away, not only after the page is opened again.
- Undo right after a save says that the note went to the trash. An Undo that failed can be tried again from the same message.
- Ask has the project chosen when there is only one. Without a project it says itself what is missing, and why.
- Settings say whether an AI client has the hook that captures sessions, and how to turn capture on. They name Library as the place where the sessions wait.
- A switch in Settings keeps its place and the focus when it is changed. Undo says that a note is in the trash also when the answer to an earlier Undo was lost.
- What you type in the review of captured sessions, or in the list of projects to leave out, stays when an answer comes meanwhile, with the cursor and with Korean that is being composed.
- Who types on while a note, an update, a task or a project is being saved keeps that text in the field. Only what was sent is saved, and after an error the message says whether the first part was saved. (#371)
- A part of a search that you are changing stays when the answer to another change arrives. (#371)
- When an answer draws a list again, the focus stays on the same button. Before, it could go to the **Close** or **Remove** of another line. (#371)
- A day that is said to repeat after it, as in "일요일마다" or "Sunday every week", is no longer offered as a due date.
- On a narrow screen the form for a new note is one line, **Write a memory**, in every view but the Library, so that the view itself is in sight. It opens with a tap and stays open while something is in it. (#379)
- Times in the dashboard are short everywhere, without seconds and the time zone, also for a session to review. (#382)
- In the Korean dashboard a particle is joined to the English word, number or value before it, such as "GitHub에". (#381)
- A backup file that you choose in **Settings** before the first list of notes has come is read, and after an error the same file can be chosen again. (#397)
- The notice of something that was saved keeps its **Undo** when the answer of an older refresh, saved search or question comes. (#400)
- **Keep in this browser and send later** goes away while the text is saved again, so that an older text is not kept beside it, and it says when you changed the text meanwhile. (#401)
- Leaving or reloading the dashboard asks as long as a change is not saved, also when several wait, such as two cards moved one after the other. (#402)
- When a captured session goes on while you review it, the page says that its new part was added only when it stands there. Until then it says that it is being read. (#404)

### Security

- Merging two projects no longer makes an outdated digest current when its source was moved to the other project before. Its text could then show notes that you had put away.
- One check decides for every way in whether a text may be saved, waits for you or is refused. Decisions, standing instructions and digests of an AI client wait in a burst too, and a client cannot change the text of a note that you released with an order in it. The search also reads full-width letters and words split by invisible characters.
- The page shows no text of a held note outside the queue and the trash, and marks text by others in links, versions, titles and maps.
- Saving rejects text that looks like a credential or an identity number.
- The check for secrets also finds a value after an option such as `--password` or `--token`, and inside a tag such as `<password>`.
- A proposal can no longer date a move to the trash far in the past, which skipped the wait of the retention period.
