"""Sign-in for programs on other computers: who may connect, and until when. Used only with http_api.py --public-url.

The protocol itself comes from mcp.server.auth. Only hashes of codes and tokens are kept, in one private file.
"""
import contextlib
import hashlib
import html
import json
import re
import secrets
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

from mcp.server.auth.handlers.authorize import AuthorizationHandler
from mcp.server.auth.handlers.metadata import MetadataHandler
from mcp.server.auth.provider import (AccessToken, AuthorizationCode, AuthorizeError, RefreshToken, RegistrationError,
                                      TokenError, construct_redirect_uri)
from mcp.server.auth.routes import build_metadata, create_auth_routes, create_protected_resource_routes
from mcp.server.auth.settings import ClientRegistrationOptions, RevocationOptions
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from pydantic import AnyHttpUrl
from starlette.responses import HTMLResponse, RedirectResponse
from starlette.routing import Route

import excluded
import store

SCOPES = ("read", "write")
# The scope of every tool and REST address. What is not listed here is closed to remote programs.
NEEDS = {name: scope for scope, names in dict(
    read="""search_memories recall get list_recent history list_projects connections brief get_prompt_capsule digest review_stale
        suggest_links suggest_merges review_held identity explore_memory find_memories list_tags check_links blocked_tasks issue_work get_handoff
        list_decisions calibration standing_instructions
        /mcp /health /config /quota /stats /graph /stats/recalled /list /trash /recall /entry /entry/history /projects
        /connections /brief /digest /prompt-capsules/core /prompt-capsules/project""",
    write="""save_memory update_memory delete_memory remember append update set_status forget undo move_project link unlink resolve
        move_task save_digest keep bulk_edit undo_bulk set_project rename_tag set_repeat finish_occurrence record_decision
        resolve_decision claim_task draft_handoff
        /capture /append /update /status /forget /undo /link /unlink /loops/resolve /loops/move""").items()
    for name in names.split()}
# What is open without a session. Everything else is closed, also an address that somebody adds and names nowhere.
OPEN = ("/register", "/authorize", "/authorize/wait", "/token", "/revoke", "/.well-known/oauth-authorization-server",
        "/.well-known/oauth-protected-resource/mcp")
# Closed on purpose, because an instruction reaches every other AI at once. store.admit() keeps the other tools from it.
CLOSED = ("add_standing_instruction", "set_standing_instruction")
WAIT_SECONDS, CODE_SECONDS, ACCESS_SECONDS = 600, 300, 3600
# A session that is not used for this long ends.
IDLE_SECONDS = 30 * 24 * 3600
CLIENT_SECONDS = 24 * 3600
CLIENTS, WAITING, SESSIONS, WRONG_TRIES = 200, 150, 50, 5
# Requests in one minute, for everybody together. Each address has its own count, so a flood of one leaves the others open.
# At 10 a minute neither the clients nor the waiting requests above can be filled before the old ones end.
PER_MINUTE = {"/register": 10, "/authorize": 10, "/token": 60, "/revoke": 60, "wrong token": 60}
OTHERS_PER_MINUTE, SESSION_PER_MINUTE = 300, 120
OPEN_BODY_LIMIT = 64 * 1024
# Letters that nobody confuses, and no vowels, so that no words appear.
LETTERS = "BCDFGHJKLMNPQRSTVWXZ"


# What a row of the file has at least. One without is damaged.
NEEDED = dict(clients={"name", "redirects", "created"}, waiting={"client", "name", "scopes", "page", "until", "answer"}, sessions={
    "client", "name", "scopes", "resource", "family", "code", "created", "used", "access", "access_until", "access_scopes", "refresh", "refresh_until"})
LOOPBACK = ("127.0.0.1", "localhost", "::1")


def hashed(value):
    return hashlib.sha256(value.encode()).hexdigest()


def shown(text, limit=80):
    """Text that a client chose, without characters that move the cursor or turn the writing direction."""
    return " ".join("".join(c if c.isprintable() else " " for c in text or "").split())[:limit] or "(no name)"


