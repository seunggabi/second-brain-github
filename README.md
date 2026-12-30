# Second Brain GitHub

Share memories across MCP clients using a private GitHub repository. Search and edit the same notes from a local web dashboard. Embeddings run on your computer. No Cloudflare deployment or hosted model API is required.

## Quick start

Install Git, [GitHub CLI](https://cli.github.com/) and [uv](https://docs.astral.sh/uv/). Authenticate with `gh auth login` if needed.

```sh
git clone https://github.com/seunggabi/second-brain-github.git
cd second-brain-github
uv sync --locked --no-dev
gh api user --jq .login
gh repo create second-brain-data --private --add-readme
export BRAIN_REPO="$(gh api user --jq .login)/second-brain-data"
uv run --locked --no-dev python dashboard.py
```

Open [the library](http://127.0.0.1:8765). Save a memory, choose a project and search. Press Ctrl+C to stop the dashboard. MCP runs independently.

If the data repository already exists, skip its creation. Use an initialized private repository with Contents read/write permission on the default branch. Set `BRAIN_REPO` in each shell. With multiple accounts, run `export GH_TOKEN="$(gh auth token --user YOUR_LOGIN)"` in a dedicated shell before starting the dashboard.

## Connect an MCP client

From the project directory with `BRAIN_REPO` set, register the server with Codex.

```sh
codex mcp add second-brain --env "BRAIN_REPO=$BRAIN_REPO" -- "$PWD/.venv/bin/python" "$PWD/brain.py"
```

For other stdio clients, replace the absolute paths and login below. The client needs access to `gh` on its PATH and credentials for the data repository. Avoid saving tokens in client configuration.

```json
{
  "mcpServers": {
    "second-brain": {
      "command": "/absolute/path/second-brain-github/.venv/bin/python",
      "args": ["/absolute/path/second-brain-github/brain.py"],
      "env": {"BRAIN_REPO": "YOUR_LOGIN/second-brain-data"}
    }
  }
}
```

| Tool | Behavior |
| --- | --- |
| `save_memory(text, project)` | Returns the existing ID for identical text in the same project. |
| `search_memories(query, project, limit, mode)` | Defaults to the latest 10 results, up to 100. An empty query lists recent notes. |
| `update_memory(memory_id, text, project, expected_text, expected_project)` | Requires the original text and project to prevent stale edits. |
| `delete_memory(memory_id)` | Removes the note from the current file. |

## Search modes

- **Keyword** (MCP default) matches every whitespace-separated term as a case-insensitive substring. Notes matching the words as typed come first. After them come notes that match without the Korean particles in the query, or with spaces inside a Korean word, counted from the start of a word.
- **Semantic** ranks notes by cosine similarity. Try saving “A car with four wheels” and searching for “automobile”.
- **Hybrid** (dashboard default) puts keyword matches first, then ranks by similarity within each group.

Use lowercase mode names in MCP calls. Semantic and hybrid search return nearest neighbors even for weak matches. Scores are similarities, not probabilities.

The first vector search downloads [multilingual Model2Vec weights](https://huggingface.co/minishlab/potion-multilingual-128M) from Hugging Face. To preload them, run `uv run --no-dev python -c "from brain import embedding_model; embedding_model()"`. The model stays in memory for the process lifetime. Each search embeds the current project locally. Only the notes are committed.

## Privacy and limits

- The source repository is public. Store your data in a separate private repository. The server checks visibility on each load.
- **Deleting a note leaves previous versions in Git history.** Anyone with repository access can read that history. Keep secrets out of notes. MCP results are visible to your AI client.
- The dashboard listens on loopback. Keep it on a trusted machine. Local processes can access it. Do not expose it through a tunnel or public proxy.
- The server reads the entire `memories.json` file. Writes are capped at 950 KB. Concurrent writes use GitHub file SHA checks. Refresh and retry after a conflict.

## Development

```sh
uv sync --locked
uv run --locked python -m unittest -v
```

The automated suite uses mocked GitHub and model responses plus a real MCP stdio handshake.

Inspired by [Second Brain Cloudflare](https://github.com/rahilp/second-brain-cloudflare). Independently implemented under the [MIT license](LICENSE).

### Live browser test

Start the dashboard against an empty disposable private repository. In another shell, run the following commands with the same repository name. This writes synthetic notes, edits one and deletes them. Their commits remain in Git history.

```sh
uv run playwright install chromium
BRAIN_TEST_REPO=YOUR_LOGIN/disposable-repo uv run python check_browser.py
```
