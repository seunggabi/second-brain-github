# Second Brain GitHub

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](https://opensource.org/licenses/MIT)
[![GitHub Stars](https://img.shields.io/github/stars/seunggabi/second-brain-github?style=social)](https://github.com/seunggabi/second-brain-github/stargazers)
[![Sponsor](https://img.shields.io/badge/Sponsor-seunggabi-ea4aaa?logo=githubsponsors)](https://github.com/sponsors/seunggabi)

One shared memory for Claude Code, Codex and Cursor. Your notes live in your own private GitHub repository. Search runs on your computer, so you need no server and no paid model API.

## Install

```sh
npx second-brain-github
```

**The package is not on npm yet, so that command does not work today.** Until it is published, run the same setup from a copy of this repository.

```sh
git clone https://github.com/seunggabi/second-brain-github.git
cd second-brain-github
node bin/second-brain-github.js
```

In the examples below, replace `npx second-brain-github` with `node bin/second-brain-github.js` for now.

You need macOS or Linux, Node.js 18.3 or later, Git, [GitHub CLI](https://cli.github.com/) 2.40 or later and [uv](https://docs.astral.sh/uv/). Setup tells you how to install what is missing. uv downloads the right Python for you.

Setup asks before each step:

1. **Account.** If GitHub CLI knows several accounts, you choose one. Setup never picks for you and never switches your active account.
2. **Data repository.** It uses `YOUR_LOGIN/second-brain-data`, or creates it as a private repository. It stops if the repository is public, and asks first if it belongs to another account. The owner and collaborators of a repository can read the notes in it.
3. **Clients.** It finds Claude Code, Codex and Cursor, shows the settings it will add and connects the ones you accept.
4. **Automatic memory.** Recall and capture are two separate questions. Both are off unless you say yes. Read [what they save and send](docs/hooks.md) first.

Restart your AI client, then try: "Remember that I prefer short answers." Keyword search works at once. Search by meaning starts after a model of about 1 GB downloads on first use.

## Commands

| Command | What it does |
| --- | --- |
| `npx second-brain-github` | Install, update or change your choices. Safe to run again. |
| `npx second-brain-github doctor` | Check the tools, the repository and each client. |
| `npx second-brain-github dashboard` | Open your memories at [127.0.0.1:8765](http://127.0.0.1:8765). Set `BRAIN_PORT` to use another port. |
| `npx second-brain-github migrate` | Preview the move from the original storage format. Add `--apply` to do it. |
| `npx second-brain-github migrate --rollback` | Preview the return to the original format. Add `--apply` to do it. |
| `npx second-brain-github serve` | Run the memory server for an MCP client. Setup must run first. |
| `npx second-brain-github uninstall` | Remove the server and its client settings. Your data repository stays. |

| Option | Meaning |
| --- | --- |
| `--yes` | Accept the suggested answers. With several accounts you must also pass `--account`. It refuses a repository of another account. |
| `--dry-run` | Show what would change. |
| `--account LOGIN` | GitHub account to use. |
| `--repo OWNER/NAME` | Data repository. |
| `--clients claude,codex,cursor` | Connect only these clients. |
| `--recall`, `--capture` | Turn on automatic recall or capture. |

## What setup changes

- The server goes to `~/.second-brain-github/versions/VERSION`. An update adds a new version there.
- Each client gets one MCP server named `second-brain`. Its settings hold the repository name and the account name, never a token. The server asks GitHub CLI for the token when it starts.
- Before a settings file changes, a copy is saved next to it with `second-brain-backup` in its name. These copies stay after uninstall.
- After it adds the server to a client, setup starts the server and reads your project list. If that fails, it restores the server settings. This does not test hooks.
- An existing `second-brain` server that setup did not create is replaced only if you say yes. `--yes` keeps it.
- Automatic memory keeps its own files in `~/.second-brain-github`: `hooks.json`, `hooks/` and `hooks.log`. Uninstall keeps them unless you agree to remove them.
- A file with invalid JSON or TOML is never changed.

| Client | Server settings | Hooks, only if you turn them on |
| --- | --- | --- |
| Claude Code | `~/.claude.json` | `~/.claude/settings.json` |
| Codex | `~/.codex/config.toml` | `~/.codex/hooks.json` |
| Cursor | `~/.cursor/mcp.json` | `~/.cursor/hooks.json` |

`CLAUDE_CONFIG_DIR` and `CODEX_HOME` are respected.

**Codex does not run new hooks until you trust them.** Open Codex, run `/hooks` and approve them. Do this again after an update.

## Tools for your AI client

| Tools | Use |
| --- | --- |
| `remember`, `append`, `update`, `set_status` | Save and maintain memories. |
| `recall`, `get`, `list_recent`, `list_projects`, `history` | Find and read them. |
| `forget`, `undo` | Move a memory to the trash, or restore it. |
| `link`, `unlink`, `connections` | Connect related memories. |
| `brief`, `resolve`, `move_task` | Follow due dates and tasks. |
| `get_prompt_capsule` | Get stable context from confirmed memories. |
| `save_memory`, `search_memories`, `update_memory`, `delete_memory` | The original tools. They still work. `delete_memory` now moves a note to the trash, and `undo` restores it. |

You can also run every tool [from a shell, and export or import your notes](docs/cli.md).

Search has three modes. **Keyword** finds notes that contain every word. **Semantic** ranks notes by meaning. **Hybrid** puts keyword matches first. Semantic results are the nearest notes, even when the match is weak.

A repository in the original format accepts plain notes only and has no trash, so a deleted note leaves the file at once. Run `migrate --apply` to use tags, links and tasks. Clients with an older version of this server cannot write after that.

## Privacy and limits

- Your data repository must be private. The server checks this on every read.
- **A deleted note stays in Git history.** Anyone who can read the repository can read that history. The server rejects text that looks like a secret, but do not rely on it.
- Your AI client sees the memories it reads.
- A copy of your notes is cached in `~/.cache/second-brain-github`. Uninstall removes it.
- The dashboard accepts connections only from your computer. Do not expose it through a tunnel or proxy.

## Connect another MCP client

Run setup first. Then use these values in any client that starts local MCP servers. Replace the paths, version and login.

```json
{
  "mcpServers": {
    "second-brain": {
      "command": "/Users/YOU/.second-brain-github/versions/0.1.0/.venv/bin/python",
      "args": ["-I", "/Users/YOU/.second-brain-github/versions/0.1.0/brain.py"],
      "env": {
        "BRAIN_REPO": "YOUR_LOGIN/second-brain-data",
        "BRAIN_GH_USER": "YOUR_LOGIN"
      }
    }
  }
}
```

## Development

```sh
uv sync --locked
uv run --locked python -m unittest -v
npm test
```

The tests use temporary home directories and a fake GitHub CLI. They use Claude Code and Codex if installed, and small stand-ins otherwise. Set `FAKE_CLIENTS=1` to always use the stand-ins.

The browser test uses an in-memory repository and made-up notes. It needs no GitHub account.

```sh
uv run playwright install chromium
uv run python check_browser.py
```

Inspired by [Second Brain Cloudflare](https://github.com/rahilp/second-brain-cloudflare). Independently implemented under the [MIT license](LICENSE).

## Star History

[![Star History Chart](https://api.star-history.com/svg?repos=seunggabi/second-brain-github&type=Date)](https://star-history.com/#seunggabi/second-brain-github&Date)
