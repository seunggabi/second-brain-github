"""Local Streamable HTTP MCP and REST access to the memory tools. Runs only when started by hand.

The token is new for every run. It is written to a private file, never printed, and removed when the server stops.
"""
import asyncio
import base64
import contextlib
import copy
import hashlib
import json
import logging
import os
import re
import secrets
import socket
import sys
import tempfile
import uuid

import uvicorn
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

import brain
import dashboard
import operations
import overview
import preferences
import store
import trash
from cli import Parser

HOST = "127.0.0.1"
PORT = 8766
# The largest real request is an edit in the original format: a 950 KB note sent twice.
BODY_LIMIT = 2 * 1024 * 1024
REMEMBERED_KEYS = 200
STOP_SECONDS = 10

# Upstream paths where one exists. Fixed arguments come last and cannot be overridden.
ROUTES = (
    ("GET", "/recall", "recall", {}),
    ("GET", "/entry", "get", {}),
    ("GET", "/entry/history", "history", {}),
    ("GET", "/projects", "list_projects", {}),
    ("GET", "/connections", "connections", {}),
    ("GET", "/brief", "brief", {}),
    ("GET", "/digest", "digest", {}),
    ("GET", "/prompt-capsules/core", "get_prompt_capsule", dict(kind="core")),
    ("GET", "/prompt-capsules/project", "get_prompt_capsule", dict(kind="project")),
    ("POST", "/capture", "remember", {}),
    ("POST", "/append", "append", {}),
    ("POST", "/update", "update", {}),
    ("POST", "/status", "set_status", {}),
    ("POST", "/forget", "forget", {}),
    ("POST", "/undo", "undo", {}),
    ("POST", "/link", "link", {}),
    ("POST", "/unlink", "unlink", {}),
    ("POST", "/loops/resolve", "resolve", {}),
    ("POST", "/loops/move", "move_task", {}),
)


def problem(request_id, status, message, kind, **headers):
    return JSONResponse(dict(error=message, kind=kind, request_id=request_id), status, headers)


