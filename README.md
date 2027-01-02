# Second Brain GitHub

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](https://opensource.org/licenses/MIT)
[![GitHub Stars](https://img.shields.io/github/stars/seunggabi/second-brain-github?style=social)](https://github.com/seunggabi/second-brain-github/stargazers)
[![Sponsor](https://img.shields.io/badge/Sponsor-seunggabi-ea4aaa?logo=githubsponsors)](https://github.com/sponsors/seunggabi)

Your AI memory, version-controlled. See what an AI changed, and [take it back](docs/cli.md#take-back-a-group-of-changes). It is one shared memory for Claude Code, Claude Desktop, Codex and Cursor, with your notes in your own private GitHub repository. Search runs on your computer, so you need no server and no paid model API.

**Your AI client sends the notes it reads to its AI provider**, such as Anthropic or OpenAI. With automatic recall on, this happens at the start of every session.

[Try the demo](#try-the-demo) · [Install](#install) · [Save and find your first note](#save-and-find-your-first-note) · [Everyday examples](#everyday-examples) · [FAQ](#faq)

![An AI client changes the note “Water the tomatoes in the morning, not at noon” to “Water the tomatoes at noon”. In the dashboard, the user opens the note, reads in its history who changed it and the text before, and clicks Restore this version. The first text is back.](docs/images/demo.gif)

## Try the demo

To try the tomato example above with sample notes, you need Git and [uv](https://docs.astral.sh/uv/). You can skip GitHub sign-in and AI client setup.

```sh
git clone https://github.com/seunggabi/second-brain-github.git
cd second-brain-github
uv run --locked --no-dev python src/demo.py
```

Open the local address it prints. Search for `tomatoes`, open the note and expand **History**. Choose **Restore this version** beside the morning watering instructions. Stop the demo with Ctrl+C to discard the sample notes.

## Install

If you just tried the demo, stay in the same folder and run only the last command.

```sh
git clone https://github.com/seunggabi/second-brain-github.git
cd second-brain-github
node bin/second-brain-github.js
```

<!-- Before the npm release: remove this note and replace the commands in this file. -->
> **This package is not on npm yet.** Do not install a package with this name from npm. It would not be ours.

Run all commands on this page in the `second-brain-github` folder.

You need macOS or Linux, Node.js 18.3 or later, Git, [GitHub CLI](https://cli.github.com/) 2.40 or later and [uv](https://docs.astral.sh/uv/). Setup tells you how to install what is missing. If uv is missing, setup can download its installer for you. It runs the installer only if you say yes and the file has the SHA-256 checksum that is pinned in this package. Setup uses Python 3.11 to 3.14 from python.org or, on Linux, from the system. Otherwise uv downloads Python, about 26 MB.

Setup goes through four steps. It asks before it creates a repository, connects a client or turns on automatic memory. It does not ask before it installs the server in `~/.second-brain-github`. Clients that you name with `--clients` are connected without a question.

1. **Account.** If GitHub CLI knows several accounts, you choose one. Setup never picks for you and never switches your active account.
2. **Data repository.** It uses `YOUR_LOGIN/second-brain-data`, or creates it as a private repository. It stops if the repository is public, and asks first if it belongs to another account. The owner and collaborators of a repository can read the notes in it.
3. **Clients.** It finds Claude Code, Codex, Cursor and, on macOS, Claude Desktop, shows the settings it will add and connects the ones you accept.
4. **Automatic memory.** Recall and capture are two separate questions. Both are off unless you say yes. Read [what they save and send](docs/hooks.md) first.

## Save and find your first note

Restart the AI clients you connected. You can leave automatic recall and capture off for this exercise. The following steps save a real note in your private repository.

1. **Save a fact.** Try this in a connected client such as Claude Code.

   > Use Second Brain to save this note in project `orchard`: “The pear harvest starts in September.” Show me the note ID.

2. **Find it in a fresh chat.** Open a new conversation, or switch to a second connected client such as Codex.

   > Use Second Brain to search project `orchard` for `pear`. Quote the note and show its ID.

   Look for **September** and the same ID. The second client can read the saved note without seeing the first conversation.

3. **Change the note.** Continue in the chat that found it.

   > Update that same Second Brain note to read “The pear harvest starts in October.” Keep its ID.

4. **Undo the edit.** Run `node bin/second-brain-github.js dashboard` in the project folder. Open the address it prints, search for `pear` and open the note. Under **History**, choose **Restore this version** beside the September text. Repeat step 2 to check the result.

## Everyday examples

| Goal | Ask your connected AI client |
| --- | --- |
| Pick up a project | Use Second Brain to list open tasks and upcoming deadlines for `orchard`. |
| Remember a decision | Record a decision in Second Brain for `orchard`: we chose reusable crates because cardboard gets wet. |
| Find the reason later | Search Second Brain for `crates` in `orchard` and quote the reason we chose them. |
| Check an unexpected edit | Show the Second Brain history of the pear harvest note. Who changed it and what did it say before? |

## FAQ

**Do I need to ask every time?** Explicit requests work with automatic memory off. [Session hooks](docs/hooks.md) let you turn on recall at session start and capture of selected session text separately. In Codex, approve new hooks with `/hooks`. Claude Desktop supports explicit requests only.

**Why can't another client find my note?** Ask both clients to run the Second Brain `identity` tool and compare the account, repository and profile. Check the project name and **Held for review** in the dashboard. Keyword search works immediately. Search by meaning needs a model download of about 530 MB on first use.

**What if the client cannot see Second Brain?** Restart the client after setup. Run `node bin/second-brain-github.js doctor` from the repository folder to check the connection.

**Does my computer have to be on?** By default, clients connect locally. [Remote access](docs/remote.md) requires a running server and your own HTTPS proxy. You can also [send a note from a phone](docs/cli.md#notes-from-a-phone) or run [reminders on GitHub](docs/reminders.md#while-the-computer-is-off) while the computer is off.

## Commands

| Command | What it does |
| --- | --- |
| `node bin/second-brain-github.js` | Install, update or change your choices. Safe to run again. |
| `node bin/second-brain-github.js duplicates` | Find other registrations of the server, also in project folders, and choose which to remove. Other servers stay. |
| `node bin/second-brain-github.js doctor` | Check the tools and the repository, and start the server of each client as the client would. A failure names the step and what to do. |
| `node bin/second-brain-github.js diagnostics` | Show a support report with versions and check results, without names, paths or notes. `--output FILE` saves it. |
| `node bin/second-brain-github.js profile --output FILE` | Save your client and automatic memory choices for another computer. `setup --profile FILE` shows them, asks before it uses them and asks for the account there. `--yes` accepts them. |
| `node bin/second-brain-github.js dashboard` | Start a local web page for your memories. Open the address it prints. Set `BRAIN_PORT` to use another port. |
| `node bin/second-brain-github.js migrate` | Preview the move from the original storage format. Add `--apply` to do it. |
| `node bin/second-brain-github.js migrate --rollback` | Preview the return to the original format. Add `--apply` to do it. |
| `node bin/second-brain-github.js serve` | Run the memory server for an MCP client. Setup must run first. |
| `node bin/second-brain-github.js repair` | Install the server again and point the clients that already use it at it. Automatic memory stays as it is. |
| `node bin/second-brain-github.js uninstall` | Show what goes, then remove the server, its client settings and the local note cache. Your data repository stays. `disconnect` does the same, and `--export FILE` saves your notes first. |

| Option | Meaning |
| --- | --- |
| `--yes` | Accept the suggested answers. With several accounts you must also pass `--account`. It refuses a repository of another account. |
| `--dry-run` | Show what would change. |
| `--account LOGIN` | GitHub account to use. |
| `--repo OWNER/NAME` | Data repository. |
| `--clients claude,codex,cursor,claude-desktop` | Connect only these clients. |
| `--recall`, `--capture` | Turn on automatic recall or capture. |
| `--no-recall`, `--no-capture` | Turn it off. |

## What setup changes

- The server goes to `~/.second-brain-github/versions/VERSION`. An update adds a new version there. To go back, run `setup` of the older version: it points your clients at that version again and keeps the newer files.
- Each client gets one MCP server named `second-brain`. Its settings hold the repository name and the account name, never a token. The server asks GitHub CLI for the token when it starts.
- A server or dashboard that is still open when you uninstall stops answering and keeps no copy of your notes on disk. One that was installed before this version does not notice, so close it yourself.
- Before a settings file changes, a copy is saved next to it with `second-brain-backup` in its name. These copies stay after uninstall.
- After it adds the server to a client, setup starts the server and reads your project list. If that fails, it restores the server settings. This does not test hooks.
- At the end setup asks whether it may save one made-up note through your client, recall it and delete it for good. The Git history of your repository keeps the text of that note. With `--yes` and `repair` it does not ask and saves nothing.
- If setup stops, it names the finished steps and the one to repeat. Run the same command again: it checks what is there and goes on.
- An existing `second-brain` server that setup did not create is replaced only if you say yes. `--yes` keeps it.
- Automatic memory keeps its own files in `~/.second-brain-github`: `hooks.json`, `hooks/` and `hooks.log`. New notes that could not be sent wait there in `outbox.json`, if you turned that on. The dashboard keeps records of its latest changes in `operations/` there when the cache folder cannot be written. Uninstall keeps all of them unless you agree to remove them.
- A file with invalid JSON or TOML is never changed.
- A hook file that setup made is removed when it holds nothing else. A hook file that was there before stays.

| Client | Server settings | Hooks, only if you turn them on |
| --- | --- | --- |
| Claude Code | `~/.claude.json` | `~/.claude/settings.json` |
| Codex | `~/.codex/config.toml` | `~/.codex/hooks.json` |
| Cursor | `~/.cursor/mcp.json` | `~/.cursor/hooks.json` |
| Claude Desktop, macOS only | `~/Library/Application Support/Claude/claude_desktop_config.json` | None. The app has no hooks, so no automatic recall or capture. |

`CLAUDE_CONFIG_DIR` and `CODEX_HOME` are respected.

**Codex does not run new hooks until you trust them.** Open Codex, run `/hooks` and approve them. Do this again after an update.

## Turn automatic memory off

This turns off capture in every connected client. Use `--no-recall` for recall. You can also run setup again and answer no. Running setup with only `--yes` keeps your earlier choice.

```sh
node bin/second-brain-github.js --yes --account YOUR_LOGIN --no-capture
```

## Tools for your AI client

| Tools | Use |
| --- | --- |
| `remember`, `append`, `update`, `set_status` | Save and maintain memories. |
| `find_memories` | Search with [filters](docs/search.md#filters) such as `tag:ops -draft`. |
| `recall`, `get`, `list_recent`, `list_projects`, `history` | Find and read them. |
| `bulk_edit`, `undo_bulk` | [Change tags or the project of several notes](docs/cli.md#change-several-notes) after a preview, and take it back. |
| `list_tags`, `rename_tag` | List tags with their other spellings, and [rename or merge](docs/cli.md#rename-or-merge-a-tag) them after a preview. |
| `move_project` | [Rename or merge a project](docs/cli.md#rename-or-merge-a-project). Reports first, and writes only with `apply`. |
| `set_project` | [Describe a project](docs/cli.md#describe-share-and-archive-projects), give it other names or archive it, after a preview. |
| `review_held` | List automatic notes that look like orders to an AI or came in a burst. Only you can [release or reject](docs/cli.md#review-held-notes) them. |
| `bulk_edit`, `rename_tag`, `move_project`, `link`, `save_digest` | With [review](docs/cli.md#review-large-changes-as-pull-requests) on, their large changes wait for you as a pull request. |
| `identity` | Name the repository, GitHub account and profile that saves go to. |
| `suggest_merges` | Preview pairs of notes that say nearly the same, with their origin. Writes nothing. |
| `forget`, `undo` | Move a memory to the trash, or restore it. `undo` also [takes back a group of changes](docs/cli.md#take-back-a-group-of-changes) by AI clients after a preview. |
| `link`, `unlink`, `connections` | Connect related memories. |
| `brief`, `resolve`, `move_task` | Follow due dates, tasks and [who owes what](docs/cli.md#who-owes-what-to-whom). `brief` also counts what waits for your decision. |
| `explore_memory` | Browse memories read-only. Clients with MCP Apps also show a panel. |
| `record_decision`, `resolve_decision`, `list_decisions`, `calibration` | Record [decisions](docs/decisions.md) and compare your confidence with the outcome. |
| `add_standing_instruction`, `standing_instructions`, `set_standing_instruction` | Keep [standing instructions](docs/decisions.md#standing-instructions) for a project. |
| `set_repeat`, `finish_occurrence` | [Tasks that repeat](docs/cli.md#tasks-that-repeat) daily, weekly or monthly. |
| `blocked_tasks` | See which [tasks wait for others](docs/cli.md#tasks-that-wait-for-others). |
| `issue_work` | See your [work on a GitHub issue](docs/cli.md#your-work-on-an-issue) from any branch and client. |
| `draft_handoff`, `get_handoff` | [Pass work to another AI client](docs/cli.md#hand-work-to-another-ai-client) after you reviewed it. |
| `claim_task` | [Hold a task](docs/cli.md#one-ai-client-at-a-time-on-a-task) while one AI client works on it. |
| `check_links` | Find [notes without links and links that lead nowhere](docs/cli.md#check-links). |
| `digest`, `save_digest`, `review_stale`, `keep`, `suggest_links` | Write [digests](docs/digests.md), review old notes and find related ones. |
| `get_prompt_capsule` | Get stable context from confirmed memories. |
| `save_memory`, `search_memories`, `update_memory`, `delete_memory` | The original tools. They still work. `delete_memory` now moves a note to the trash, and `undo` restores it. |

The **Today** view of the dashboard lists open tasks and due notes. Choose when your day starts, pick priorities and put them in order. The order stays in your browser, for each account and repository. A priority that you do not finish stays for the next day, and a snooze never changes the due date.

The dashboard speaks English, Korean or Spanish. At first it follows the language of your browser, and uses English for any other. Choose another under **Settings**, and this browser remembers it. Your notes are never translated. A few messages of the server stay English.

**Ask** in the dashboard takes a question about one project and shows the notes that may answer it, each with its ID, or says that there is none. No model writes an answer, and nothing leaves your computer. It also shows notes of projects that you excluded from the session hooks, because this is your own page.

**Tasks** in the dashboard has filters for words, project and tag, and a field below each column for a new task.

**Overview** in the dashboard shows:

- what AI clients, session hooks and other programs changed in the last 30 days, also [from your other computers](docs/cli.md#activity-log). Take back a group or a single note after a preview. Notes that changed again since then stay as they are. The history of a note names the program too.
- which notes your AI clients [recalled most often](docs/cli.md#most-recalled-notes) on this computer
- how many notes you save, as a chart and a table, and how they are linked, as a map and a list

**Settings** in the dashboard has the theme, unsaved changes, the capture of sessions, projects and **Backup**: download all notes as one file, and bring them back from it after a preview. **Undo this import** takes back only what that import saved. Imports, renames, merges and deletes of projects can also be [undone later](docs/cli.md#large-changes-in-the-dashboard), after a preview. The file is [not encrypted](docs/cli.md#export).

In the dashboard, **Show formatted** displays the Markdown of a note: headings, lists, tables, quotes, code, and links that begin with http or https. HTML in a note stays text, and pictures are named and not loaded. An address ends before punctuation, a full-width mark or a Korean particle behind it. Write `<address>` when one of these belongs to it.

More ways to use your notes:

- **[Command line](docs/cli.md).** Run every tool from a shell, and export or import your notes. `cli.py rollback FILE` previews moving the notes an import added to the trash. Add `--apply` to do it.
- **[Notes from a phone](docs/cli.md#notes-from-a-phone).** Write a note as an issue in your data repository. The next import saves it and closes the issue. Off until you add the form.
- **[Obsidian import](docs/cli.md#obsidian).** Turn the Markdown files of a vault into notes. macOS and Linux only.
- **[Mail import](docs/cli.md#mail).** Save chosen threads from exported `.eml` and `.mbox` files, with addresses and phone numbers masked.
- **[Notion import](docs/cli.md#notion).** Turn the pages and tables of a Notion export into linked notes. macOS and Linux only.
- **[Calendar file import](docs/cli.md#events-from-a-calendar-file).** Save events of an exported `.ics` file as notes, or of one calendar by its [private address](docs/cli.md#events-from-the-address-of-a-calendar). No account needed.
- **[Pages straight from Notion](docs/cli.md#pages-straight-from-notion).** Choose pages from a list and read them from Notion, read only. You type a token each time, and it is not saved. Not tried with the real service yet.
- **[Local HTTP access](docs/http.md).** REST and MCP for programs on this computer that cannot start the server themselves. Off until you start it.
- **[A team profile](docs/team.md).** Use one private repository with other GitHub accounts, see who has access and remove people after a preview. Your personal notes stay apart.
- **[Access from other computers](docs/remote.md).** AI apps elsewhere can sign in when you put an HTTPS proxy of your own in front. You allow each one on your computer and can end it alone. Off by default.
- **[Session hooks](docs/hooks.md).** What automatic recall and capture send and save, and how to leave projects out.
- **[Desktop reminders](docs/reminders.md)** for due notes, as [messages of your browser](docs/reminders.md#messages-of-your-browser) if you like, and [GitHub issues](docs/reminders.md#while-the-computer-is-off) while the computer is off, if you turn them on.

Search has three modes. **Keyword** finds notes that contain every word. Exact matches come first, then notes that match a Korean word without its particle. **Semantic** ranks notes by meaning. **Hybrid** puts keyword matches first, then combines meaning with shared letters and words, and puts weak matches last, which `recall` leaves out ([details](docs/search.md)). Semantic results are the nearest notes, even when the match is weak.

A repository in the original format accepts plain notes only and has no trash, so a deleted note leaves the file at once. Run `migrate --apply` to use tags, links and tasks. Clients with an older version of this server cannot write after that.

## Privacy and limits

- Your data repository must be private. The server checks this on every read.
- **A deleted note stays in Git history.** Anyone who can read the repository can read that history. To get its text out, follow [these steps](docs/erase-history.md). The server rejects text that looks like a secret, but do not rely on it.
- **A long name can look like a random token**, such as `Garden-Club-Spring-Meeting-2026-Final-Notes`. When nothing else in the note looks like a secret, the dashboard shows the name and lets you save the text as it is, once. It then stays in your repository and its history. Each later change of that text asks again, and an undo that would bring it back is refused. When you import a backup, such a note is refused and links to it are left out, also after you edited the name away, because its history still holds it. The report names the note, its project and its day.
- Your AI client sends the notes it reads to its AI provider. Automatic recall does this at the start of every session.
- A copy of your notes, and the vectors that the search model makes from them, are cached in `~/.cache/second-brain-github`. Uninstall removes both.
- The dashboard keeps unsaved changes to a note in your browser for up to a day, so that a reload or crash does not lose them. Saving, cancelling or opening another repository or account deletes them. You can turn this off in the edit form or under **Settings**. Do not leave it on in a browser that others use.
- When GitHub cannot be reached, you can choose **Keep in this browser and send later** for a new note or an update. The draft stays until you send or discard it, and the page shows how old it is. The note keeps the day on which you wrote the draft, so "tomorrow" in it counts from there. A draft that is refused as a secret when you send it is removed from the browser. Drafts are only for that account and repository. A draft is never sent by itself: you see it first, together with the memory it belongs to, and confirm.
- Saved searches and note templates stay in the browser, separately for each account and repository. A saved search holds the words and filters, not the results.
- Uninstall cannot reach what the dashboard keeps in your browser: unsaved changes, drafts to send later, dismissed proposals and hints, saved searches, templates and the plan of the day. To remove it, delete the site data for `127.0.0.1` in the settings of your browser.
- **Tell me about newer versions** in **Settings** is off. When you turn it on, your computer asks GitHub once a day for the newest release of this program. It sends no account, no version and no note, but GitHub sees your network address.
- The dashboard accepts connections only from your computer. Do not expose it through a tunnel or proxy.

### When GitHub limits requests

A short limit is waited out, up to 20 seconds. After that the request stops with the time to try again, and nothing is saved by it. All programs on this computer that use the same account share that pause through a small file in `~/.cache/second-brain-github`. It holds only the time.

## Connect another MCP client

Run setup first. Then use these values in any client that starts local MCP servers. Replace `YOU`, `VERSION` and `YOUR_LOGIN`. The folder in `~/.second-brain-github/versions` shows the version. Change it here after an update.

```json
{
  "mcpServers": {
    "second-brain": {
      "command": "/Users/YOU/.second-brain-github/versions/VERSION/.venv/bin/python",
      "args": ["-I", "/Users/YOU/.second-brain-github/versions/VERSION/brain.py"],
      "env": {
        "BRAIN_REPO": "YOUR_LOGIN/second-brain-data",
        "BRAIN_GH_USER": "YOUR_LOGIN"
      }
    }
  }
}
```

## Compared with Second Brain Cloudflare

This project was modelled on [Second Brain Cloudflare](https://github.com/rahilp/second-brain-cloudflare). Both answered the same questions on one computer. The better side is named in the last column, also where it is not this project.

<!-- benchmark: written by benchmarks/compare_upstream.py --table -->

| Measure | Upstream, measured here | Published by upstream, not measured here | This project | Better |
| --- | --- | --- | --- | --- |
| New questions, Korean, other words (150), recall in the first 5 | 0.033 | - | 0.213 | here |
| New questions, English, other words (150), recall in the first 5 | 0.653 | - | 0.493 | upstream |
| New questions, question and note in different languages (80), recall in the first 5 | 0.000 | - | 0.113 | here |
| LongMemEval "s", 50 questions, recall in the first 5 | 0.850 | 0.850 (0.726 to 0.924) | 0.907 | no clear difference, tuned on these questions |
| LongMemEval "s", all 500 questions, recall in the first 5 | not measured | - | 0.859 | - |
| Probe set, Korean, other words (12), recall in the first 5 | 0.583 | - | 0.667 | no clear difference, tuned on these questions |
| Probe set, English, other words (12), recall in the first 5 | 1.000 | - | 0.917 | no clear difference |
| Probe set, question and note in different languages (8), recall in the first 5 | 0.250 | - | 1.000 | here, tuned on these questions |
| Search among 1,000 notes, p95 | not measured | - | 5.7 ms (worst of 5 runs 9.1 ms) | - |
| Search among 10,000 notes, p95 | not measured | - | 40.6 ms (worst of 5 runs 48.5 ms) | - |
| Empty home to the first note saved and found | not measured | "about two minutes" with the desktop app | 26.2 s, one run at load 22, without the GitHub sign-in and the search model | - |
| Accounts | Cloudflare | - | GitHub | same |
| Programs to install before setup | none with the desktop app | - | Node.js, Git, GitHub CLI, uv | upstream |

<!-- /benchmark -->

Upstream ran offline with its own evaluation code and open model weights, not on Cloudflare, so its speed is not measured. The new questions were made up by a language model, committed before the one run on them and never used for tuning; no person has read them. On them upstream finds more English notes and this project more Korean ones, and both find few across languages. The older questions are few: in the Korean and the English rows of the probe set with other words, the gap is one question. Two settings for long notes were chosen on the same 50 questions of LongMemEval, so its scores can be a little too good. For a row of questions, "Better" names a side only if the exact two-sided sign test over the questions on which the two differ gives p < 0.05. The Korean probe questions in other words, and those in another language than the note, were in view when Korean words got their weight, so those rows do not prove a better search: of 40 new Korean questions, 14 were found before and 16 after. The gap on LongMemEval is within the margin of error, and the default model of upstream is made for English, which weighs on the rows with Korean. [All rows, the limits and how to repeat it](docs/benchmark.md). [What the same calls do on both](docs/upstream-behaviour.md).

What upstream has and this project does not:

- A model of its own answers questions from your notes, writes summaries and weekly insights, and classifies notes by itself. Here no model writes: your AI client writes the summaries, **Ask** only finds notes, and no insight is written.
- Live connections that stay open to Notion, to Google, Outlook and iCloud calendars and to Gmail, and a plugin that keeps an Obsidian vault in step. Here exported files, a vault, an IMAP mailbox, chosen Notion pages and the private address of one calendar are read only when you run the command.
- A connection to Notion that runs by itself. Here `cli.py notion_pages` reads the pages you choose, when you run it.
- Push notifications in the installed web app when something is due. Here only desktop notifications, and GitHub issues while the computer is off, if you turn them on.
- iOS shortcuts and a browser extension from a store. Here a [bookmark and an extension that you load yourself](docs/cli.md#web-pages) save selected text while the dashboard is open, and a phone writes notes as GitHub issues.
- AI apps on the web and the phone reach it at a remote address. Here only programs on this computer connect, unless you run [an HTTPS proxy of your own](docs/remote.md).
- A desktop app for Windows and macOS. This project runs on macOS and Linux.
- Search by meaning runs in Cloudflare. Here a model of about 530 MB is downloaded first.
- Sharing in a team, with a private and a shared layer. Here you can [share one note](docs/share.md) with the private repository of another profile.

What this project has and upstream does not:

- Import from exported `.eml` and `.mbox` mail and from a Notion export.
- Notes are files in a private Git repository. Upstream keeps them in a Cloudflare database.

[Feature by feature](docs/upstream-parity.md).

## Development

```sh
uv sync --locked
uv run --locked python -m unittest -v
npm test
```

The tests use temporary home directories and a fake GitHub CLI. They use Claude Code and Codex if installed, and small stand-ins otherwise. Set `FAKE_CLIENTS=1` to always use the stand-ins.

The browser test uses an in-memory repository and made-up notes. It needs no GitHub account. [Dashboard with many notes](docs/performance.md) has the size limits and a baseline.

```sh
uv run playwright install chromium
uv run python -m tests.check_browser
```

Inspired by [Second Brain Cloudflare](https://github.com/rahilp/second-brain-cloudflare). Independently implemented under the [MIT license](LICENSE).

## Star History

[![Star History Chart](https://api.star-history.com/svg?repos=seunggabi/second-brain-github&type=Date)](https://star-history.com/#seunggabi/second-brain-github&Date)
