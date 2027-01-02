# Access from other computers

An AI app on another computer or on the web can use your notes after you allow it. This is off until you start the [HTTP server](http.md) with your own HTTPS address. Nothing on a phone or a website can reach your notes without that.

## What you open

- **The server still listens only on `127.0.0.1`.** You need an HTTPS proxy of your own in front of it, a name for it and a certificate. This project hosts nothing and opens no tunnel.
- **Everybody can reach the sign-in addresses.** Everything else needs a session that you allowed.
- **Who has a session reads all your notes.** That includes notes that wait for your review, notes in the trash, and projects that `hooks.json` excludes, because that file only stops hooks. [`client_rights`](cli.md#rights-of-ai-clients) can limit a session to some projects. With `write` it can also add, change and delete notes, as an AI client on this computer can. Such changes go through the same review and can be undone. The history shows them as `(remote)` with the name that the program chose. What only the dashboard can do stays there.
- **No session can make or change a standing instruction**, because that reaches every other AI at once. `add_standing_instruction` and `set_standing_instruction` are closed, and other tools refuse such a note. Nor can it change the description, the other names or the archive state of `default` or of a project that has one, because that can take instructions out of recall. Reading them works.
- **Your proxy sees everything**, because HTTPS ends there. So does a service that runs it for you.

The safe boundary of this computer does not hold for the public address: the token file does not work there, and sessions do not work on the local address.

## Start

A proxy with [Caddy](https://caddyserver.com), which gets the certificate itself. The `Caddyfile`:

```
memory.example.org {
	reverse_proxy 127.0.0.1:8766
}
```

The proxy must pass on the `Host` header as it came. Caddy does. Nginx needs `proxy_set_header Host $host;`. Then start the server:

```sh
BRAIN_REPO=owner/repo uv run --no-dev python src/http_api.py --public-url https://memory.example.org
```

## Connect a program

1. Give the program the address `https://memory.example.org/mcp`. It opens a page in your browser.
2. The page shows what the program wants, how long ago it asked, a code, and the address that the browser is told to take the access to after a yes. It also shows a name, which the other side chose.
3. Check that the address belongs to the program that you are connecting. `127.0.0.1` and `localhost` are a program on the computer where the browser runs. A letter that only looks like another one shows as `xn--`.
4. On the computer that runs the server, type the code. Answer `y` only if you started this yourself just now and the address is right:

   ```sh
   BRAIN_REPO=owner/repo uv run --no-dev python src/cli.py remote approve BCDF-GHJK
   ```

No password goes over the network. A code ends after 10 minutes, and five wrong codes end all that wait.

**Approve only when you started this yourself, just now, from your own program.** There are two attacks, and both work also when the page says Claude or ChatGPT:

- **Somebody sends you a code.** They opened the page themselves. The address on it can be right, and still they take the access out of their own browser.
- **Somebody sends you a link.** You open the page yourself, and the access goes to an address of theirs. The address can also be right, when they started it from their own account at the real service: then that account gets your notes. So say no to a link that somebody sent, whatever the address says.

A program gets `read` first. When it wants to write, it asks again, and you decide again.

## See and end sessions

```sh
BRAIN_REPO=owner/repo uv run --no-dev python src/cli.py remote sessions
BRAIN_REPO=owner/repo uv run --no-dev python src/cli.py remote revoke SESSION_ID
BRAIN_REPO=owner/repo uv run --no-dev python src/cli.py remote revoke --all
```

`sessions` shows the name, the scope, when it began and when it was last used, to the minute. It never shows a token. `revoke` works from the next request on, also while the server runs, and leaves the other sessions alone. A call that runs already is finished. A program that got more rights has two sessions, the old one and the new one.

To turn everything off, stop the server and run `remote revoke --all`. Without `--public-url` no session works, but it stays in the list until you end it or 30 days pass without use.

## How it is protected

- The sign-in is OAuth 2.1 from the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk), with PKCE (S256 only), exact redirect addresses and a check that a token is meant for this address.
- A one-time code works for 5 minutes, an access token for an hour. A refresh token works once. If an old one comes again, somebody else may have it, so the session ends and you connect again.
- Only hashes of tokens are kept, in `~/.cache/second-brain-github/remote-OWNER__REPO.state`, which only you can read.
- While your GitHub account cannot read the notes repository, for example because its access was taken away, no session can read or save a note, and none comes from the copy on your computer either. It works again when the access is back.
- The server answers only when `Host` is exactly your address, and refuses requests from other web pages. It believes no forwarded header.
- In a minute it takes 10 registrations, 10 sign-ins and 60 token requests from everybody together, and 120 requests from each session. Wrong tokens have a limit of their own, 60 a minute. Old registrations and waiting sign-ins are dropped.
- A mistake in a sign-in is shown on the page while you have approved nothing of that program, so your address cannot be used to send people elsewhere. Only when you answer no does the page go back to the address that the program gave.

## Limits to know

- Somebody who sends many requests can keep you from connecting something new while this goes on. Sessions that exist go on, but one may fail to renew itself. A program that is registered but has no session yet can be pushed out by many registrations, and then has to register again. Block such a sender in your proxy, which alone knows the address it comes from.
- Slow connections that are kept open on purpose are a matter for your proxy. The server does not limit them.
- If the file with the sessions is damaged, nobody gets in. `remote revoke --all` repairs it, and every program connects again.
- Your proxy may log addresses. Those of the sign-in hold short-lived one-time values.
- Any program under your user account can end or allow sessions, just as it can use your GitHub CLI login.

## What was tried

The OAuth client of the MCP SDK signed in, read, asked for more, wrote, renewed its token and was turned away after a revocation, through a TLS proxy on the same computer. **Not tried:** a real public address, Caddy or Nginx, and the apps of Claude, ChatGPT or others.
