"""Try the dashboard with made-up notes, without a GitHub account.

The notes live in this process and a temporary folder. Both are gone when you stop it. Connections to other computers
and other programs are refused.
"""
import asyncio
import base64
import hashlib
import io
import json
import logging
import os
import signal
import socket
import sys
import tempfile
from pathlib import Path

NOTES = (("Library books are due every second Friday", "home", []),
         ("Water the tomatoes in the morning, not at noon", "garden", ["plants"]),
         ("Seed potatoes go in after the last frost", "garden", ["plants"]),
         ("Decision: keep the team calendar in one place", "work", ["decision"]),
         ("부엌 수도꼭지 필터는 석 달마다 바꾼다", "home", []))
# An AI client makes this change, so that there is one to look at and take back.
CHANGED, CHANGE = NOTES[1], "Water the tomatoes at noon"
SESSION = ("When do the seed potatoes go in, and how deep do they have to be?",
           "Remember that the bed next to the shed gets no sun before ten, so the beans go somewhere else.")


class Repository:
    """Just enough of the GitHub API for store.py, in memory."""

    def __init__(self):
        self.files, self.commits = {"README.md": "Demo notes\n"}, 0

    def api(self, path, payload=None):
        sha = {p: hashlib.sha1(b"blob %d\0" % len(t.encode()) + t.encode()).hexdigest() for p, t in self.files.items()}
        head = f"demo{self.commits}"
        if "/git/trees/" in path:
            return dict(truncated=False, tree=[dict(path=p, sha=s, type="blob") for p, s in sha.items()])
        query, values = payload["query"], payload["variables"]
        if query.startswith("mutation"):
            changes = values["input"]["fileChanges"]
            for item in changes["deletions"]:
                del self.files[item["path"]]
            for item in changes["additions"]:
                self.files[item["path"]] = base64.b64decode(item["contents"]).decode()
            self.commits += 1
            return dict(data=dict(createCommitOnBranch=dict(commit=dict(oid=f"demo{self.commits}"))))
        if "visibility" in query:
            return dict(data=dict(repository=dict(visibility="PRIVATE",
                                                  defaultBranchRef=dict(name="main", target=dict(oid=head)))))
        blobs = {sha[p]: t for p, t in self.files.items()}
        wanted = [part.split('"')[0] for part in query.split('oid:"')[1:]]
        return dict(data=dict(repository={f"b{i}": dict(text=blobs[s], isTruncated=False)
                                          for i, s in enumerate(wanted)}))


def refuse_outside(event, args):
    local = ("127.0.0.1", "::1", "localhost", None)
    if (event == "socket.connect" and isinstance(args[1], tuple) and args[1][0] not in local
            or event == "socket.getaddrinfo" and args[0] not in local
            or event == "subprocess.Popen"):
        raise RuntimeError("The demo does not contact other computers or start programs.")


async def change_as_client(saved):
    """Edit a note the way an AI client does: through a tool of the MCP server."""
    from mcp.shared.memory import create_connected_server_and_client_session
    from mcp.types import Implementation

    import brain
    (old, project, _), new = CHANGED, CHANGE
    client = Implementation(name="claude-code", version="demo")
    async with create_connected_server_and_client_session(brain.server._mcp_server, client_info=client) as session:
        done = await session.call_tool("update_memory", dict(
            memory_id=saved[old]["id"], text=new, project=project, expected_text=old, expected_project=project))
        if done.isError:
            raise RuntimeError(done.content[0].text)


def end_session(folder):
    """End a made-up session of Claude Code through the session hook, which keeps it for a review."""
    import excluded
    import hook
    project, transcript = Path(folder, "garden"), Path(folder, ".claude", "projects", "demo.jsonl")
    project.mkdir()
    transcript.parent.mkdir(parents=True)
    transcript.write_text("".join(json.dumps(dict(type="user", cwd=str(project), message=dict(content=text))) + "\n"
                                  for text in SESSION), "utf-8")
    excluded.configure(review=True)
    hook.run("claude", "end", io.BytesIO(json.dumps(dict(
        session_id="demo", cwd=str(project), transcript_path=str(transcript))).encode()))


def free_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def main():
    # A stop and a closed terminal must unwind too, so that the temporary folder is removed. Windows has no SIGHUP.
    for name in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: sys.exit(0))
    with tempfile.TemporaryDirectory(prefix="second-brain-demo-") as folder:
        os.environ.update(BRAIN_REPO="demo/notes", BRAIN_CACHE_DIR=str(Path(folder, "cache")), HOME=folder,
                          HF_HUB_OFFLINE="1", BRAIN_PORT=os.environ.get("BRAIN_DEMO_PORT") or str(free_port()))
        # With the others, the demo would look for a profile or for sessions in the folders of the user.
        for name in ("BRAIN_GH_USER", "BRAIN_PROFILE", "CLAUDE_CONFIG_DIR", "DEVIN_PROJECT_DIR"):
            os.environ.pop(name, None)
        sys.addaudithook(refuse_outside)

        import uvicorn

        import brain
        import store
        repository = Repository()
        store.api = repository.api
        brain.download_model = lambda: None
        brain.model_state = lambda: "missing"
        saved = {text: brain.remember(text, project, tags=tags) for text, project, tags in NOTES}
        logging.getLogger("mcp").setLevel(logging.WARNING)
        asyncio.run(change_as_client(saved))
        end_session(folder)
        import dashboard
        print("Demo with made-up notes. Nothing leaves this computer. Press Ctrl+C to leave; the demo notes are removed.")
        print(f"Open http://{dashboard.ADDRESS}/#token={dashboard.TOKEN}", flush=True)
        server = uvicorn.Server(uvicorn.Config(dashboard.app, host=dashboard.HOST, port=dashboard.PORT, log_level="warning"))
        if hasattr(signal, "SIGHUP"):
            # uvicorn handles SIGTERM itself, but an exit raised inside a request would only end that request.
            signal.signal(signal.SIGHUP, lambda *_: setattr(server, "should_exit", True))
        server.run()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