def state_path():
    # Not *.json, because every *__*.json here counts as a copy of a repository.
    return store.cache_path(store.repository()).with_name(
        "remote-" + store.cache_path(store.repository()).stem + ".state")


class Sessions:
    """Every call reads the file again, so a session that the owner ends in a terminal is closed at once."""

    def __init__(self, path, now=time.time):
        self.path, self.now = path, now
        self.seen, self.known = None, {}

    def read(self):
        try:
            state = json.loads(self.path.read_text())
            if not all(NEEDED[part] <= set(row) for part in NEEDED for row in state[part].values()):
                raise ValueError
            return self.current(state)
        except FileNotFoundError:
            return dict(clients={}, waiting={}, sessions={}, wrong=[])
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            raise ValueError("The file with the remote sessions is damaged, so nobody can connect from another computer. To repair it, "
                             "run: remote revoke --all. Every program then has to connect again.") from None

    def current(self, state):
        """Drop what has ended."""
        now = self.now()
        state["waiting"] = {k: w for k, w in state["waiting"].items() if w["until"] > now}
        state["sessions"] = {k: s for k, s in state["sessions"].items() if s["refresh_until"] > now}
        used = {row["client"] for part in ("waiting", "sessions") for row in state[part].values()}
        state["clients"] = {k: c for k, c in state["clients"].items() if k in used or c["created"] + CLIENT_SECONDS > now}
        state["wrong"] = [t for t in state["wrong"] if t + WAIT_SECONDS > now]
        return state

    @contextlib.contextmanager
    def change(self):
        """Yield the state and write it afterwards. A failed write is an error: a revoked session must not come back."""
        with store.locked(self.path):
            state = self.read()
            yield state
            excluded.replace(self.path, json.dumps(state), follow=False)

    def add_client(self, key, name, redirects):
        with self.change() as state:
            used = {row["client"] for part in ("waiting", "sessions") for row in state[part].values()}
            unused = [k for k in state["clients"] if k not in used]
            if len(state["clients"]) >= CLIENTS:
                if not unused:
                    raise ValueError("Too many clients are registered.")
                # The oldest goes, so that somebody who registers many cannot keep a new client out.
                del state["clients"][unused[0]]
            state["clients"][key] = dict(name=shown(name), redirects=redirects, created=self.now())

    def ask(self, client, scopes, **request):
        """Keep a request until the owner answers. Return the secret name of its page."""
        page, code = secrets.token_urlsafe(32), "".join(secrets.choice(LETTERS) for _ in range(8))
        with self.change() as state:
            if len(state["waiting"]) >= WAITING:
                raise ValueError("Too many requests are waiting for the owner. Try again in ten minutes.")
            state["waiting"][code] = dict(request, client=client, name=state["clients"][client]["name"], scopes=scopes,
                                          page=hashed(page), until=self.now() + WAIT_SECONDS, answer=None)
        return page

    def find(self, code):
        """Return what waits under a pairing code, for the owner. Too many wrong codes end every waiting request."""
        code = "".join(c for c in code.upper() if c.isalpha())
        with self.change() as state:
            waiting = state["waiting"].get(code)
            if waiting and waiting["answer"] is None:
                return code, waiting
            state["wrong"].append(self.now())
            if len(state["wrong"]) >= WRONG_TRIES:
                state["waiting"], state["wrong"] = {}, []
        raise ValueError("No request waits under this code. Codes end after 10 minutes, and after 5 wrong ones.")

    def decide(self, code, yes):
        with self.change() as state:
            waiting = state["waiting"].get(code)
            if not waiting or waiting["answer"] is not None:
                raise ValueError("This request ended while it was waiting for your answer. Connect again.")
            if yes and len(state["sessions"]) >= SESSIONS:
                raise ValueError("Too many sessions. End one first: remote revoke ID")
            waiting.update(answer=yes, until=self.now() + CODE_SECONDS)

    def page(self, page):
        """Return what the page shows, and with the answer yes the one-time code, once."""
        digest = hashed(page)
        found = next(((k, w) for k, w in self.read()["waiting"].items() if w["page"] == digest), None)
        if not found or found[1]["answer"] is None:
            return found and dict(found[1], pairing=found[0])
        with self.change() as state:
            waiting = state["waiting"].get(found[0])
            if not waiting or waiting["page"] != digest:
                return None
            if not waiting["answer"]:
                del state["waiting"][found[0]]
                return dict(waiting, pairing=found[0])
            code = secrets.token_urlsafe(32)
            waiting.update(page="", code=hashed(code), until=self.now() + CODE_SECONDS)
            return dict(waiting, pairing=found[0], secret=code)

    def by_code(self, client, code):
        """Return the approved request of a one-time code. A code that was used before ends the session it opened."""
        digest = hashed(code)
        state = self.read()
        for waiting in state["waiting"].values():
            if waiting.get("code") == digest and waiting["client"] == client:
                return waiting
        for key, session in state["sessions"].items():
            if session["code"] == digest and session["client"] == client:
                self.revoke(key)
        return None

    def open(self, client, code):
        """Turn a one-time code into a session. Return its first pair of tokens."""
        with self.change() as state:
            pairing = next((k for k, w in state["waiting"].items()
                            if w.get("code") == hashed(code) and w["client"] == client), None)
            if not pairing:
                raise ValueError("The code was used or has ended.")
            asked = state["waiting"].pop(pairing)
            # The family stays the same in every refresh token of a session, so an old one can be told from a guess.
            family = secrets.token_urlsafe(32)
            session = dict(client=client, name=asked["name"], scopes=asked["scopes"], resource=asked["resource"],
                           family=hashed(family), code=hashed(code), created=self.now(), used=self.now())
            state["sessions"][secrets.token_hex(4)] = session
            return self.fresh(session, family, session["scopes"])

    def fresh(self, session, family, scopes):
        access, refresh = secrets.token_urlsafe(32), f"{family}.{secrets.token_urlsafe(32)}"
        # Less can be asked for one access token. The session keeps what the owner allowed.
        session.update(access=hashed(access), access_scopes=list(scopes), access_until=int(self.now()) + ACCESS_SECONDS,
                       refresh=hashed(refresh), refresh_until=int(self.now()) + IDLE_SECONDS)
        return access, refresh

    def by_refresh(self, client, token):
        """Return the session of a refresh token. One that was replaced is in two hands, so it ends the session."""
        family = hashed(token.partition(".")[0])
        for key, session in self.read()["sessions"].items():
            if session["family"] == family and session["client"] == client:
                if session["refresh"] == hashed(token):
                    return key, session
                self.revoke(key)
        return None

    def rotate(self, client, token, scopes):
        with self.change() as state:
            session = next((s for s in state["sessions"].values()
                            if s["refresh"] == hashed(token) and s["client"] == client), None)
            if not session or not set(scopes) <= set(session["scopes"]):
                raise ValueError("The refresh token was used or has ended.")
            session["used"] = self.now()
            return self.fresh(session, token.partition(".")[0], scopes)

    def by_access(self, token):
        # Each write makes a new file, so a guessed token costs no second reading and a revocation still counts at once.
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            self.seen, self.known = None, {}
            return None
        seen = stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size
        if seen != self.seen:
            self.known = {s["access"]: (key, s) for key, s in self.read()["sessions"].items()}
            self.seen = seen
        found = self.known.get(hashed(token))
        return found if found and found[1]["access_until"] > self.now() else None

    def knows(self, token):
        """Tell whether by_access found this token just now, even if it has expired."""
        return hashed(token) in self.known

    def touch(self, key, session):
        """Note that a session was used, at most once a minute, so that a read does not become a write each time."""
        if session["used"] + 60 <= self.now():
            with self.change() as state:
                if key in state["sessions"]:
                    state["sessions"][key]["used"] = self.now()

    def revoke(self, key):
        with self.change() as state:
            return state["sessions"].pop(key, None) is not None

    def revoke_all(self):
        """End everything, also when the file cannot be read."""
        with store.locked(self.path):
            excluded.replace(self.path, json.dumps(dict(clients={}, waiting={}, sessions={}, wrong=[])), follow=False)


