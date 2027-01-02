# Local HTTP access

`http_api.py` serves the memory tools over Streamable HTTP MCP and a small REST API. It is for programs on this computer that cannot start the stdio server. It is off until you start it. Get the code as described in [Command line](cli.md), then run this in its folder:

```sh
BRAIN_REPO=owner/repo uv run --no-dev python src/http_api.py
```

Without `BRAIN_GH_USER`, the active GitHub CLI account is used. Set it to the login that owns your notes if you have several accounts.

It listens on `127.0.0.1:8766`. Use `--port` to change the port. There is no option for another address. For programs on other computers see [Access from other computers](remote.md).

```sh
TOKEN_FILE=~/.cache/second-brain-github/http-8766.token
printf 'Authorization: Bearer %s' "$(cat "$TOKEN_FILE")" | curl -H @- http://127.0.0.1:8766/list
```

Passing the header through standard input keeps the token out of the process list.

## Protection

- **Token.** Each run creates a new random token in a file only you can read (mode 0600) and removes it when the server stops. Clients read it there, so it does not have to appear in terminal output, shell history or client settings. After a crash the file may remain, but its token no longer works. Windows applies the permissions of your user folder instead of the file mode. If your client can only store a fixed token, use the stdio server.
- **Web pages.** The `Host` header must be exactly `127.0.0.1:<port>`, and any request with an `Origin` header is refused, including one from the dashboard.
- **Network.** Connections that arrive on any other address are refused, even if the app is served in another way.
- **Size.** Requests above 2 MB are refused. Requests without the token are refused before their body is read.
- **Logs.** Requests are not logged. An unexpected failure prints only its request ID and error type.

Any program running under your user account can read the token file, just as it can use your GitHub CLI login.

## MCP

`POST /mcp` offers the same tools as the stdio server. It keeps no sessions and answers with JSON. `GET` and `DELETE` return 405.

## REST

`GET` takes query parameters. `POST` takes one JSON object as `application/json`. Parameters have the names of the MCP tool. Unknown names are refused, so a misspelled filter cannot return more than you asked for.

| Route | MCP tool |
| --- | --- |
| `GET /recall` | `recall` |
| `GET /entry` | `get`; `revision` covers upstream `/entry/version` |
| `GET /entry/history` | `history`; not an upstream route |
| `GET /projects` | `list_projects` |
| `GET /connections` | `connections` |
| `GET /brief` | `brief` |
| `GET /digest` | `digest` |
| `GET /prompt-capsules/core` | `get_prompt_capsule` |
| `GET /prompt-capsules/project?project=` | `get_prompt_capsule`; upstream puts the project in the path |
| `POST /capture` | `remember` |
| `POST /append` | `append` |
| `POST /update` | `update` |
| `POST /status` | `set_status` |
| `POST /forget` | `forget` |
| `POST /undo` | `undo`; also restores from the trash, as upstream `/restore` does, and takes back a `group`, as `/undo/group` does |
| `POST /link`, `POST /unlink` | `link`, `unlink` |
| `POST /loops/resolve` | `resolve`; covers upstream `/due/snooze` and `/due/clear` |
| `POST /loops/move` | `move_task` |

Routes without an MCP tool:

| Route | Result |
| --- | --- |
| `GET /list`, `GET /trash` | One page, newest first. Optional: `project`, `tag`, `after` and `before` (creation date, also in the trash, or milliseconds as upstream), `limit` (1 to 100, default 50), `cursor`. Pass `next_cursor` to continue; it is `null` on the last page. `/trash` also has `delete_after_days`: after how many days a note there is deleted for good, or `null` for never. |
| `GET /stats` | Counts of notes by day and source, projects, open tasks, the top tags, where notes came from, links and the most linked notes, `recalls` and `replaced` as in `/stats/recalled`, and `without_digest`, the tags with 10 notes or more in one project and no digest, as in the Overview of the dashboard. Optional: `project`, `period` (`days`, `weeks` or `months`). Notes that are held or belong to excluded projects are left out. |
| `GET /graph` | The linked notes in groups that hang together, their links and the notes without a link, as on the map of the dashboard: up to 1,000 linked notes and 100 others. `linked` and `alone_total` are the full numbers. Optional: `project`; `limit`, how many linked notes (from 1, and more than 1,500 counts as 1,500); `seed`, the ID of a note, for that note and the notes up to two links away from it, the nearest first. With `seed`, `project` has no effect. The same notes are left out as in `/stats`. The answer has another shape than upstream's. |
| `GET /stats/recalled` | The notes that `recall` returned most often on this computer, and two figures about all notes that the list may name: `recalls`, how often they were returned (`null` when counting is turned off), and `replaced`, how many of them a newer note replaced. Optional: `limit` (1 to 100, default 10), `project`. |
| `GET /health` | `{"status": "ok"}` without contacting GitHub |
| `GET /config` | Repository, search model state, limits and the settings with their ranges, without the lists that name projects or accounts. `search_order` lists what else decides the order of a search. Read only: change them or set them back in the dashboard or with `cli.py settings`. There is no `PATCH` here, because every program that calls this server counts as an AI client, and an AI client must not change what is kept or hidden. |
| `GET /quota` | Not an upstream route. Remaining GitHub allowance (`core`, `graphql`) and its reset time. GitHub's short-term secondary limits are not included. |

