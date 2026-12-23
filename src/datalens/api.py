"""HTTP layer. Single-user: binds to loopback; a token is required to expose it."""

import hmac
import logging
import os
import shutil
import tempfile
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import agent, tools
from .analytics import AnalysisError
from .ingest import MAX_BYTES, IngestError, ingest
from .llm import ProviderError, make_provider
from .profile import profile
from .store import NotFound, Workspace

STATIC = Path(__file__).with_name("static")
LOCAL_HOSTS = ["127.0.0.1", "localhost", "[::1]", "testserver"]
HEADERS = {
    "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                               "frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}
log = logging.getLogger(__name__)


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=4000)


def create_app(workspace: Workspace) -> FastAPI:
    app = FastAPI(title="DataLens", docs_url=None, redoc_url=None)
    token = os.environ.get("DATALENS_TOKEN", "")
    extra = [h.strip() for h in os.environ.get("DATALENS_HOSTS", "").split(",") if h.strip()]

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.url.path.startswith("/api/"):
            if token and not hmac.compare_digest(request.headers.get("authorization", "").encode(),
                                                 f"Bearer {token}".encode()):
                return JSONResponse({"error": "Access token required"}, 401)
            # A custom header cannot be sent cross-site without a CORS preflight, which we never grant.
            if request.method not in ("GET", "HEAD") and request.headers.get("x-datalens") != "1":
                return JSONResponse({"error": "Missing X-DataLens header"}, 403)
            length = request.headers.get("content-length", "0")
            if length.isdigit() and int(length) > MAX_BYTES + 1_000_000:
                return JSONResponse({"error": "Request too large"}, 413)
        response = await call_next(request)
        response.headers.update(HEADERS)
        return response

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOCAL_HOSTS + extra)

    def fail(status):
        async def handler(_request, exc):
            return JSONResponse({"error": str(exc)}, status)
        return handler

    app.add_exception_handler(NotFound, fail(404))
    app.add_exception_handler(AnalysisError, fail(400))
    app.add_exception_handler(IngestError, fail(400))
    app.add_exception_handler(ProviderError, fail(502))

    # Plain `def` endpoints run in a thread pool, so long analyses do not block the server.
    @app.get("/api/status")
    def status():
        try:
            provider = make_provider()
        except (ProviderError, ImportError) as exc:
            return {"provider": "offline", "model": None, "warning": str(exc)}
        return {"provider": provider.name if provider else "offline",
                "model": provider.model if provider else None}

    @app.get("/api/datasets")
    def datasets():
        return workspace.datasets()

    @app.post("/api/datasets")
    def upload(file: Annotated[UploadFile, File()]):
        name = Path(file.filename or "upload").name
        with tempfile.TemporaryDirectory(dir=workspace.root) as tmp:
            target = Path(tmp) / f"upload{Path(name).suffix.lower()}"
            with target.open("wb") as handle:
                shutil.copyfileobj(file.file, handle)
            return ingest(workspace, target, name)

    @app.delete("/api/datasets/{name}")
    def remove(name: str):
        workspace.delete_dataset(name)
        return {"deleted": name}

    @app.get("/api/datasets/{name}/profile")
    def dataset_profile(name: str):
        return profile(workspace, name)

    @app.get("/api/tools")
    def tool_list():
        return {n: {"description": t["description"], "schema": t["schema"]} for n, t in tools.TOOLS.items()}

    @app.post("/api/tools/{name}")
    def run_tool(name: str, params: dict):
        return tools.run(workspace, name, params)

    @app.post("/api/ask")
    def ask(body: Question):
        return agent.ask(workspace, body.question)

    @app.get("/api/messages")
    def messages():
        return workspace.messages()

    @app.delete("/api/messages")
    def clear_messages():
        workspace.clear_messages()
        return {"cleared": True}

    @app.get("/api/analyses")
    def analyses():
        return workspace.analyses()

    @app.get("/api/analyses/{analysis_id}")
    def analysis(analysis_id: str):
        return workspace.analysis(analysis_id)

    @app.post("/api/analyses/{analysis_id}/replay")
    def replay(analysis_id: str):
        return tools.replay(workspace, analysis_id)

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
