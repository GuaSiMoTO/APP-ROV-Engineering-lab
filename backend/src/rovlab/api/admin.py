"""Administración: estado de las copias de seguridad y copia manual (solo administradores)."""

from __future__ import annotations

import asyncio
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from rovlab.api.auth import require_admin
from rovlab.db.attachments import ATTACHMENTS_DIRNAME, AttachmentError, sync_attachments
from rovlab.db.backup import MANUAL, BackupError, BackupFile, backup_database, list_backups
from rovlab.db.migrate import current_revision, database_file

router = APIRouter(prefix="/api/v1/admin", dependencies=[Depends(require_admin)])


class BackupOut(BaseModel):
    name: str
    taken_at: datetime
    kind: str
    size_bytes: int


class BackupStatus(BaseModel):
    automatic: bool
    """El servidor hace copias diarias (arrancado con `rovlab serve`)."""
    directory: str | None
    mirror_dir: str | None
    schema_revision: str | None
    backups: list[BackupOut]


def _out(b: BackupFile) -> BackupOut:
    return BackupOut(name=b.path.name, taken_at=b.taken_at, kind=b.kind, size_bytes=b.size_bytes)


@router.get("/backups", response_model=BackupStatus)
def backup_status(request: Request) -> BackupStatus:
    settings = request.app.state.backups
    engine = request.app.state.session_factory.kw["bind"]
    return BackupStatus(
        automatic=settings is not None,
        directory=str(settings.directory) if settings else None,
        mirror_dir=str(settings.mirror_dir) if settings and settings.mirror_dir else None,
        schema_revision=current_revision(engine),
        backups=[_out(b) for b in list_backups(settings.directory)] if settings else [],
    )


@router.post("/backups", response_model=BackupOut, status_code=201)
async def backup_now(request: Request) -> BackupOut:
    settings = request.app.state.backups
    db_file = database_file(request.app.state.session_factory.kw["bind"])
    if settings is None or db_file is None:
        raise HTTPException(409, "Las copias no están configuradas en este servidor")
    try:
        copy = await asyncio.to_thread(backup_database, db_file, settings.directory, MANUAL)
        await asyncio.to_thread(
            sync_attachments,
            db_file.parent / ATTACHMENTS_DIRNAME,
            settings.directory / ATTACHMENTS_DIRNAME,
        )
    except (BackupError, AttachmentError) as exc:
        raise HTTPException(500, str(exc)) from exc
    return _out(copy)
