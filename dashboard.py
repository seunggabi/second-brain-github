import os
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Route

import brain
import store

ADDRESS = "127.0.0.1:8765"
ROOT = Path(__file__).parent


async def index(request):
    return FileResponse(ROOT / "index.html")


def execute(data):
    action = data["action"]
    if action == "save":
        return brain.save_memory(data["text"], data["project"])
    if action == "update":
        return brain.update_memory(data["id"], data["text"], data["project"],
                                   data["expected_text"], data["expected_project"])
    if action == "delete":
        return brain.delete_memory(data["id"])
    if action == "search":
        records = brain.live(store.load())
        rows = brain.search(records, data["query"], data["project"], data["mode"])[0]
        return dict(repo=os.environ["BRAIN_REPO"], total=len(records),
                    projects=sorted({r["project"] for r in records}), rows=rows)
    raise ValueError("Unsupported request.")


async def api(request):
    if (request.headers.get("origin") != f"http://{ADDRESS}"
            or request.headers.get("content-type") != "application/json"):
        return JSONResponse({}, 403)
    try:
        result = await run_in_threadpool(execute, await request.json())
        return JSONResponse(result)
    except (ValueError, RuntimeError) as error:
        return JSONResponse({"error": str(error)}, 400)
    except Exception:
        return JSONResponse({"error": "Check gh authentication, repository access and model installation."}, 500)


app = Starlette(routes=[Route("/", index), Route("/api", api, methods=["POST"])])


async def protect(request, call_next):
    if request.headers.get("host") != ADDRESS:
        return JSONResponse({}, 403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
        "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    )
    return response


app.add_middleware(BaseHTTPMiddleware, dispatch=protect)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8765)
