"""Administración (solo administradores): copias de seguridad.

Estado y copia manual; desde el incremento 15, además, descargar una copia o todos los datos
en un .zip (base de datos y adjuntos), subir una copia (.db o .zip) y restaurarla con el
servidor en marcha. Mientras se restaura, el resto de peticiones reciben 503 («en
mantenimiento») y, antes de empezar, se guarda una copia `antes-de-restaurar`.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import shutil
import tempfile
import zipfile
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import Engine, select
from starlette.background import BackgroundTask

from rovlab.api.auth import COOKIE_NAME, SESSION_DAYS, DbDep, _token_hash, require_admin
from rovlab.db.attachments import (
    ATTACHMENTS_DIRNAME,
    AttachmentError,
    AttachmentStore,
    missing_attachments,
    referenced_in_file,
    sync_attachments,
)
from rovlab.db.backup import (
    MANUAL,
    SQLITE_MAGIC,
    UPLOADED,
    BackupError,
    BackupFile,
    backup_database,
    check_restorable,
    find_backup,
    list_backups,
    restore_database,
    schema_revision,
)
from rovlab.db.migrate import current_revision, database_file, known_revisions, upgrade_to_head
from rovlab.db.models import Role, User, UserSession

log = logging.getLogger("rovlab")
MAX_UPLOAD_MB = 4096
DB_IN_ZIP = "rovlab.db"
_ZIP_ATTACHMENT_RE = re.compile(r"^attachments/([0-9a-f]{2})/([0-9a-f]{64})$")
README_IN_ZIP = """Copia completa de ROV Engineering Lab
=====================================

rovlab.db     la base de datos (configuraciones, componentes, ensayos, informes, usuarios...)
attachments/  los ficheros adjuntos (STEP, formas, mallas, fotos de ensayos, informes)

Para restaurarla desde la web: Usuarios -> Copias de seguridad -> «Subir una copia» con este
.zip y después «Restaurar» en su fila.

Desde la consola, con el servidor parado: descomprime el .zip y ejecuta
    rovlab restaurar CARPETA\\rovlab.db --si --datos CARPETA_DE_DATOS
