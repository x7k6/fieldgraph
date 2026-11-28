"""Fieldgraph's single-user HTTP service.

Run: python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-proxy-headers
The development proxy must preserve the original Host for same-origin writes.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, ParamSpec, TypeVar

import anyio
from fastapi import APIRouter, FastAPI, HTTPException, Path as APIPath, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from starlette.concurrency import run_in_threadpool
from starlette.staticfiles import StaticFiles

from . import api_models as wire
from .api_security import LocalBoundary
from .api_upload import store_file, uploaded_file
from .config import FRONTEND_DIST, Settings

if TYPE_CHECKING:
    from .engine import Engine

VERSION = "1.0.0"
Record = dict[str, Any]
OpaqueID = Annotated[str, APIPath(min_length=1, max_length=256)]
GraphLimit = Annotated[int, Query(ge=1, le=200)]
P = ParamSpec("P")
T = TypeVar("T")


def _index(request: Request) -> Engine:
    engine = request.app.state.engine
    if engine is None:
        raise HTTPException(503, "The local index is not ready.")
    return engine


def _call(operation: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    try:
        return operation(*args, **kwargs)
    except FileNotFoundError as exc:
        raise HTTPException(404, "Path not found in the configured vault.") from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc) or "Invalid input.") from exc
    except PermissionError as exc:
        raise HTTPException(403, "The configured vault is not accessible.") from exc


router = APIRouter(prefix="/api")


@router.get("/health", response_model=wire.Health)
def health(request: Request) -> Record:
    _index(request)
    return {"status": "ok", "version": VERSION}


@router.get("/status", response_model=wire.Status)
def status(request: Request) -> Record:
    index_status = _call(_index(request).status)
    return {**index_status, "watch": request.app.state.watcher.status()}


@router.get("/documents", response_model=wire.DocumentList)
def documents(
    request: Request,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> Record:
    return _call(_index(request).documents, limit, offset)


@router.get("/documents/{id}", response_model=wire.DocumentDetail)
def document(request: Request, id: OpaqueID,
             limit: Annotated[int, Query(ge=1, le=100)] = 100,
             offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
             chunk: Annotated[str | None, Query(min_length=1, max_length=256)] = None) -> Record:
    result = _call(_index(request).document, id, limit=limit, offset=offset, chunk=chunk)
    if result is None:
        raise HTTPException(404, "Document not found.")
    return result


# Automatic File() injection would parse the form with framework-default part
# counts. Document the body explicitly, and parse it once with our strict limits.
_UPLOAD_BODY = {
    "requestBody": {
        "required": True,
        "content": {"multipart/form-data": {"schema": {
            "type": "object", "required": ["file"], "additionalProperties": False,
            "properties": {"file": {"type": "string", "format": "binary"}},
        }}},
    }
}


@router.post(
    "/upload", response_model=wire.Document, status_code=201, openapi_extra=_UPLOAD_BODY,
    responses={200: {"model": wire.Document, "description": "Existing document replaced"},
               413: {"description": "Upload too large"}, 415: {"description": "Unsupported file or media type"}},
)
async def upload(request: Request, response: Response) -> Record:
    engine = _index(request)
    settings: Settings = request.app.state.settings
    # Serialize reception through indexing. This bounds the number of spooled
    # uploads and each upsert indexes its own bytes, without blocking read workers.
    async with request.app.state.upload_lock, uploaded_file(request, settings.max_file_bytes) as (name, file):
        def publish() -> tuple[bool, Record]:
            created = store_file(settings.vault_root, name, file.file, settings.max_file_bytes)
            return created, _call(engine.ingest, f"uploads/{name}")

        created, result = await run_in_threadpool(publish)
    response.status_code = 201 if created else 200
    return result


@router.post("/scan", response_model=wire.ScanResult)
def scan(request: Request, body: wire.ScanRequest) -> Record:
    # Engine.scan owns vault confinement (including symlink-safe traversal).
    return _call(_index(request).scan, body.path)


@router.get("/graph", response_model=wire.Graph)
def graph(request: Request, limit: GraphLimit = 60) -> Record:
    return _call(_index(request).graph, limit)


@router.get("/graph/nodes/{id}", response_model=wire.Neighborhood)
def node(request: Request, id: OpaqueID, depth: Annotated[int, Query(ge=1, le=3)] = 1,
         limit: GraphLimit = 60) -> Record:
    result = _call(_index(request).node, id, depth, limit)
    if result is None:
        raise HTTPException(404, "Graph node not found.")
    return result


@router.get("/search", response_model=wire.SearchResult)
def search(request: Request, q: Annotated[str, Query(min_length=1, max_length=512)],
           limit: Annotated[int, Query(ge=1, le=20)] = 5) -> Record:
    if not q.strip():
        raise HTTPException(422, "The search query must not be blank.")
    return _call(_index(request).search, q.strip(), limit)


def create_app(
    *,
    vault_root: Path | str | None = None,
    db_path: Path | str | None = None,
    watch_interval: float | None = None,
    max_file_bytes: int | None = None,
) -> FastAPI:
    settings = Settings.load(vault_root=vault_root, db_path=db_path, watch_interval=watch_interval,
                             max_file_bytes=max_file_bytes)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        from .engine import Engine
        from .watcher import Watcher

        await run_in_threadpool(settings.prepare)
        engine = await run_in_threadpool(Engine, settings.db_path, settings.vault_root, settings.max_file_bytes)
        watcher = None
        try:
            watcher = Watcher(engine, settings.watch_interval)
            # With polling enabled, the first status/graph is a complete initial
            # snapshot. With interval zero, scanning is strictly on demand.
            if settings.watch_interval:
                await run_in_threadpool(engine.scan, ".")
            await run_in_threadpool(watcher.start)
            application.state.engine = engine
            application.state.watcher = watcher
            application.state.upload_lock = anyio.Lock()
            yield
        finally:
            application.state.engine = None
            application.state.watcher = None
            with anyio.CancelScope(shield=True):
                try:
                    if watcher is not None:
                        await run_in_threadpool(watcher.stop)
                finally:
                    close = getattr(engine, "close", None)
                    if close is not None:
                        await run_in_threadpool(close)

    app = FastAPI(
        title="Fieldgraph", version=VERSION, lifespan=lifespan,
        description="Single-user local vault API. Bind to loopback with one Uvicorn worker.",
        docs_url=None, redoc_url=None,
    )
    app.state.settings = settings
    app.state.engine = None
    app.state.watcher = None

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> Response:
        # Do not echo arbitrary file/body bytes (or whole documents) in errors.
        errors = [{k: error[k] for k in ("loc", "msg", "type")} for error in exc.errors()[:10]]
        return Response(json.dumps({"detail": errors}), media_type="application/json", status_code=422)

    app.add_middleware(LocalBoundary, max_file_bytes=settings.max_file_bytes)
    app.include_router(router)
    # Mount last so the UI cannot shadow API or OpenAPI routes. Serve only the
    # build output, never the project, vault, or links out of the asset tree.
    if FRONTEND_DIST.is_dir() and FRONTEND_DIST.resolve() == FRONTEND_DIST:
        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True, follow_symlink=False), name="frontend")
    return app


app = create_app()
