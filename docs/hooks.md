# Session hooks

`hook.py` connects a session in Claude Code, Codex or Cursor to your memories. [Other clients](#gemini-cli-vs-code-copilot-devin-and-opencode) get a part of it. It has two parts. Both are off until you turn them on, and you can use either one alone.

**Recall sends your notes to the AI provider of the client at the start of every session.** Leave a project out if its notes must not go there.

| Part | Event | What it does |
| --- | --- | --- |
| Recall | `start` | Gives the model overdue items, items due within a week, open tasks and up to 5 notes for the current project. At most 6,000 characters, or [less](#a-token-budget-for-each-client). |
| Capture | `end` | Saves a short extract of your last 3 messages as a draft. |
| Capture | `stop` | Cursor only, and needed there. Remembers after each turn which project the conversation is in. Saves nothing. |

## See what recall would send

**Settings** in the dashboard has **Automatic recall**. Choose a client and type the full path of a folder, and it shows the exact text that a new session there would get.

- The hook and this preview use the same function, so the text is the same as long as your notes, settings and the date stay the same.
- It works while recall is off, and says whether the settings of the client hold the hook. It starts no client, sends and changes nothing, and writes no text of a note to a log.
- It uses the repository and the profile of the dashboard. A hook that was set up with others reads those instead.
- A folder that gives nothing says why, for example because you leave it out. It never names or counts the notes that are left out.
- The hook stops after 5 seconds, and the preview does not. With a slow connection a session can get nothing although the preview shows a text. `hooks.log` then says so.

## Keep one note out of recall

Open a note in the dashboard and press **Make manual only**. Automatic recall then never sends it, also not as a task, as an item with a date or through another project that it belongs to.

- **Searches and reads still find it**, yours and those of an AI client. To keep a note away from AI clients, this is not enough.
- New digests, also those that the dashboard writes, do not use the note. A digest that was written from it before stays out of automatic recall while the note is manual only.
- The mark stays when the note is edited, moved, undone, restored from the trash, exported or imported. Only you can change it, in the dashboard. It is no edit, so **Undo last edit** does not take it back.
- When you turn it off, the exclusions of folders and projects count as before.
- A copy that you [share](share.md) into another repository does not have the mark.
- **Update all your computers first.** A version before this one does not know the mark, so its recall still sends the note, and it cannot import an export that holds the mark.

## A token budget for each client

```sh
.venv/bin/python src/cli.py settings recall_budgets --add claude:1500
.venv/bin/python src/cli.py settings recall_budgets --remove claude:1500
```

The same setting is under **Settings** in the dashboard. A budget is 200 to 12,000 tokens, and without one nothing changes. The limit of 6,000 characters always stays.

- **The number is an estimate.** No client tells how it counts, so this counts rather too many: two tokens for a Korean syllable, one for about three letters of English, and one for each digit, sign and line break. It was not compared with the tokenizer of any client.
- The heading, the labels and the line breaks count too.
- Entries stay whole and in their order: overdue, due, open tasks, then notes. The first one that does not fit ends the text. If not even the first fits, nothing is sent.
- The preview shows the estimate and how many entries did not fit.
- The budgets are in `recall-budgets.json`, for each [profile](cli.md#profiles-for-several-accounts) its own. If the file is damaged, recall sends nothing and `hooks.log` says so.

## What capture saves

- Only text you typed. Assistant replies, tool output, code blocks and text added by the client are left out.
- A message that contains a tag such as `<button>` is left out as a whole, because clients add their own text in tags. This also keeps recalled notes from being saved again.
- **Text you paste without a code block counts as typed text.**
- Each message is cut to 500 characters. A message longer than 20,000 characters is left out, because it is nearly always a pasted file. A session with less than 100 characters is not saved.
- A message in which a known secret format is found, such as a token, a private key or a card number, is left out as a whole.
- **Unknown formats are not recognized**, for example a password without a digit. Do not rely on this check.
- **Names, phone numbers, email addresses and other private facts are saved** if you typed them.
- Each session is saved once. If you resume a saved session, later messages are not added. OpenCode is different, see below.
- If saving fails or is stopped halfway, the next end of the same session tries again. After a forced stop this works from 2 minutes later. Otherwise the extract [waits on this computer](#when-saving-fails).
- Codex also ends a session when you archive or delete a conversation. **A conversation you delete there can still be saved here.**

Saved extracts have the tag `auto-capture` and the status `draft`. Recall shows them after your own notes, marked as unreviewed drafts. Use `set_status` to keep one or `forget` to move it to the trash. **Git history keeps the text after you delete it.**

Capture needs the current storage format. If your repository uses the original format, set `BRAIN_REPO` and run this in your `second-brain-github` folder first. The first command only shows what would change.

```sh
node bin/second-brain-github.js migrate
node bin/second-brain-github.js migrate --apply
```

## When saving fails

Without a connection, or when GitHub refuses, the checked extract stays on this computer and is saved later.

- **What:** the same text that would have been saved, with the project, its folders and the names and paths by which an exclusion can cover them, the client, the time, and the repository and account it was meant for. Never the transcript or a message with a secret.
- **Where:** one `.unsent` file for each session in `~/.second-brain-github/hooks`, or in the `hooks` folder of the profile, readable only for your account. The file is there during every save and goes when the save is done.
- **When it is saved:** a separate program tries again at the next `start`, and after the next session that was saved. Recall does not wait for it. It also tries again after GitHub refused a save. A session that was refused before comes last, and after three refusals in a row the rest waits for the next time. So a session that GitHub always refuses does not hold up the others.
- **Under which name:** if `projects` in `hooks.json` gives the folder another name by then, the session is saved under the new one. An exclusion of either name counts, and so does a rule in `sources.json` that does not allow the new one. If `sources.json` allows only the new name, the session waits for your decision in the dashboard, and `hooks.log` says so.
- **After a rename:** a session that waits follows its project when it is renamed on the page or with `move_project`, and an exclusion of either name counts. It keeps waiting, and `hooks.log` says why, while the rename has not ended, or while the new name is archived or belongs to an excluded folder. If a new project uses the earlier name by now, a session from before that waits for your decision, and a later one is saved under the name.
- **A rename on another computer:** it is followed only for a project that was set up with `set_project`, because only that keeps the earlier name in the repository. For other projects, a rename that was proposed for review is not recorded here either, and the session is saved under the earlier name.
- **A deleted project:** its waiting session is saved under the old name, and the project is there again.
- **Another name for the folder:** if `projects` in `hooks.json` gives the folder a new name and the project was renamed too, only the name in `hooks.json` and the names of that project are checked: excluding the project's new name alone does not leave the session out. The name that the session had when it ended counts too.
- **An alias that you typed yourself** counts as a rename for a session that waits, but not for one that is saved right after it ends.
- **The list of sessions that wait for review** shows the folder of each and why it waits. A session of a renamed project keeps its earlier name there until you save it. If another name of its project is excluded, the list says so and offers only to discard it. A Cursor session that an earlier version put there knows only its first folder, so check it yourself if another folder of it is excluded.
- **What is checked again:** secrets, excluded projects and folders, and `sources.json`. If one of them now forbids the session, the file is removed and nothing is saved, also when it waits for another repository or account. An exclusion that you add in the dashboard removes it at once. That is not so for an earlier name of a project: a session that waits to be sent is then deleted at the next try, and one that waits for review stays until you discard it. If you turned on review since then, the session waits for your decision.
- **What waits longer:** a session for another repository or account, and one of a client whose settings file in the table under [Registration](#registration) no longer holds the `end` hook, also if you registered it in another file.
- **How long:** until it is saved, for at most 180 days. An older one is removed after one more try, but never because GitHub could not be reached. One that waits for another repository or account, or for a hook that is gone, is removed at that age without a try. One that cannot be checked at all, for example because the `.git` of its folder is damaged, stays longer and goes only by the next limit. `hooks.log` and the dashboard name that folder, and the session goes on by itself when it can be read again. This is also so when a Cursor or Devin session goes on in such a folder. If nothing is excluded, no session waits for that. At most 20 sessions that can be sent wait, and the oldest go first. Those of which nobody can tell whether they are excluded are counted apart: at most 20 too, also the oldest first and without a limit of days. That is a folder that cannot be read or [is gone](#when-a-folder-is-gone). Neither kind takes a place of the other. One that waits for a reason that `hooks.log` names, or only in doubt, is not counted and does not go for its age or the number. Only GitHub knows the earlier names of a project, so while a name in the exclusions is in doubt, no session goes for the number. `hooks.log` names the day of each session that is removed for its age or for the number. A session of OpenCode that is removed so can still be saved when it goes on or is forked, unless GitHub may have it already. `setup --no-capture` removes the files of the clients it turns off. Uninstall counts them, and deletes them only if you answer yes to its question.
- **When the answer of GitHub was lost:** the next try looks whether the note arrived. If it is there or in the trash, nothing is saved again. If not, it never arrived or you deleted it for good. Nobody can tell which, so the session waits for your decision in the dashboard, as under [Review before saving](#review-before-saving), also with review off. The dashboard says so at that session.
- **How many wait:** `node bin/second-brain-github.js doctor` counts them for all profiles, and those that were removed as far back as `hooks.log` goes.
- **With a full disk** the session is saved as usual, but no copy waits if that fails. `hooks.log` says so.
- **After a forced stop** a temporary file named `tmp` and 8 more characters can stay in the same folder. It can hold the same text, and the next `start` or save removes it once it is a day old.

### When a folder is gone

A folder of a session that waits can be gone, such as a removed worktree or a disk that is not plugged in.

- **Nothing is excluded:** the session is saved as usual.
- **Something is excluded:** the exclusions are compared with the paths and names that the folder had when the session ended, also those of its repository, of the repositories around it and of the links to it. If one is excluded, the session is removed, else it is saved. They count too when another folder has taken the place of the one that is gone by the time it is saved.
- **Moved or renamed after the session:** a repository is known here only by its old path and name. Exclude the old ones too while a session of it waits.
- **Nobody can tell:** sometimes these are not known. An earlier version did not note them, so each session that it kept counts here while anything is excluded, also when its folder is still there. So does a Cursor or Devin session that went on in a folder that is gone. So does a session whose folder goes while it ends, and one whose record below is damaged. Then the session waits for your decision in the dashboard, which names the folder. Save it only if it does not belong to what you left out.
- **When the session ends again:** the client can hand over the same messages once more, also those of a session that was removed here. So a `.was` file for each session keeps these paths and names, without any text. They count at each later end of the session and of a fork of it. If a folder was an excluded one before and another one has its path now, nobody can tell which messages were typed in which. The messages that an earlier end took are left out, and the rest waits for your decision in the dashboard, which says so. Read it before you save it. What you type in a folder that was never an excluded one is saved as usual. The file goes 180 days after the last end, and a session of before this version has none until it ends again. It names every folder that the last 4 MB of the session name, not only the one where it ended, and it is written at every end, also in an excluded folder. Only the last 10 folders are looked at, so that the client does not wait. The others count as not known, and so does one that is gone by then or when the time of the hook is over. If the session cannot be read or the file cannot be written, such as with a full disk, an empty one stays, `hooks.log` says so, and the session waits for your decision while anything is excluded.

## After a note was deleted for good

A session can go on after you [deleted its note for good](cli.md#empty-the-trash), also in a fork or on another computer.

- **How it is noticed:** this computer keeps a record of each session it saved. Without it, one more request asks GitHub whether the file of the note is in the Git history. If it is there and the note is not, nothing is saved, and the session waits for your decision in the dashboard, also with review off. You see what is new in it and can remove the rest.
- **A damaged note file is no deleted note.** If the file of the note cannot be read, the session waits on this computer until you mend it, and `hooks.log` says so once.
- **With a full disk**, when the session cannot be kept for your decision, `hooks.log` says so, and the session is tried again when it ends another time.
- **No mark stays for a deleted note.** The file name of a captured note comes from the client and a hash of the session ID, never from the text. Only the Git history still has it, and that has the text too.
- **A fork in OpenCode** saves only the messages that the session it came from did not save before. If this computer has no record of that session, it asks GitHub in the same way. Run setup again after the update, because the plugin of an earlier version does not name that session.

The text is saved again in these cases, because nothing tells that it was deleted:

- The note was captured by a version before this one, and the record on this computer is gone.
- The Git history was erased together with the name of the note's file, which [our steps](erase-history.md) keep, or the notes were moved to another repository, and the record is gone.
- A fork on another computer, or after 180 days, holds messages from a note that starts with `Later messages`. A name for that note could only come from its text, and a short text could be guessed from it.
- A fork in Cursor or Devin, or one in Claude Code or Codex whose transcript does not name the other session. The hooks do not know where it came from.
- The repository has the original format, without a trash and a file for each note, and the record is gone.

If that happens, delete the note again. To keep a project out for good, [leave it out](#leave-projects-out).

## When a saved session goes on

What is new in a saved session becomes a note of its own that starts with `Later messages`, when the session ends again. This computer keeps a list of hashes of the messages that it took, so this asks nothing and the first note stays as it is. It holds for Claude Code, Codex, Cursor, Devin and OpenCode.

- A session that was only opened again makes no note. Less than 100 characters wait until there is more. If the session never goes on, they are not saved.
- What you discarded or deleted for good is on the list too, so it does not come back. A message with the same words as an earlier one of the session counts as taken.
- **Forks in Claude Code and Codex** leave out what the other session took, if the transcript names that session. We know the field of Codex from its source code. For Claude Code it was not checked with a real fork. If it is not named, the fork can save the last messages once more.
- **Devin** names no transcript, so a short new message stays in the `.prompts` file until the next end or for a week. When you exclude its project or folder, the file goes at once.
- **Scripts** that go on with one session again and again, such as with `--resume`, can make a note for each run with a long prompt. That was not tried. Leave such a project [out](#leave-projects-out) if you do not want them.
- **Cursor** names no folder in its transcript, so the `stop` after each turn has to go on telling it. The [rules for a Cursor conversation](#sessions-that-move-between-projects) hold for the new turns too: after one turn without its event or in an excluded folder, nothing more of the session is captured, and what was saved or waits stays as it is. A session that an earlier version saved is not captured again, because that version removed the count of its messages. The count of a session that was saved, discarded or put to you as a question goes 180 days after its last turn, and then nothing more of it is captured either.
- **Sessions saved before this version** have no such list. They are treated as in the next part.

## When a saved session goes on without its record

The record of a saved session is missing on another computer, or after the folder `hooks` was cleaned up. If its note is in the repository, the hooks compare the last messages with it, with its earlier versions and with the later parts of the session.

- If the notes hold all of them, nothing is saved again.
- If not, the first message that they do not hold and all that follow it wait for your decision in the dashboard. They are not saved by themselves, because a later part that you deleted for good looks the same as new text. What you approve becomes a note of its own that starts with `Later messages`.
- A long message that is saved already is left out also behind a new one. A short one is shown, because it can be a new answer with the same words.
- The same happens when a damaged note file was mended and the session went on meanwhile, and when only the list of taken messages is gone, for example after 180 days or for a session from before this version. If its note is not in the repository then, the session waits for your decision too, because it may have been deleted or left out by a rule. Here a short new message is asked about as well: this end starts the list anew, so the message would be lost.
- If you shortened the first text of a session before you saved it from the review, the part you took out is asked about once more. Of a later part it is not, as long as the last three messages hold all of it.
- A message of which no version of the note holds the exact words counts as new, for example after many changes or when the note was merged into another one. If you discard it, this computer does not ask about it again.
- As in every note, only the last three messages are looked at. A message that only repeats an earlier one, with nothing new before it, counts as saved.

What is not saved:

- **Cursor:** without its record nothing shows in which folder the messages were typed, so the session is not saved any more.
- **After you discarded a session or while it waits for you:** if the list of its messages is gone, its next end saves nothing, and `hooks.log` says so. What comes after that is saved.

## Review before saving

Add `"review": true` to `~/.second-brain-github/hooks.json`, or turn it on under **Settings** in the dashboard. A finished session then waits on this computer, and nothing goes to GitHub until you decide.

- The dashboard shows the project, the text and how many messages were left out because of a possible secret. You can shorten the text, save it as a draft, save and accept it in one step, or discard it. The left-out messages are not stored anywhere.
- A session that waits, was saved or was discarded is not captured again when it ends another time. Only [what is new in it](#when-a-saved-session-goes-on) is.
- **One question for each session:** when a session goes on before you answered, its new part is added to the text that waits. An answer counts only for what the page showed you. If a part came in between, nothing is saved or discarded, and the page shows the text again with the new part. What you shortened stays. After your answer, only something new makes a new question. A part that waits for another reason or under another project has its own.
- The waiting text is in `~/.second-brain-github/hooks`, readable only for your account. It stays there until you save or discard it, without a time limit. Only those that wait because [a folder is gone](#when-a-folder-is-gone) have a limit of number.
- **Discard and never capture this project** adds the project folder to `exclude`. The same place lists the exclusions, and you can add or remove one.
- Versions before this option refuse the key, so they recall and save nothing. `hooks.log` says so.

## Gemini CLI, VS Code Copilot, Devin and OpenCode

Turn recall on with `setup --recall-in gemini,copilot,devin,opencode` (any of them), and capture with `setup --capture-in devin,opencode`. `setup --no-recall` and `setup --no-capture` turn a part off everywhere. Setup does not add the memory server to these clients. Recall sends your notes to the provider of that client.

| Client | Recall | Capture | Settings file | Documentation read on 2026-12-31, for Devin and OpenCode on 2027-01-01 |
| --- | --- | --- | --- | --- |
| Gemini CLI | `SessionStart` | not supported | `~/.gemini/settings.json` | [hooks reference](https://github.com/google-gemini/gemini-cli/blob/v0.74.1/docs/hooks/reference.md), release v0.74.1 |
| VS Code Copilot | `sessionStart` | not supported | `~/.copilot/hooks/second-brain.json` (or below `COPILOT_HOME`) | [hooks](https://code.visualstudio.com/docs/copilot/customization/hooks), dated 12/15/2026, and the [GitHub reference](https://docs.github.com/en/copilot/reference/hooks-reference), no version stated |
| Devin | `SessionStart`, and `UserPromptSubmit` after a `PostCompaction` | `UserPromptSubmit`, `SessionEnd` | `~/.config/devin/config.json` | [lifecycle hooks](https://docs.devin.ai/cli/extensibility/hooks/lifecycle-hooks), no version stated |
| OpenCode | `session.created`, `session.compaction.ended` | see below | `~/.config/opencode/plugins/second-brain.js` (or below `XDG_CONFIG_HOME`) | [server plugins](https://opencode.ai/docs/build/plugins/server/) and the [source of release 2.7.0](https://github.com/anomalyco/opencode/blob/v2.7.0/packages/schema/src/session-event.ts) |

- **No capture in Gemini CLI and Copilot:** their pages do not describe the format of a transcript, so there is nothing that could be read safely.
- **OpenCode** has no command hooks, so setup writes a small plugin that starts `hook.py`. It adds the notes to each new session, and again after a compaction, with `ctx.session.synthetic`. It does not start an answer. Subagent sessions get no notes and are not captured. Your first message does not wait for the notes, so a message sent at once may be answered without them.
- **When OpenCode saves:** OpenCode has no event for the end of a session. A session is saved when it was quiet for 30 minutes, when you archive it, or when OpenCode unloads the plugin, for example at a normal exit or a reload. If the session goes on after that, what came later goes into a second note that starts with `Later messages`. The first note stays as it is. Without the list of what was saved, the new messages [wait for your decision](#when-a-saved-session-goes-on-without-its-record). As in every note, only the last three messages are kept, and very short ones wait until there is more. A fork saves only what the session it came from did not save, as [described above](#after-a-note-was-deleted-for-good). A session that you delete before is not saved.
- **Text that counts as typed in OpenCode:** the user messages of the session. Text that a command or another plugin sends as your message is among them, because OpenCode does not mark it.
- **A session that moved to another folder** in OpenCode is not saved, because its messages name no folder.
- **When Devin saves:** its events name no transcript. So each prompt is checked at once, and only what capture would save of the last 3 messages stays in `~/.second-brain-github/hooks`, readable only for your account. A message with a secret is never written. The file goes when the session ends, except for what is too short yet [in a saved session that goes on](#when-a-saved-session-goes-on), or when you use `--no-capture`. If Devin reported no end, the next session of any client with these hooks removes it once it is a week old. Uninstall names what is left and asks. Cloud sessions of Devin report none, so they are not saved.
- **Devin and excluded folders:** after one event in an excluded folder, the whole session is never saved, as in Cursor.
- **Devin after a compaction:** its pages name no way to add notes at that moment, so they come with your next prompt. For this, recall also runs a short program at every prompt, and capture runs another one.
- **Devin** also reads the hook files of Claude Code. Our Claude Code hook stays silent there when the event names no transcript, as in the documented input of Devin, so nothing is recalled twice.
- **Copilot:** the CLI and the app of Copilot read the same folder, so they recall as well.
- **Comments:** setup does not edit a settings file with comments. Add the hook by hand there.
- **Not tried with the real clients.** The tests use example events that were built from the pages above and, for OpenCode, from the source of release 2.7.0. They were not recorded with the programs.
- **Without a hook**, add the memory server by hand (see the [README](../README.md)) and ask the client to use `recall` when a session starts.

## Leave projects out

Create `~/.second-brain-github/hooks.json`. The list applies to the automatic recall and capture of these hooks. The `recall` tool and the other search tools still find notes of these projects when a client calls them.

```json
{"exclude": ["project-name", "~/work/client", "/absolute/path"]}
```

- **A path** starts with `/` or `~`. It also covers every folder inside it, and a symbolic link inside it that leads elsewhere when the client reports the folder by that link.
- **A name** has no slash. It covers the project with that name, its linked worktrees and the repositories nested inside it. For a worktree of a bare repository, use the name of the bare repository, with or without `.git`, or of the folder that holds it. The name of a symbolic link works only when the client reports the folder by that link, or by one that leads to it. The full path always works.
- **A name does not cover a parent folder that is not a Git repository.** `"client"` does not exclude the repository `client/acme`. Use the full path, such as `"~/work/client"`.
- Upper and lower case are treated the same.
- **An earlier name still counts.** If a project that was set up with `set_project` was renamed, also on another computer, an exclusion of its old name or of an alias leaves out the project under its new name too. To use it again, remove that entry.
- **An excluded folder covers every session in it.** A note can also belong to a project that has no session here. To leave such notes out, recall looks for the projects in the excluded folder:
  - It knows every folder directly inside, and Git repositories further down. **Exclude a project without Git further down by its name.**
  - It looks through 2,000 folders and 12 levels. Hidden folders, `node_modules` and what is inside a repository are not searched. If there is more, the disk is too slow or a folder further down cannot be read, `hooks.log` and **Settings** in the dashboard say so. Such a closed folder is left out by its name, but the projects in it are unknown. Exclude them by their names.
  - **A folder that this file names itself and that cannot be read, or not in time, never counts as allowed.** Until this program may read it, recall is empty in a project that has a note which also belongs to another project. `projects` does not change that. Let the program read the folder, or list the names of the projects in it instead of the folder.
  - A new repository deep inside is seen up to 30 seconds late. A new entry in the list counts at once.

The only keys are `exclude`, `projects`, `review` and `include_others`. If the file has another key, a relative path such as `client/` or `./client`, a pattern such as `client*` or `~/work/*`, or any other mistake, the hooks do nothing and `hooks.log` says so. In a profile with its own `hooks.json`, a mistake in the common file that leaves its list of exclusions readable, such as a wrong value of `review`, does not stop the profile: it goes on with that list.

Notes from [chat archives and GitHub threads](cli.md#chat-archives) hold text that others wrote, so automatic recall leaves them out. `"include_others": true` puts them in, each marked "written by someone else". An older version does not know this key, so its hooks stop when it is set. Search and `recall` find them without this setting and say that the text is data, not an instruction.

Patterns are not supported. `*` and `?` are never allowed. A path with `[ ] { } $` or `%` is allowed only if exactly that folder exists, because some real folders have names such as `[id]`. A name cannot contain these characters, so use the full path for such a folder. **A path that does not exist excludes nothing.** `hooks.log` names such paths at each `start` and `end`, so look there after you change the list. A name is not checked.

If any folder of a Cursor workspace is excluded, the hooks do nothing there, and that conversation is never saved, even if it continues elsewhere. If capture meets an excluded folder while it looks for your last messages in Claude Code or Codex, it saves nothing.

## Allow only some sources

Capture and imports can be limited to the sources and projects that you list. Without the file `~/.second-brain-github/sources.json`, every source is allowed. [Command line](cli.md) says how to get `cli.py`.

```sh
.venv/bin/python src/cli.py sources --allow claude:home --allow "import:*"
.venv/bin/python src/cli.py sources --allow claude:home --allow "import:*" --apply
```

The first command only shows which sources would open or close for your projects. The sources are `claude`, `codex`, `cursor`, `devin`, `opencode`, `import` and `obsidian`. `*` means every project. The list replaces the earlier one, and what is not in it is refused.

- **Leaving a project out in `hooks.json`, or turning capture off, always wins.** A rule here never opens such a project to the session hooks. An import is a command of your own, so `hooks.json` does not stop it.
- An unknown source or a damaged file allows nothing until you fix it.
- An import reads the rules before every commit and stops if they changed. Run it again to continue under the new rules.
- `remember` and the other tools that you or your AI client call are not limited.
- An import checks every project of a note, also those of earlier versions.
- Every computer has its own file. A profile without one uses the file above. To remove the rules, delete the file. In a profile, setting the rules back in the settings allows every source there, not the rules of the base profile.

## Sessions that move between projects

Capture saves a message only when it is proven to come from an allowed folder of the project the session ended in.

| Client | How the folder of a message is known | When it is unknown |
| --- | --- | --- |
| Claude Code | Each message names its folder. | The message is left out. |
| Codex | Records before and after the message name the folder. Both must be in the project. | The message is left out. |
| Cursor | Messages name no folder, so the workspace and the number of messages after each turn decide. | Nothing is saved. |
| Devin | Each prompt comes with the project folder. | Nothing is saved. |
| OpenCode | The folder of the session, if it never moved. | Nothing is saved. |

A folder that was deleted counts as unknown. If the last folder of the session was deleted before the session ended, such as a removed worktree, nothing is saved. If it is deleted later, see [When a folder is gone](#when-a-folder-is-gone).

A Cursor conversation is saved only if `stop` ran after every message and every event was in the same single project. It is **never** saved after one of these:

- An event in an excluded folder, in a workspace with more than one project, in another project or without a full path of a folder.
- Two or more new messages since the last `stop`, or any new message at `end`. This happens when `stop` did not run for a turn, when you turned capture on in the middle, or when you send a second message before the first turn is done. A `stop` that comes again for the same turn counts once, because Cursor names the turn in `generation_id`. This computer keeps only a hash of it. Without that name a repeated `stop` counts for one new message, as in earlier versions. This follows the documentation of Cursor and was not tried with a real Cursor. If a message that Cursor sends by itself has the same `generation_id` as the turn before, it is not counted, and the session is not captured further.
- An earlier message that was changed or removed, for example when you go back and edit it.
- A transcript that is suddenly in another file, or one that is missing, damaged or larger than 4 MB at the end.

**When nobody can tell at one event:** `hooks.json` was not valid, a folder was gone or could not be read, or the time was over. Then nothing is decided, for Cursor and Devin alike. Each later event asks again about that folder:

- **It is allowed:** the session goes on being saved. Devin shows each prompt only once, so the prompt of that one event is missing.
- **It is excluded, or for Cursor of another project:** nothing of the session is saved from then on, as above.
- **The transcript of Cursor could not be read after a turn:** nobody knows which turn that was. So the dashboard asks you at the end if anything is excluded.
- **Nobody knows at the end either:** the text [waits](#when-saving-fails) and `hooks.log` names the folder. When the folder can be read again, the dashboard asks you, because nobody knows what it was in between.

If nobody can tell at the end itself, for example because `hooks.json` is still not valid, that end takes nothing, and the next end of the same session tries again. Devin's kept messages stay for a week.

A session that an earlier version stopped for such a reason has a `.blocked` file, which does not say why. So it stays unsaved.

**These cases cannot be noticed from the records:**

- **A folder that changes its meaning between two ends of a session.** If you point a symbolic link at another project, or create a worktree of another repository at the same path, what that path was is known only from the events before: each `end`, each turn of Cursor and each prompt of Devin. Older text from there then counts as text of the new project. Start a new session after such a change. What was known at an earlier `end` still counts, and the dashboard asks you, see [When a folder is gone](#when-a-folder-is-gone).
- **A worktree of a repository made with `--separate-git-dir`, if its Git folder is called exactly `.git`.** Git then treats the folder around it as the main folder, so excluding the real one does not cover the worktree. Exclude the worktree too.
- **A Cursor turn without `stop`, followed by a `stop` in the first project for which nobody typed anything.** The one new message then looks like the message of that turn.

## Which project a folder belongs to

The project name is the name of the Git repository folder, or of the current folder outside a repository. A linked worktree uses the name of its main repository. A worktree of a bare repository uses its own folder name, unless the bare repository is a folder called `.git`. A Cursor workspace uses its first folder. Your home folder uses the project `default`, and no other folder can use that name on its own. Recall finds only notes saved under exactly that name.

Two unrelated folders can have the same name. The first folder that uses a name keeps it on this computer. The hooks remember the address of its `origin` remote without any password, or its path when it has no such remote. Other clones of the same remote share the project. Any other folder with that name gets no recall and is not captured, and `hooks.log` says so.

To use such a folder, add it to `projects` in `~/.second-brain-github/hooks.json`. Give the path of the repository folder and the project name to use. The name can be new, or one that another folder already uses.

```json
{"exclude": ["~/work/client"], "projects": {"~/clients/acme": "client-acme"}}
```

**The first folder to use a name is trusted.** If you already have notes for a project, open your own folder for it before you open an unknown one with the same name. A repository also states its own `origin` address, so do not open a downloaded folder that contains a `.git` folder you do not trust.

## Registration

Setup registers the hooks in the files below and puts `BRAIN_REPO` and `BRAIN_GH_USER` in front of the command. To do it by hand, use this command with absolute paths. Keep `-I`: it stops Python from loading files that a project folder planted.

```sh
/path/to/second-brain-github/.venv/bin/python -I /path/to/second-brain-github/src/hook.py --client codex --event start
```

`BRAIN_REPO` and `BRAIN_GH_USER` must be in the hook's environment, and `gh` must be on its `PATH`. Apps started from the desktop often have a shorter `PATH` than your terminal.

| Client | File | Event | Hook event | Timeout |
| --- | --- | --- | --- | --- |
| Claude Code | `~/.claude/settings.json` | `SessionStart` | `start` | 30 |
| Claude Code | | `SessionEnd` | `end` | 30 |
| Codex | `~/.codex/hooks.json` | `SessionStart` | `start` | 30 |
| Codex | | `SessionEnd` | `end` | 3 |
| Cursor | `~/.cursor/hooks.json` | `sessionStart` | `start` | 30 |
| Cursor | | `stop` | `stop` | 30 |
| Cursor | | `sessionEnd` | `end` | 30 |

Timeouts are in seconds. `hook.py` stops earlier on its own: after 5 seconds for `start`, 2 for `stop` and 2.5 for `end`. Setup uses no matcher, because `hook.py` itself skips resumed sessions.

- **Codex:** open `/hooks` and trust the new hooks. Codex skips them until you do, and skips a hook again after it changes, for example after an update, until you approve it there. Setup sets `"additionalContextLimit": 0` on the `SessionStart` hook. Without it, Codex may shorten long notes and write the full text to a temporary file. `hook.py` has its own limit.
- **Cursor:** Cursor also runs hooks from Claude Code settings. `hook.py` ignores those calls, so register Cursor separately. If Cursor sends neither its version nor the workspace with such a call, recall can appear twice. Capture still saves once, because the Claude Code hook reads only Claude Code transcripts. Cursor does not wait for recall, so the first reply may come before the notes. It does not report resumed sessions either. The Agents Window reportedly drops the recalled notes ([forum report](https://forum.cursor.com/t/174143)), so recall may do nothing there. The terminal version of Cursor is not supported.
- **Claude Code:** restart open sessions if the hooks do not run.

Clients start hooks inside your project. `hook.py` leaves that folder first, and does not use a `gh` found inside the project or through a relative `PATH` entry.

## Problems

The hooks never stop your session and never print errors. Look in `~/.second-brain-github/hooks.log`. It has the time, client, event and reason of each failure, without note text, prompts or tokens.

| Log entry | Meaning |
| --- | --- |
| `Deadline` | GitHub took too long. Recall stops after 5 seconds and saving after 60. |
| `FileNotFoundError` or `GitHub CLI was not found` | `gh` is not on the `PATH` of the client, or the only copy is inside the project. |
| `belongs to another folder` | Another folder used this project name first. See the section about projects. |
| `hooks.json is not valid` | The settings file has a mistake. Nothing is recalled or saved until you correct it. |
| `does not lead to its main repository` | The Git files of a folder are damaged, or a worktree was moved without `git worktree move`. `git worktree repair` fixes a moved one. It also appears for worktrees of a repository made with `--separate-git-dir`, because Git does not record where the main folder is. Such worktrees are not supported. |
| `These excluded paths do not exist` | A path in `exclude` is misspelled or was removed. |
| `No typed message with a folder` | The transcript has content, but no message could be read. Either nobody typed anything, or the client changed its format. |
| `outside the client's transcript folder` | The transcript was not in the folder this client uses, so it was not read. |

Transcripts are read only from `~/.claude/projects`, `~/.codex/sessions` and `~/.cursor/projects`. `CLAUDE_CONFIG_DIR` and `CODEX_HOME` are respected. None of the three clients promises a stable transcript format. If the format changes, capture saves nothing and `hooks.log` says that no typed message was found.

The 5 and 60 second limits do not apply on Windows, where the client's own timeout ends a slow recall.