(los adjuntos se recuperan de la carpeta attachments que está junto a rovlab.db).
"""

router = APIRouter(prefix="/api/v1/admin", dependencies=[Depends(require_admin)])
AdminDep = Annotated[User, Depends(require_admin)]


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


# --- descargar ------------------------------------------------------------------------------


def _settings(request: Request):  # type: ignore[no-untyped-def]  # BackupSettings (main.py)
    settings = request.app.state.backups
    if settings is None:
        raise HTTPException(409, "Las copias no están configuradas en este servidor")
    return settings


def _engine(request: Request) -> Engine:
    return request.app.state.session_factory.kw["bind"]


def _attachments_root(request: Request) -> Path | None:
    store: AttachmentStore | None = request.app.state.attachments
    return None if store is None else store.root


@router.get("/backups/export.zip", response_class=FileResponse)
async def export_zip(request: Request) -> FileResponse:
    """Todos los datos en un .zip: una copia coherente de la base de datos (hecha ahora) y los
    adjuntos que usa. Sirve para guardarla fuera o para llevarla a otro PC."""
    db_file = database_file(_engine(request))
    if db_file is None:
        raise HTTPException(409, "Este servidor no guarda los datos en un fichero")
    roots = [r for r in (_attachments_root(request),) if r is not None]
    settings = request.app.state.backups
    if settings is not None:  # adjuntos que ya no estén en los datos, pero sí en las copias
        roots.append(settings.directory / ATTACHMENTS_DIRNAME)
    tmp = Path(tempfile.mkdtemp(prefix="rovlab-exportar-"))

    def build() -> Path:
        copy = backup_database(db_file, tmp, MANUAL)
        stamp = datetime.now(UTC)
        target = tmp / f"rovlab-datos_{stamp:%Y%m%d-%H%M}.zip"
        stores = [AttachmentStore(r) for r in roots]
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
            zf.write(copy.path, DB_IN_ZIP)
            for sha in sorted(referenced_in_file(copy.path)):
                path = next((st.path(sha) for st in stores if st.exists(sha)), None)
                if path is not None:
                    zf.write(path, f"{ATTACHMENTS_DIRNAME}/{sha[:2]}/{sha}")
            zf.writestr("LEEME.txt", README_IN_ZIP)
        copy.path.unlink()
        return target

    try:
        target = await asyncio.to_thread(build)
    except (BackupError, OSError) as exc:
        shutil.rmtree(tmp, ignore_errors=True)
        raise HTTPException(500, f"No se ha podido preparar el .zip: {exc}") from exc
    return FileResponse(
        target,
        media_type="application/zip",
        filename=target.name,
        background=BackgroundTask(shutil.rmtree, tmp, ignore_errors=True),
    )


@router.get("/backups/{name}/download", response_class=FileResponse)
def download_backup(request: Request, name: str) -> FileResponse:
    """Descarga una copia de la lista (el fichero .db)."""
    backup = find_backup(_settings(request).directory, name)
    if backup is None:
        raise HTTPException(404, "No existe esa copia")
    return FileResponse(
        backup.path, media_type="application/vnd.sqlite3", filename=backup.path.name
    )


# --- subir ----------------------------------------------------------------------------------


class UploadOut(BaseModel):
    backup: BackupOut
    schema_revision: str | None
    current_schema: str | None
    attachments_added: int
    """Adjuntos del .zip que faltaban en la carpeta de copias."""
    attachments_missing: int
    """Adjuntos que usa la copia y no están ni en los datos ni en las copias."""


def _extract_zip(source: Path, dest: Path) -> Path:
    """Saca del .zip la base de datos y los adjuntos (solo nombres esperados: nada de rutas
    arbitrarias). Devuelve la base de datos extraída."""
    try:
        with zipfile.ZipFile(source) as zf:
            names = set(zf.namelist())
            if DB_IN_ZIP not in names:
                raise BackupError(f"El .zip no tiene {DB_IN_ZIP}: no es una copia de ROV Lab")
            for name in names:
                m = _ZIP_ATTACHMENT_RE.match(name)
                if name != DB_IN_ZIP and not m:
                    continue
                if m and m.group(1) != m.group(2)[:2]:
                    continue
                target = dest / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(name) as src, target.open("wb") as out:
                    shutil.copyfileobj(src, out, 1024 * 1024)
    except zipfile.BadZipFile as exc:
        raise BackupError("El .zip está dañado") from exc
    return dest / DB_IN_ZIP


@router.post("/backups/upload", response_model=UploadOut, status_code=201)
async def upload_backup(request: Request, file: Annotated[UploadFile, File()]) -> UploadOut:
    """Sube una copia (.db de la lista de copias o .zip de «Descargar todo»). Se comprueba y
    queda en la carpeta de copias como `subida`, lista para restaurarla."""
    settings = _settings(request)
    settings.directory.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".subida-", dir=settings.directory))
    try:
        raw = tmp / "fichero"
        size = 0
        with raw.open("wb") as out:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_MB * 1024 * 1024:
                    raise HTTPException(413, f"El fichero pasa de {MAX_UPLOAD_MB} MB")
                out.write(chunk)
        with raw.open("rb") as fh:
            head = fh.read(len(SQLITE_MAGIC))

        def process() -> tuple[BackupFile, str | None, int, int]:
            if head.startswith(b"PK"):
                db = _extract_zip(raw, tmp / "zip")
                added = sync_attachments(
                    tmp / "zip" / ATTACHMENTS_DIRNAME, settings.directory / ATTACHMENTS_DIRNAME
                )
            elif head == SQLITE_MAGIC:
                db, added = raw, 0
            else:
                raise BackupError("No es una copia de ROV Lab (ni .db ni .zip)")
            revision = check_restorable(db, known_revisions())
            copy = backup_database(db, settings.directory, UPLOADED)
            roots = [settings.directory / ATTACHMENTS_DIRNAME]
            data_root = _attachments_root(request)
            if data_root is not None:
                roots.append(data_root)
            return copy, revision, added, len(missing_attachments(copy.path, *roots))

        try:
            copy, revision, added, missing = await asyncio.to_thread(process)
        except (BackupError, AttachmentError) as exc:
            raise HTTPException(422, str(exc)) from exc
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    log.info("Copia subida desde la web: %s", copy.path.name)
    return UploadOut(
        backup=_out(copy),
        schema_revision=revision,
        current_schema=current_revision(_engine(request)),
        attachments_added=added,
        attachments_missing=missing,
    )


# --- restaurar ------------------------------------------------------------------------------


class RestoreIn(BaseModel):
    confirm: str
    """El nombre de la copia otra vez, para no restaurar por error."""


class RestoreOut(BaseModel):
    restored: str
    safety: BackupOut | None
    """Copia del estado anterior (`antes-de-restaurar`), para deshacerlo."""
    schema_from: str | None
    schema_to: str | None
    attachments_recovered: int
    attachments_missing: int
    relogin: bool
    """El administrador que restaura no está en la copia: tiene que volver a entrar."""


@contextlib.contextmanager
def _maintenance(request: Request, message: str) -> Iterator[None]:
    request.app.state.maintenance = message
    try:
        yield
    finally:
        request.app.state.maintenance = None


@router.post("/backups/{name}/restore", response_model=RestoreOut)
async def restore_backup(
    request: Request, name: str, body: RestoreIn, user: AdminDep, session: DbDep
) -> RestoreOut:
    """Sustituye los datos por los de la copia `name`, con el servidor en marcha."""
    settings = _settings(request)
    engine = _engine(request)
    db_file = database_file(engine)
    backup = find_backup(settings.directory, name)
    if db_file is None:
        raise HTTPException(409, "Este servidor no guarda los datos en un fichero")
    if backup is None:
        raise HTTPException(404, "No existe esa copia")
    if body.confirm != name:
        raise HTTPException(422, "Para restaurar hay que confirmar el nombre de la copia")
    jobs = request.app.state.step_jobs
    if jobs is not None and jobs.any_active():
        raise HTTPException(409, "Se está procesando un STEP: espera a que termine o cancélalo")
    if getattr(request.app.state, "maintenance", None):
        raise HTTPException(409, "Ya se está restaurando una copia")
    try:
        check_restorable(backup.path, known_revisions())
    except BackupError as exc:
        raise HTTPException(422, str(exc)) from exc

    # Para seguir con la sesión abierta si el administrador también está en la copia.
    username = user.username
    token = request.cookies.get(COOKIE_NAME, "")
    session.close()  # que esta petición no tenga la base de datos abierta mientras se copia
    data_root = _attachments_root(request)
    backups_attachments = settings.directory / ATTACHMENTS_DIRNAME

    def run() -> tuple[BackupFile | None, str | None, int, int, bool]:
        engine.dispose()
        safety = restore_database(db_file, backup.path, settings.directory, known_revisions())
        engine.dispose()
        schema_from = schema_revision(db_file)
        upgrade_to_head(engine)  # una copia de una versión anterior se migra aquí
        recovered = 0 if data_root is None else sync_attachments(backups_attachments, data_root)
        roots = [r for r in (data_root, backups_attachments) if r is not None]
        missing = len(missing_attachments(db_file, *roots))
        relogin = not _keep_session(request, username, token)
        return safety, schema_from, recovered, missing, relogin

    with _maintenance(
        request, "Restaurando una copia de seguridad: prueba de nuevo en unos segundos"
    ):
        try:
            safety, schema_from, recovered, missing, relogin = await asyncio.to_thread(run)
        except (BackupError, AttachmentError, OSError, RuntimeError) as exc:
            log.exception("Ha fallado la restauración de %s", name)
            raise HTTPException(500, f"No se ha podido restaurar: {exc}") from exc
    log.info(
        "Restaurada %s por %s (estado anterior en %s)", name, username, safety and safety.path.name
    )
    return RestoreOut(
        restored=name,
        safety=_out(safety) if safety else None,
        schema_from=schema_from,
        schema_to=current_revision(engine),
        attachments_recovered=recovered,
        attachments_missing=missing,
        relogin=relogin,
    )


def _keep_session(request: Request, username: str, token: str) -> bool:
    """Si el administrador que restaura existe en la copia (mismo usuario, activo y
    administrador), le vuelve a dar su sesión, para que no tenga que entrar otra vez."""
    if not token:
        return False
    with request.app.state.session_factory() as s:
        restored = s.scalar(select(User).where(User.username == username))
        if restored is None or not restored.active or restored.role != Role.ADMIN:
            return False
        token_hash = _token_hash(token)
        if s.scalar(select(UserSession.id).where(UserSession.token_hash == token_hash)) is None:
            now = datetime.now(UTC)
            s.add(
                UserSession(
                    token_hash=token_hash,
                    user_id=restored.id,
                    created_at=now,
                    last_seen_at=now,
                    expires_at=now + timedelta(days=SESSION_DAYS),
                )
            )
            s.commit()
    return True
