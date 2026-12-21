"""Aplicación FastAPI: API en /api/v1 y la interfaz compilada (frontend/dist) en /."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import Engine

from rovlab.api import auth
from rovlab.api.routes import public_router, router
from rovlab.db.session import default_data_dir, engine_for_dir, init_db
from rovlab.physics import ENGINE_VERSION


def default_frontend_dir() -> Path | None:
    """`ROVLAB_FRONTEND_DIR` o `frontend/dist` del repositorio, si existe."""
    env = os.environ.get("ROVLAB_FRONTEND_DIR")
    if env:
        return Path(env)
    candidate = Path(__file__).resolve().parents[4] / "frontend" / "dist"
    return candidate if candidate.is_dir() else None


def create_app(
    *,
    data_dir: Path | None = None,
    engine: Engine | None = None,
    frontend_dir: Path | None = None,
    serve_frontend: bool = True,
) -> FastAPI:
    db_engine = engine or engine_for_dir(data_dir or default_data_dir())
    session_factory = init_db(db_engine)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        db_engine.dispose()

    app = FastAPI(
        title="ROV Engineering Lab",
        version=ENGINE_VERSION,
        lifespan=lifespan,
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/docs",
        redoc_url=None,
    )
    app.state.session_factory = session_factory
    app.include_router(public_router)
    app.include_router(auth.router)
    app.include_router(router)

    static = frontend_dir or (default_frontend_dir() if serve_frontend else None)
    if serve_frontend and static is not None and (static / "index.html").is_file():
        _mount_spa(app, static)
    return app


def _mount_spa(app: FastAPI, static: Path) -> None:
    """Sirve la SPA: ficheros de /assets y, para cualquier otra ruta, index.html."""
    if (static / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")
    index = static / "index.html"

    @app.get("/{path:path}", include_in_schema=False, response_model=None)
    async def spa(path: str, request: Request) -> FileResponse | JSONResponse:  # pyright: ignore[reportUnusedFunction]
        if path.startswith("api/"):
            return JSONResponse({"detail": "No encontrado"}, status_code=404)
        candidate = (static / path).resolve()
        if path and candidate.is_file() and static.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(index)
