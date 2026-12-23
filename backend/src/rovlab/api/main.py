"""Aplicación FastAPI: API en /api/v1 y la interfaz compilada (frontend/dist) en /."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import Engine

from rovlab.api import (
    admin,
    auth,
    field_tests,
    fleet,
    history,
    library,
    questions,
    reports,
    scenarios,
    step_models,
    surface,
    viewer,
    workshop,
)
from rovlab.api.routes import public_router, router
from rovlab.api.step_jobs import StepJobs
from rovlab.db.attachments import ATTACHMENTS_DIRNAME, AttachmentStore, sync_attachments
from rovlab.db.backup import DAILY, backup_database, last_backup, mirror, prune
from rovlab.db.migrate import database_file
from rovlab.db.session import default_data_dir, engine_for_dir, init_db
from rovlab.physics import ENGINE_VERSION


def default_frontend_dir() -> Path | None:
    """`ROVLAB_FRONTEND_DIR` o `frontend/dist` del repositorio, si existe."""
    env = os.environ.get("ROVLAB_FRONTEND_DIR")
    if env:
        return Path(env)
    candidate = Path(__file__).resolve().parents[4] / "frontend" / "dist"
    return candidate if candidate.is_dir() else None


log = logging.getLogger("rovlab")


@dataclass(frozen=True, slots=True)
class BackupSettings:
    """Copias automáticas del servidor: una `diaria` cada `interval` (se comprueba cada hora)."""

    directory: Path
    mirror_dir: Path | None = None
    interval: timedelta = timedelta(hours=24)
    check_every_s: float = 3600.0


def run_daily_backup(db_file: Path, settings: BackupSettings) -> Path | None:
    """Hace la copia diaria si toca, aplica la retención y la duplica en el espejo.

    Los adjuntos (`DATOS/attachments`) se copian a `<copias>/attachments` y al espejo: solo
    los que falten, porque no cambian nunca.
    """
    last = last_backup(settings.directory, DAILY)
    if last is not None and datetime.now(UTC) - last.taken_at < settings.interval:
        return None
    copy = backup_database(db_file, settings.directory, DAILY)
    log.info("Copia de seguridad diaria: %s", copy.path)
    for removed in prune(settings.directory):
        log.info("Copia antigua borrada: %s", removed.name)
    attachments = db_file.parent / ATTACHMENTS_DIRNAME
    copied = sync_attachments(attachments, settings.directory / ATTACHMENTS_DIRNAME)
    if copied:
        log.info("Adjuntos nuevos copiados: %d", copied)
    if settings.mirror_dir is not None:
        try:
            log.info("Copia duplicada en %s", mirror(copy, settings.mirror_dir))
            sync_attachments(attachments, settings.mirror_dir / ATTACHMENTS_DIRNAME)
        except OSError as exc:  # NAS apagado o sin permisos: la copia local sigue valiendo
            log.warning("No se ha podido duplicar la copia en %s: %s", settings.mirror_dir, exc)
    return copy.path


async def _backup_loop(db_file: Path, settings: BackupSettings) -> None:
    while True:
        try:
            await asyncio.to_thread(run_daily_backup, db_file, settings)
        except Exception:
            log.exception("Ha fallado la copia de seguridad diaria")
        await asyncio.sleep(settings.check_every_s)


def create_app(
    *,
    data_dir: Path | None = None,
    engine: Engine | None = None,
    frontend_dir: Path | None = None,
    serve_frontend: bool = True,
    backups: BackupSettings | None = None,
) -> FastAPI:
    """Crea la aplicación. Con `backups`, el servidor hace copias diarias él mismo y copia
    la base de datos antes de aplicar migraciones."""
    db_engine = engine or engine_for_dir(data_dir or default_data_dir())
    session_factory = init_db(db_engine, backups.directory if backups else None)
    db_file = database_file(db_engine)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        task = None
        if backups is not None and db_file is not None:
            task = asyncio.create_task(_backup_loop(db_file, backups))
        yield
        jobs: StepJobs | None = getattr(_app.state, "step_jobs", None)
        if jobs is not None:
            jobs.shutdown()
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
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
    # Adjuntos junto a la base de datos; sin ella (base de datos en memoria) no hay adjuntos
    root = data_dir if data_dir is not None else (db_file.parent if db_file else None)
    app.state.attachments = None if root is None else AttachmentStore(root / ATTACHMENTS_DIRNAME)
    app.state.backups = backups
    # Mientras se restaura una copia (api/admin.py), el resto de la API responde 503.
    app.state.maintenance = None

    @app.middleware("http")
    async def maintenance(request: Request, call_next):  # type: ignore[no-untyped-def]  # pyright: ignore[reportUnusedFunction]
        message = request.app.state.maintenance
        if message and request.url.path.startswith("/api/"):
            return JSONResponse({"detail": message}, status_code=503, headers={"Retry-After": "5"})
        return await call_next(request)

    app.state.step_jobs = (
        None
        if root is None
        else StepJobs(root / step_models.CACHE_DIRNAME / step_models.WORK_DIRNAME)
    )
    app.include_router(public_router)
    app.include_router(auth.router)
    app.include_router(admin.router)
    app.include_router(fleet.router)  # antes: /rovs/overview frente a /rovs/{id}
    app.include_router(scenarios.router)  # antes: /configurations/compare frente a /{id}
    app.include_router(field_tests.router)
    app.include_router(reports.router)
    app.include_router(history.router)
    app.include_router(surface.router)
    app.include_router(library.router)
    app.include_router(viewer.router)
    app.include_router(step_models.router)
    app.include_router(workshop.router)
    app.include_router(questions.router)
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
