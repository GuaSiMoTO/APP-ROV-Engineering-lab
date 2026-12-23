"""Copias de seguridad de la base de datos SQLite y restauración.

Las copias usan la API `backup` de SQLite: son coherentes aunque el servidor esté
escribiendo (modo WAL). Cada copia se verifica con `PRAGMA integrity_check` antes de darla
por buena.

Nombres: `rovlab_AAAAMMDD-HHMMSS_<tipo>.db` (hora UTC). Solo las de tipo `diaria` se borran
solas: se conservan las 30 más recientes y, de las anteriores, la última de cada mes durante
24 meses. Las demás (`manual`, `antes-de-migrar`, `antes-de-restaurar` y `subida`, las que
se suben desde la web) no se borran nunca automáticamente.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import IO

BACKUP_DIRNAME = "backups"
DAILY = "diaria"
MANUAL = "manual"
BEFORE_MIGRATION = "antes-de-migrar"
BEFORE_RESTORE = "antes-de-restaurar"
UPLOADED = "subida"
SQLITE_MAGIC = b"SQLite format 3\x00"
KEEP_DAILY = 30
KEEP_MONTHLY = 24
LOCK_FILENAME = "rovlab.lock"

_NAME_RE = re.compile(r"^rovlab_(\d{8}-\d{6})_([a-z-]+?)(?:-(\d+))?\.db$")


class BackupError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class BackupFile:
    path: Path
    taken_at: datetime
    kind: str

    @property
    def size_bytes(self) -> int:
        return self.path.stat().st_size


def _connect_readonly(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)


def integrity_ok(path: Path) -> bool:
    try:
        with contextlib.closing(_connect_readonly(path)) as conn:
            row = conn.execute("PRAGMA integrity_check").fetchone()
    except sqlite3.DatabaseError:
        return False
    return row is not None and row[0] == "ok"


def schema_revision(path: Path) -> str | None:
    """Revisión de Alembic guardada en una base de datos (None si no tiene)."""
    with contextlib.closing(_connect_readonly(path)) as conn:
        try:
            row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        except sqlite3.OperationalError:
            return None
    return None if row is None else str(row[0])


def backup_database(db_file: Path, dest_dir: Path, kind: str = MANUAL) -> BackupFile:
    """Copia coherente y verificada de `db_file` en `dest_dir`. Devuelve la copia."""
    if not db_file.is_file():
        raise BackupError(f"No existe la base de datos {db_file}")
    dest_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    final = dest_dir / f"rovlab_{now:%Y%m%d-%H%M%S}_{kind}.db"
    counter = 1
    while final.exists():  # dos copias en el mismo segundo
        final = dest_dir / f"rovlab_{now:%Y%m%d-%H%M%S}_{kind}-{counter}.db"
        counter += 1
    partial = final.with_suffix(".db.partial")
    with (
        contextlib.closing(sqlite3.connect(db_file)) as source,
        contextlib.closing(sqlite3.connect(partial)) as target,
    ):
        source.backup(target)
        # La copia queda en modo de diario normal: un único fichero autocontenido
        target.execute("PRAGMA journal_mode=DELETE")
    if not integrity_ok(partial):
        partial.unlink(missing_ok=True)
        raise BackupError("La copia no ha superado la comprobación de integridad")
    partial.replace(final)
    return BackupFile(final, now, kind)


def list_backups(dest_dir: Path) -> list[BackupFile]:
    """Copias de la carpeta, de la más reciente a la más antigua."""
    if not dest_dir.is_dir():
        return []
    found: list[tuple[datetime, int, BackupFile]] = []
    for path in dest_dir.glob("rovlab_*.db"):
        m = _NAME_RE.match(path.name)
        if not m:
            continue
        taken = datetime.strptime(m.group(1), "%Y%m%d-%H%M%S").replace(tzinfo=UTC)
        # El sufijo -N distingue copias del mismo segundo: la de N mayor es la más reciente
        found.append((taken, int(m.group(3) or 0), BackupFile(path, taken, m.group(2))))
    found.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [item[2] for item in found]


def find_backup(dest_dir: Path, name: str) -> BackupFile | None:
    """La copia `name` de la carpeta (solo nombres de copia válidos, sin rutas)."""
    if not _NAME_RE.match(name):
        return None
    return next((b for b in list_backups(dest_dir) if b.path.name == name), None)


def check_restorable(path: Path, known_revisions: set[str]) -> str | None:
    """Comprueba que `path` es una base de datos de ROV Lab sana y de esta versión o de una
    anterior. Devuelve su revisión del esquema."""
    with path.open("rb") as fh:
        if fh.read(len(SQLITE_MAGIC)) != SQLITE_MAGIC:
            raise BackupError(f"{path.name} está dañada o no es una base de datos de ROV Lab")
    if not integrity_ok(path):
        raise BackupError(f"{path.name} está dañada o no es una base de datos de ROV Lab")
    revision = schema_revision(path)
    if revision is not None and revision not in known_revisions:
        raise BackupError(
            f"La copia es de una versión más nueva de la aplicación (esquema {revision}): "
            "actualiza la aplicación antes de restaurarla"
        )
    return revision


def last_backup(dest_dir: Path, kind: str = DAILY) -> BackupFile | None:
    return next((b for b in list_backups(dest_dir) if b.kind == kind), None)


def prune(
    dest_dir: Path, *, keep_daily: int = KEEP_DAILY, keep_monthly: int = KEEP_MONTHLY
) -> list[Path]:
    """Aplica la retención a las copias diarias. Devuelve las borradas."""
    daily = [b for b in list_backups(dest_dir) if b.kind == DAILY]
    keep = {b.path for b in daily[:keep_daily]}
    months: dict[str, BackupFile] = {}
    for b in daily[keep_daily:]:  # de la más reciente a la más antigua
        months.setdefault(f"{b.taken_at:%Y-%m}", b)
    keep.update(
        b.path
        for b in sorted(months.values(), key=lambda b: b.taken_at, reverse=True)[:keep_monthly]
    )
    removed: list[Path] = []
    for b in daily:
        if b.path not in keep:
            b.path.unlink(missing_ok=True)
            removed.append(b.path)
    return removed


def mirror(backup: BackupFile, mirror_dir: Path) -> Path:
    """Copia la copia a otra carpeta (otra unidad o un NAS)."""
    mirror_dir.mkdir(parents=True, exist_ok=True)
    target = mirror_dir / backup.path.name
    shutil.copy2(backup.path, target)
    return target


def restore_database(
    db_file: Path, backup_file: Path, safety_dir: Path, known_revisions: set[str]
) -> BackupFile | None:
    """Sustituye el contenido de `db_file` por el de `backup_file`.

    Antes guarda una copia de seguridad del estado actual (devuelta, o None si no había base
    de datos). El servidor debe estar parado (ver `ServerLock`).
    """
    if not backup_file.is_file():
        raise BackupError(f"No existe {backup_file}")
    check_restorable(backup_file, known_revisions)
    safety = backup_database(db_file, safety_dir, BEFORE_RESTORE) if db_file.is_file() else None
    db_file.parent.mkdir(parents=True, exist_ok=True)
    try:
        with (
            contextlib.closing(_connect_readonly(backup_file)) as source,
            contextlib.closing(sqlite3.connect(db_file, timeout=30)) as target,
        ):
            source.backup(target)
    except sqlite3.Error as exc:
        raise BackupError(f"No se ha podido restaurar: {exc}") from exc
    if not integrity_ok(db_file):
        raise BackupError("La base de datos restaurada no supera la comprobación de integridad")
    return safety


# --- un solo servidor por carpeta de datos -------------------------------------------------


class ServerLock:
    """Bloqueo de la carpeta de datos mientras el servidor está en marcha.

    `rovlab serve` lo mantiene; `rovlab restaurar` lo exige libre. El sistema operativo lo
    libera aunque el proceso muera sin cerrarlo.
    """

    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / LOCK_FILENAME
        self._handle: IO[str] | None = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a+")
        try:
            _lock(handle)
        except OSError:
            handle.close()
            return False
        handle.seek(0)
        handle.truncate()
        handle.write(f"{os.getpid()}\n")
        handle.flush()
        self._handle = handle
        return True

    def release(self) -> None:
        if self._handle is not None:
            with contextlib.suppress(OSError):
                _unlock(self._handle)
            self._handle.close()
            self._handle = None

    @contextlib.contextmanager
    def held(self) -> Iterator[bool]:
        acquired = self.acquire()
        try:
            yield acquired
        finally:
            if acquired:
                self.release()


if os.name == "nt":
    import msvcrt

    def _lock(handle: IO[str]) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)

    def _unlock(handle: IO[str]) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _lock(handle: IO[str]) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(handle: IO[str]) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