class Gate:
    """Check every request before any other code sees it."""

    def __init__(self, app, token, address):
        self.app, self.token, self.address = app, token.encode(), address

    def refusal(self, scope):
        headers = Headers(scope=scope)
        # The socket address stays trustworthy even if someone serves this app on another interface.
        if (scope.get("server") or [None])[0] != HOST or headers.getlist("host") != [self.address]:
            return 403, "This server answers only on its own local address.", "forbidden"
        # No page is served here, so a request with an origin comes from some other website.
        if "origin" in headers:
            return 403, "Requests from web pages are not accepted.", "forbidden"
        sent = headers.getlist("authorization")
        scheme, _, token = (sent[0] if len(sent) == 1 else "").partition(" ")
        if scheme.lower() != "bearer" or not secrets.compare_digest(token.encode(), self.token):
            return 401, "Send the bearer token from the token file.", "unauthorized"
        return None

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request_id = uuid.uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id

        async def reply(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).update(
                    {"X-Request-ID": request_id, "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
            await send(message)

        refused, body, more = self.refusal(scope), bytearray(), True
        while more and not refused:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body += message.get("body", b"")
            more = message.get("more_body", False)
            if len(body) > BODY_LIMIT:
                refused = 413, "The request is too large.", "too_large"
        if refused:
            headers = {"WWW-Authenticate": "Bearer"} if refused[0] == 401 else {}
            return await problem(request_id, *refused, **headers)(scope, receive, reply)
        waiting = [dict(type="http.request", body=bytes(body), more_body=False)]

        async def replay():
            return waiting.pop() if waiting else await receive()
        await self.app(scope, replay, reply)


async def call_tool(name, arguments):
    # shortcut: tools run in their own event loop so that a slow GitHub call blocks nobody else. A tool that talks
    # back to its client while running would need the main loop.
    return await run_in_threadpool(lambda: asyncio.run(brain.server.call_tool(name, arguments)))


async def run_tool(name, arguments):
    try:
        result = await call_tool(name, arguments)
    except ToolError as error:
        raise error.__cause__ or ValueError(str(error)) from None
    # FastMCP returns a pair for tools with an output schema, and otherwise only the JSON text.
    return result[1].get("result", result[1]) if isinstance(result, tuple) else json.loads(result[0].text)


def list_entries(in_trash, project="", tag="", limit="50", cursor="", after="", before=""):
    """Return one page, newest first. The cursor holds a position, so it survives changes between pages."""
    if not (limit.isascii() and limit.isdigit() and len(limit) < 4 and 1 <= int(limit) <= 100):
        raise ValueError("limit must be between 1 and 100.")

    def position(row):
        return [row["created_at"], row["id"]]
    rows = sorted(brain.listed(store.load(), project, tag, in_trash, after, before), key=position, reverse=True)
    if cursor:
        try:
            created, key = json.loads(base64.urlsafe_b64decode(cursor))
            rows = [r for r in rows if position(r) < [created, key]]
        except (ValueError, TypeError):
            raise ValueError("Unknown cursor.") from None
    page, more = rows[:int(limit)], len(rows) > int(limit)
    return dict(entries=page, next_cursor=base64.urlsafe_b64encode(
        json.dumps(position(page[-1])).encode()).decode() if more else None)


def trashed(**given):
    """List the trash and say after how many days a note there is deleted for good, or None for never."""
    return dict(list_entries(True, **given), delete_after_days=trash.days())


def config():
    return dict(repo=store.repository(), semantic_model=brain.model_state(), mcp_path="/mcp",
                note_limit_bytes=store.NOTE_LIMIT, body_limit_bytes=BODY_LIMIT, page_limit=100, settings=preferences.listed(), search_order=preferences.ranking(),
                settings_change="Change a setting in the dashboard or with cli.py settings. This server only reads them, because "
                                "every program that calls it counts as an AI client, which must not change what is kept or hidden.")


def quota():
    """Report what is left of the hourly GitHub allowance. Asking does not use it."""
    found = store.api("rate_limit")["resources"]
    return {name: {k: found[name][k] for k in ("limit", "remaining", "reset")} for name in ("core", "graphql")}


def most_recalled(limit="10", project=""):
    if not re.fullmatch("[0-9]{1,3}", limit):
        raise ValueError("Limit must be between 1 and 100.")
    return brain.most_recalled(int(limit), project)


def stats(project="", period="days"):
    snapshot = store.load()
    return overview.statistics(snapshot, brain.named_project(snapshot, project), period)


def graph(project="", seed="", limit=str(overview.MAP_NOTES)):
    if not re.fullmatch("0*[1-9][0-9]*", limit, re.ASCII):
        raise ValueError(f"limit must be a whole number from 1. More than {overview.MAP_LIMIT} counts as {overview.MAP_LIMIT}.")
    snapshot = store.load()
    # Python refuses to read a number of thousands of digits.
    return overview.library_map(snapshot, brain.named_project(snapshot, project), seed, int(limit.lstrip("0")[:5]))


def conditional(request, body):
    """Answer with an ETag, or with 304 and no body when the client has this answer already."""
    # The whole answer counts: which slots are empty can change while the text stays.
    tag = f'"{hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()}"'
    known = [t.strip().removeprefix("W/") for t in ",".join(request.headers.getlist("if-none-match")).split(",")]
    return Response(status_code=304, headers={"ETag": tag}) if {tag, "*"} & set(known) else JSONResponse(body, headers={"ETag": tag})


def check_names(given, allowed):
    # A misspelled project filter must not quietly return every project. The name itself is not repeated.
    if set(given) - set(allowed):
        raise ValueError(f"Unknown parameter. Use: {', '.join(allowed) or 'none'}.")


def query(request):
    # With a repeated filter the last value would win, so an empty one could widen the answer to every project.
    if len(request.query_params.multi_items()) != len(request.query_params):
        raise ValueError("Send each parameter once.")
    return dict(request.query_params)


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError
    return dict(pairs)


async def answer(request, work):
    """Run work() and return its (body, status), describing failures the way the dashboard does."""
    try:
        return await work(), 200
    except Exception as error:
        body, status = await run_in_threadpool(dashboard.failure, error)
        if status == 500:
            print(f"Request {request.state.request_id} failed: {type(error).__name__}", file=sys.stderr)
        return dict(body, request_id=request.state.request_id), status


def tool_route(method, path, name, fixed):
    async def arguments(given):
        schema = next(t.inputSchema for t in await brain.server.list_tools() if t.name == name)
        check_names(given, [p for p in schema["properties"] if p not in fixed])
        return {**given, **fixed}

    async def read(request):
        async def work():
            return await run_tool(name, await arguments(query(request)))
        body, status = await answer(request, work)
        return conditional(request, body) if name == "get_prompt_capsule" and status == 200 else JSONResponse(body, status)

    async def write(request):
        request_id, raw = request.state.request_id, await request.body()
        if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
            return problem(request_id, 415, "Send application/json.", "invalid")

        async def work():
            try:
                given = json.loads(raw, object_pairs_hook=unique)
            except (ValueError, RecursionError):
                given = None
            if not isinstance(given, dict):
                raise ValueError("Send one JSON object without repeated names.")
            return await run_tool(name, await arguments(given))

        key, keys = request.headers.get("idempotency-key"), request.app.state.keys
        if key is None:
            return JSONResponse(*await answer(request, work))
        if not 1 <= len(key) <= 200:
            return problem(request_id, 400, "Idempotency-Key must have 1 to 200 characters.", "invalid")
        digest = hashlib.sha256(path.encode() + b"\0" + raw).digest()
        if key in keys:
            known, result = keys[key]
            if known != digest:
                return problem(request_id, 422, "This Idempotency-Key was used for another request.", "invalid")
            if result is None:
                return problem(request_id, 409, "This request is still running.", "running")
            async def access():
                await run_in_threadpool(lambda: store.repository_info(store.repository()))
            # The result can hold the text of notes, and the account can have changed or lost access.
            denied, status = await answer(request, access)
            return JSONResponse(denied, status) if status != 200 else JSONResponse(*result, {"Idempotency-Replayed": "true"})
        if len(keys) >= REMEMBERED_KEYS:
            # Forgetting a running request would let its repeat run a second time.
            finished = next((k for k, (_, result) in keys.items() if result is not None), None)
            if finished is None:
                return problem(request_id, 503, "Too many requests are running. Try again later.", "busy")
            del keys[finished]
        keys[key] = digest, None
        # The keys here last for this run. The operation is remembered on disk, so a repeat after a restart is safe too.
        token = operations.CURRENT.set(hashlib.sha256(f"{path} {key}".encode()).hexdigest())
        try:
            result = await answer(request, work)
        finally:
            operations.CURRENT.reset(token)
        if result[1] in (400, 409):
            # Nothing was written, so the same key may try again. Any other failure may have reached GitHub.
            keys.pop(key, None)
        else:
            keys[key] = digest, result
        return JSONResponse(*result)
    return Route(path, read if method == "GET" else write, methods=[method])


def plain_route(path, function, *names):
    def as_client(given):
        # The thread has its own copy of the context, so this ends with the request.
        store.WRITER.set(store.CLIENT)
        return function(**given)

    async def read(request):
        async def work():
            given = query(request)
            check_names(given, names)
            return await run_in_threadpool(as_client, given)
        return JSONResponse(*await answer(request, work))
    return Route(path, read, methods=["GET"])


async def http_problem(request, error):
    message, kind = ("Unknown path.", "not_found") if error.status_code == 404 else ("Wrong method.", "invalid")
    return problem(request.state.request_id, error.status_code, message, kind, **(error.headers or {}))


class McpEndpoint:
    def __init__(self, manager):
        self.manager = manager

    async def __call__(self, scope, receive, send):
        await self.manager.handle_request(scope, receive, send)


def create_app(token, address, on_stop=lambda: None):
    """Build a server for one run. address is the exact host:port that clients must use."""
    # A copy, so that the stdio server keeps its own way of calling tools.
    mcp = copy.copy(brain.server._mcp_server)
    mcp.request_handlers = dict(mcp.request_handlers)
    # FastMCP validates the arguments itself, without repeating rejected values.
    mcp.call_tool(validate_input=False)(call_tool)
    manager = StreamableHTTPSessionManager(mcp, json_response=True, stateless=True)

    @contextlib.asynccontextmanager
    async def lifespan(app):
        try:
            async with manager.run():
                yield
        finally:
            on_stop()

    paging = "project", "tag", "limit", "cursor", "after", "before"
    app = Starlette(lifespan=lifespan, exception_handlers={HTTPException: http_problem}, routes=[
        Route("/mcp", McpEndpoint(manager), methods=["POST"]),
        plain_route("/health", lambda: dict(status="ok")),
        plain_route("/config", config),
        plain_route("/quota", quota),
        plain_route("/stats", stats, "project", "period"),
        plain_route("/graph", graph, "project", "seed", "limit"),
        plain_route("/stats/recalled", most_recalled, "limit", "project"),
        plain_route("/list", lambda **given: list_entries(False, **given), *paging),
        plain_route("/trash", trashed, *paging),
        *(tool_route(*route) for route in ROUTES)])
    app.state.keys = {}
    return Gate(app, token, address)


def write_token(token, port):
    path = store.cache_path(store.repository()).parent / f"http-{port}.token"
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # A new file is always 0600. Replacing also drops an old file or symbolic link with wider access.
    handle, temporary = tempfile.mkstemp(dir=path.parent)
    with os.fdopen(handle, "w") as file:
        file.write(token)
    os.replace(temporary, path)
    return path


def remove_token(path, token):
    # A new server on this port may have replaced the file while this one was still stopping.
    with contextlib.suppress(OSError):
        if path.read_text() == token:
            path.unlink()


def main(argv=None):
    parser = Parser(prog="http_api.py", description=__doc__, allow_abbrev=False)
    parser.add_argument("--port", type=int, default=PORT, help=f"local port, {PORT} by default; 0 picks a free one")
    port = parser.parse_args(argv).port
    # Library logs can contain whole messages, and so note text.
    logging.disable(logging.CRITICAL)
    try:
        # Taking the port first means the token file always belongs to the server that answers on it.
        listener = socket.create_server((HOST, port))
        port, token = listener.getsockname()[1], secrets.token_urlsafe(32)
        path = write_token(token, port)
    except (ValueError, OSError, OverflowError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    address = f"{HOST}:{port}"
    print(f"MCP: http://{address}/mcp\nREST: http://{address}\nToken file: {path}\nPress Ctrl+C to stop.", flush=True)
    app = create_app(token, address, on_stop=lambda: remove_token(path, token))
    with contextlib.suppress(KeyboardInterrupt):
        uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False, server_header=False, ws="none",
                                      proxy_headers=False, timeout_graceful_shutdown=STOP_SECONDS)).run(sockets=[listener])
    # A second Ctrl+C skips the normal shutdown.
    remove_token(path, token)
    return 0


if __name__ == "__main__":
    sys.exit(main())