def safe_redirect(address):
    """Accept https, or http to the computer of the client itself, which never leaves that computer."""
    parts = urlsplit(address)
    return len(address) <= 500 and address.isascii() and "@" not in parts.netloc and not parts.fragment and bool(parts.hostname) and (
        parts.scheme == "https" or parts.scheme == "http" and parts.hostname in LOOPBACK)


def public_address(url):
    """Return https://host[:port] as clients send it, or fail."""
    found = re.fullmatch(r"https://([a-z0-9](?:[a-z0-9.-]*[a-z0-9])?)(:[1-9][0-9]{0,4})?/?", url.lower())
    if not found:
        raise ValueError("--public-url needs an address like https://memory.example.org, without a path or a user name.")
    if int((found[2] or ":443")[1:]) > 65535:
        raise ValueError("The port in --public-url must be at most 65535.")
    return f"https://{found[1]}{'' if found[2] in (None, ':443') else found[2]}"


class Limits:
    """Count requests in the current minute. The counts of the last minute are dropped, so they never pile up."""

    def __init__(self, now=time.time):
        self.now, self.minute, self.counts = now, None, Counter()

    def full(self, name, most):
        minute = int(self.now() // 60)
        if minute != self.minute:
            self.minute, self.counts = minute, Counter()
        self.counts[name] += 1
        return self.counts[name] > most


class Provider:
    """Answer the questions of mcp.server.auth from the sessions file. address is https://host without a path."""

    def __init__(self, sessions, address):
        self.sessions, self.address = sessions, address

    def ours(self, resource):
        return resource in (self.address, self.address + "/", self.address + "/mcp")

    async def get_client(self, client_id):
        row = self.sessions.read()["clients"].get(client_id)
        # Registering gives nothing yet, so a client may ask for each scope. The owner decides on every request.
        return row and OAuthClientInformationFull(client_id=client_id, redirect_uris=row["redirects"], client_name=row["name"],
                                                  token_endpoint_auth_method="none", scope=" ".join(SCOPES))

    async def register_client(self, client):
        redirects = [str(u) for u in client.redirect_uris or ()]
        if not 1 <= len(redirects) <= 5 or not all(map(safe_redirect, redirects)):
            raise RegistrationError("invalid_redirect_uri", "Use 1 to 5 redirect addresses with https, or http on localhost.")
        try:
            self.sessions.add_client(client.client_id, client.client_name, redirects)
        except ValueError as error:
            raise RegistrationError("invalid_client_metadata", str(error)) from None
        # Every client is public and proves itself with PKCE, so there is no client secret to keep. The answer says so.
        client.token_endpoint_auth_method, client.client_secret, client.client_secret_expires_at = "none", None, None

    async def authorize(self, client, params):
        if not self.ours(params.resource):
            raise AuthorizeError("invalid_request", f"Send resource={self.address}/mcp.")
        if len(params.code_challenge) != 43 or len(params.state or "") > 2000:
            raise AuthorizeError("invalid_request", "Send an S256 code_challenge, and a state of at most 2000 characters.")
        # Every writing tool answers with notes, so writing without reading would be a promise that is not kept.
        scopes = list(SCOPES) if "write" in (params.scopes or ()) else ["read"]
        try:
            page = self.sessions.ask(client.client_id, scopes, redirect=str(params.redirect_uri), state=params.state,
                                     explicit=params.redirect_uri_provided_explicitly, challenge=params.code_challenge,
                                     resource=self.address)
        except ValueError as error:
            raise AuthorizeError("temporarily_unavailable", str(error)) from None
        return f"{self.address}/authorize/wait?request={page}"

    async def load_authorization_code(self, client, code):
        row = self.sessions.by_code(client.client_id, code)
        return row and AuthorizationCode(code=code, scopes=row["scopes"], expires_at=row["until"], client_id=row["client"],
                                         code_challenge=row["challenge"], redirect_uri=row["redirect"],
                                         redirect_uri_provided_explicitly=row["explicit"], resource=row["resource"])

    async def exchange_authorization_code(self, client, code):
        try:
            return self.tokens(self.sessions.open(client.client_id, code.code), code.scopes)
        except ValueError as error:
            raise TokenError("invalid_grant", str(error)) from None

    async def load_refresh_token(self, client, token):
        found = self.sessions.by_refresh(client.client_id, token)
        return RefreshToken(token=token, client_id=client.client_id, scopes=found[1]["scopes"],
                            expires_at=found[1]["refresh_until"]) if found and found[1]["resource"] == self.address else None

    async def exchange_refresh_token(self, client, token, scopes):
        try:
            return self.tokens(self.sessions.rotate(client.client_id, token.token, scopes), scopes)
        except ValueError as error:
            raise TokenError("invalid_grant", str(error)) from None

    def tokens(self, pair, scopes):
        return OAuthToken(access_token=pair[0], expires_in=ACCESS_SECONDS, scope=" ".join(scopes), refresh_token=pair[1])

    def session(self, token):
        """Return (ID, session) of an access token for this address, or None."""
        found = self.sessions.by_access(token)
        # The owner can start the server under another address. What was allowed for the old one ends there.
        return found if found and found[1]["resource"] == self.address else None

    async def load_access_token(self, token):
        found = self.session(token)
        return AccessToken(token=token, client_id=found[1]["client"], scopes=found[1]["access_scopes"], subject=found[0],
                           expires_at=found[1]["access_until"], resource=found[1]["resource"]) if found else None

    async def revoke_token(self, token):
        found = self.sessions.by_access(token.token) or self.sessions.by_refresh(token.client_id, token.token)
        if found:
            self.sessions.revoke(found[0])


def allowed(scopes):
    return " and ".join(ALLOWS[s] for s in scopes)


# There are two attacks: somebody opens the page and sends the code, or sends a link that leads the access to an address of theirs.
WRONG_PLACE = ("Say no if it is not the address of the program that you are connecting. A right address alone is no proof: "
               "someone else may have opened the page, and then they get the access.")
ATTACK = ("Approve only when you started this yourself, just now, from your own program. A code or a link that somebody sent you "
          "is an attack, also when it says Claude or ChatGPT.")


def target_of(waiting):
    """Return the whole host and port that get the access, and a sentence when they are on the computer of the browser.

    The address was stored in ASCII, so a letter that only looks like another one shows as xn--."""
    parts = urlsplit(waiting["redirect"])
    return parts.netloc, "This is a program on the computer where the browser runs. " if parts.hostname in LOOPBACK else ""


def ago(waiting, now):
    """Say when a request that has no answer yet was made."""
    seconds = max(0, int(now - waiting["until"] + WAIT_SECONDS))
    return f"{seconds // 60} minutes ago" if seconds >= 120 else f"{seconds} seconds ago"


def command(action, target="", every=False):
    """Run cli.py remote on the computer of the owner."""
    sessions = Sessions(state_path())
    if bool(target) != (action == "approve" or action == "revoke" and not every) or every and action != "revoke":
        raise ValueError("Use: remote approve CODE, remote sessions, remote revoke ID or remote revoke --all.")
    if action == "sessions":
        when = lambda seconds: datetime.fromtimestamp(seconds, timezone.utc).isoformat(timespec="seconds")
        return dict(sessions=[dict(id=key, label=s["name"], scopes=s["scopes"], created=when(s["created"]), last_used=when(s["used"]),
                                   address=s["resource"]) for key, s in sessions.read()["sessions"].items()])
    if every:
        sessions.revoke_all()
        return dict(revoked="all")
    if action == "revoke":
        if not sessions.revoke(target):
            raise ValueError("No session has this ID. List them with: remote sessions")
        return dict(revoked=target)
    # An answer that comes from a pipe or an option could be given without the owner.
    if not sys.stdin.isatty():
        raise ValueError("Approve at a terminal, because you have to read what you allow.")
    code, asked = sessions.find(target)
    place, local = target_of(asked)
    print(f"A program that calls itself: {asked['name']}\nThe other side chose this name.\nIt wants to {allowed(asked['scopes'])}.\n"
          f"Asked {ago(asked, sessions.now())}.\n\nAfter a yes, the browser that opened the page is told to take the access to this address:\n\n  {place}\n\n{local}{WRONG_PLACE}\n"
          f"{ATTACK}", file=sys.stderr)
    yes = input(f"Did you start this yourself just now, from your own program, and does {place} belong to it? [y/N] ").strip().lower() == "y"
    sessions.decide(code, yes)
    return dict(allowed=yes, label=asked["name"], scopes=asked["scopes"])


PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">{refresh}
<title>Connect to your memory</title><h1>{title}</h1>{body}</html>"""
ALLOWS = dict(read="read all your notes", write="add, change and delete notes")


def page(title, body, refresh=0, status=200):
    """refresh: after how many seconds the page loads again by itself."""
    return HTMLResponse(PAGE.format(title=title, body=body, refresh=f'<meta http-equiv="refresh" content="{refresh}">' if refresh else ""), status, {
        "Content-Security-Policy": "default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer"})


def routes(provider):
    """The addresses that are open without a session: what OAuth needs, and the page that waits for the owner."""
    issuer, options, revocation = AnyHttpUrl(provider.address), ClientRegistrationOptions(
        enabled=True, valid_scopes=list(SCOPES), default_scopes=["read"]), RevocationOptions(enabled=True)
    metadata = build_metadata(issuer, None, options, revocation)
    metadata.token_endpoint_auth_methods_supported = metadata.revocation_endpoint_auth_methods_supported = ["none"]

    async def wait(request):
        found = provider.sessions.page(request.query_params.get("request", ""))
        if not found:
            return page("This request has ended", "<p>Connect again from your program.</p>", status=404)
        if found["answer"] is not None:
            given = dict(code=found["secret"]) if found["answer"] else dict(error="access_denied")
            return RedirectResponse(construct_redirect_uri(found["redirect"], **given, state=found["state"]), 302,
                                    {"Referrer-Policy": "no-referrer"})
        place, local = target_of(found)
        # Without a place to break, the end of a long address would lie outside the window.
        place = "<wbr>".join(html.escape(place[i:i + 20]) for i in range(0, len(place), 20))
        return page("Waiting for the owner", f"<p>A program that calls itself <b>{html.escape(found['name'])}</b> wants to {allowed(found['scopes'])}. "
                    f"The other side chose this name. Asked {ago(found, provider.sessions.now())}.</p>"
                    f"<p>After a yes, the browser that opened this page is told to take the access to this address:</p><p><b>{place}</b></p><p>{local}{WRONG_PLACE}</p>"
                    f"<p><b>{ATTACK}</b></p><p>Then type on the computer that runs the server:</p>"
                    f"<pre>uv run --no-dev python src/cli.py remote approve {found['pairing'][:4]}-{found['pairing'][4:]}</pre>"
                    "<p>This page goes on by itself.</p>", refresh=3)

    async def authorize(request):
        """Show an error here while the owner has approved nothing of this client. Anybody can register an address to be sent to."""
        answer = await AuthorizationHandler(provider).handle(request)
        where, given = answer.headers.get("location", ""), request.query_params if request.method == "GET" else await request.form()
        known = any(s["client"] == given.get("client_id") for s in provider.sessions.read()["sessions"].values())
        if not where or known or where.startswith(f"{provider.address}/authorize/wait?"):
            return answer
        said = parse_qs(urlsplit(where).query).get("error_description", ["The request is not valid."])[-1]
        return page("The program asked in a wrong way", f"<p>{html.escape(shown(said, 500))}</p>", status=400)

    made = create_auth_routes(provider, issuer, None, options, revocation)
    return [Route("/.well-known/oauth-authorization-server", MetadataHandler(metadata).handle, methods=["GET"]),
            *(r for r in made if r.path in ("/register", "/token", "/revoke")),
            Route("/authorize", authorize, methods=["GET", "POST"]), Route("/authorize/wait", wait, methods=["GET"]),
            *create_protected_resource_routes(AnyHttpUrl(provider.address + "/mcp"), [issuer], ["read"])]