### Ask again for a capsule

Both `/prompt-capsules` routes send an `ETag`. Send it back in `If-None-Match`, and an unchanged capsule answers with 304 and no body. The tag covers the whole answer, not only the text. The token and access to the repository are checked each time.

### Errors

Every response has an `X-Request-ID` header. REST errors look like `{"error": "...", "kind": "...", "request_id": "..."}`.

| Status | Meaning |
| --- | --- |
| 400, 415, 422 | Invalid request, repeated parameter, content type or reused key |
| 401, 403 | Token missing or wrong; host, origin or address not accepted |
| 404, 405 | Unknown path or method. An unknown memory ID gives 400. |
| 409 | The repository kept changing, or the same request is still running |
| 413 | Request too large |
| 503 | Too many requests with a key are running |
| 500, 502 | Unexpected failure; GitHub or its sign-in failed. A change may still have been saved. |

### Safe retries

**Send an `Idempotency-Key` header with every `POST /append`.** Without it, a repeated append adds the text twice. The header works for every other `POST` too. Use a new random value for each change and the same value when you repeat it.

- The same key and body return the first result with `Idempotency-Replayed: true` and change nothing.
- After 400, 503 or 409 with the kind `conflict`, nothing was saved. The key can be used again. The kind `running` means that the first request is not finished: wait, then repeat it with the same key.
- After a lost connection, the change may have been saved. Repeat the request with the same key to get its result. This also works after a restart, for 24 hours and the last 200 changes, but then without the `Idempotency-Replayed` header.
- After 500 or 502, the change may have been saved too, for example when the server stopped during the request. While the same server runs, the same key returns the same failure, so read the note before you try again. If the change is missing, send it with a new key.
- After a restart, a change that was saved without a known result is refused with the IDs of its notes. It is not written again.
- A stored result is returned only while your GitHub account can still read the repository. The records are in a private file next to the local copy of your notes.

An MCP client can do the same with `second-brain-github/operation-id` in the `_meta` of a tool call. It is no argument, so the tools keep theirs. A field such as `actor` or `account` never chooses who writes: the account is the one that `identity` shows. The four original tools ignore such a field, and every other tool and route refuses it.
- The server remembers 200 keys and drops the oldest finished one first.

## Not supported

| Upstream | Reason |
| --- | --- |
| `/oauth/*`, `/team/*`, `/share` | Need a hosted service with user accounts |
| `/push/*`, `/integrations*` | Need a hosted service |
| `/migration/*`, `/vectorize-pending`, `/classify-pending` | Belong to Cloudflare storage and AI |
| `PATCH /config`, `DELETE /config/*` | Settings come from environment variables |
| `/export`, `/import` | Use `cli.py`, which writes private files |
| Permanent delete and the retention period of the trash | Only you can do this, in the dashboard or with [`cli.py purge` and `cli.py retention`](cli.md#empty-the-trash) |
| `/` | The dashboard is a separate program |
| `/count`, `/tags`, `/stats/activity`, `/stats/graph`, `/stats/night`, `/loops`, `/due`, `/patterns*`, `/insights/*`, `/extract/*`, `/resurface/*`, `/chat`, changes to `/projects` | Not built, or only part of another tool or the dashboard. See the [status list](upstream-parity.md#status). |
| `/decisions*`, `/standing*`, `/stale`, `/stale/keep` | No REST route. Use the MCP tools for [decisions and standing instructions](decisions.md) and for [stale notes](digests.md). |
