"""Ficheros adjuntos guardados por contenido: `<carpeta>/<sha256[:2]>/<sha256>`.

Un mismo fichero subido dos veces se guarda una sola vez. Los ficheros no cambian nunca, así
que copiarlos a las copias de seguridad es incremental: basta con copiar los que falten.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from rovlab.db.models import Attachment, CatalogItem, ComponentRow, Report, StepModel

ATTACHMENTS_DIRNAME = "attachments"
CHUNK = 1024 * 1024
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")


class AttachmentError(Exception):
    pass


class TooLargeError(AttachmentError):
    pass


@dataclass(frozen=True, slots=True)
class Stored:
    sha256: str
    size_bytes: int


def is_sha256(text: str) -> bool:
    return bool(_SHA_RE.match(text))


class AttachmentStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def path(self, sha256: str) -> Path:
        if not is_sha256(sha256):
            raise AttachmentError("Huella de adjunto no válida")
        return self.root / sha256[:2] / sha256

    def exists(self, sha256: str) -> bool:
        return self.path(sha256).is_file()

    async def put_stream(self, chunks: AsyncIterator[bytes], max_bytes: int) -> Stored:
        """Guarda el contenido mientras calcula su huella; si ya existía, no lo duplica."""
        self.root.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        size = 0
        fd, tmp_name = tempfile.mkstemp(dir=self.root, prefix=".subida-")
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as fh:
                async for chunk in chunks:
                    size += len(chunk)
                    if size > max_bytes:
                        raise TooLargeError(f"El fichero pasa de {max_bytes // (1024 * 1024)} MB")
                    digest.update(chunk)
                    fh.write(chunk)
            sha = digest.hexdigest()
            target = self.path(sha)
            if target.is_file():
                tmp.unlink()
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(tmp, target)
            return Stored(sha, size)
        except BaseException:
            with contextlib.suppress(OSError):
                tmp.unlink()
            raise

    def put_bytes(self, data: bytes) -> Stored:
        sha = hashlib.sha256(data).hexdigest()
        target = self.path(sha)
        if not target.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        return Stored(sha, len(data))

    def delete(self, sha256: str) -> None:
        with contextlib.suppress(FileNotFoundError):
            self.path(sha256).unlink()


# Columnas con huellas de adjuntos, para leerlas de cualquier base de datos (también de una
# copia con un esquema anterior, a la que le pueden faltar tablas o columnas).
_HASH_COLUMNS = (
    ("attachment", "sha256"),
    ("component", "shape_sha256"),
    ("component", "mesh_sha256"),
    ("catalog_item", "shape_sha256"),
    ("catalog_item", "mesh_sha256"),
    ("step_model", "sha256"),
    ("step_model", "result_csv_sha256"),
    ("step_model", "result_shapes_sha256"),
)


def referenced_in_file(db_file: Path) -> set[str]:
    """Huellas de todos los adjuntos que usa la base de datos `db_file` (sin abrirla con el
    modelo: vale para copias de versiones anteriores)."""
    used: set[str] = set()
    uri = f"file:{db_file.as_posix()}?mode=ro"
    with contextlib.closing(sqlite3.connect(uri, uri=True)) as conn:
        for table, column in _HASH_COLUMNS:
            try:
                rows = conn.execute(
                    f'SELECT "{column}" FROM "{table}" WHERE "{column}" IS NOT NULL'
                )
            except sqlite3.OperationalError:  # tabla o columna de una versión posterior
                continue
            used.update(str(r[0]) for r in rows)
        try:
            for (refs,) in conn.execute("SELECT attachment_sha256s FROM report"):
                with contextlib.suppress(ValueError, TypeError, AttributeError):
                    used.update(json.loads(refs).get("sha256", []))
        except sqlite3.OperationalError:
            pass
    return {sha for sha in used if is_sha256(sha)}


def missing_attachments(db_file: Path, *roots: Path) -> set[str]:
    """Adjuntos que usa `db_file` y que no están en ninguna de las carpetas `roots`."""
    stores = [AttachmentStore(r) for r in roots]
    return {sha for sha in referenced_in_file(db_file) if not any(s.exists(sha) for s in stores)}


def unreferenced(session: Session, sha256s: set[str]) -> set[str]:
    """De `sha256s`, los que ya no usa ningún adjunto, informe, forma ni STEP (se pueden
    borrar)."""
    if not sha256s:
        return set()
    used = set(session.scalars(select(Attachment.sha256).where(Attachment.sha256.in_(sha256s))))
    shapes = session.scalars(
        select(ComponentRow.shape_sha256).where(ComponentRow.shape_sha256.in_(sha256s))
    )
    used.update(sha for sha in shapes if sha is not None)
    catalog = session.scalars(
        select(CatalogItem.shape_sha256).where(CatalogItem.shape_sha256.in_(sha256s))
    )
    used.update(sha for sha in catalog if sha is not None)
    meshes = session.scalars(
        select(ComponentRow.mesh_sha256).where(ComponentRow.mesh_sha256.in_(sha256s))
    )
    used.update(sha for sha in meshes if sha is not None)
    catalog_meshes = session.scalars(
        select(CatalogItem.mesh_sha256).where(CatalogItem.mesh_sha256.in_(sha256s))
    )
    used.update(sha for sha in catalog_meshes if sha is not None)
    for column in (
        StepModel.sha256,
        StepModel.result_csv_sha256,
        StepModel.result_shapes_sha256,
    ):
        steps = session.scalars(select(column).where(column.in_(sha256s)))
        used.update(sha for sha in steps if sha is not None)
    for refs in session.scalars(select(Report.attachment_sha256s)):
        used.update(refs.get("sha256", []))
    return sha256s - used


def _files(root: Path) -> Iterator[Path]:
    if not root.is_dir():
        return
    for sub in sorted(root.iterdir()):
        if sub.is_dir() and len(sub.name) == 2:
            for f in sorted(sub.iterdir()):
                if f.is_file() and is_sha256(f.name) and f.name.startswith(sub.name):
                    yield f


def _sha_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def sync_attachments(source: Path, dest: Path) -> int:
    """Copia a `dest` los adjuntos de `source` que falten y comprueba cada copia.

    No borra nada en `dest`: una copia de seguridad antigua puede necesitar un adjunto que
    ya no existe en los datos actuales. Devuelve cuántos ficheros ha copiado.
    """
    copied = 0
    for f in _files(source):
        target = dest / f.parent.name / f.name
        if target.is_file() and target.stat().st_size == f.stat().st_size:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.copia")
        shutil.copy2(f, tmp)
        if _sha_of(tmp) != f.name:
            tmp.unlink()
            raise AttachmentError(f"La copia de {f.name} no coincide con el original")
        os.replace(tmp, target)
        copied += 1
    return copied
