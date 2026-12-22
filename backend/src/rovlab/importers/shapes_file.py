"""Fichero de formas `.rovformas` (lo escribe `rovlab importar-step`).

Es un zip con `manifest.json` y una forma por componente (`formas/0001.forma`, en el
formato de `rovlab.physics.surface.shape_to_bytes`). Las formas van por nombre de
componente, el mismo que en el CSV de componentes generado a la vez.

Desde el incremento 9 cada componente puede llevar además su malla del CAD para el visor 3D
(`mallas/0001.malla`, formato de `rovlab.cad.mesh.mesh_to_bytes`). Es opcional: los ficheros
anteriores siguen valiendo y se ven con las celdas.
"""

from __future__ import annotations

import io
import json
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rovlab.cad.mesh import Mesh, mesh_from_bytes, mesh_to_bytes
from rovlab.physics.model import InputError
from rovlab.physics.surface import Shape, shape_from_bytes, shape_to_bytes

FORMAT = "rovlab-formas"
VERSION = 1
EXTENSION = ".rovformas"
MAX_UNCOMPRESSED_BYTES = 400 * 1024 * 1024
MAX_ENTRIES = 2000


@dataclass(frozen=True, slots=True)
class ShapeEntry:
    name: str
    shape: Shape
    mesh: Mesh | None = None


def shapes_file_bytes(entries: list[ShapeEntry], source: dict[str, Any]) -> bytes:
    buffer = io.BytesIO()
    manifest: dict[str, Any] = {"format": FORMAT, "version": VERSION, "source": source}
    items: list[dict[str, Any]] = []
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for i, entry in enumerate(entries, start=1):
            member = f"formas/{i:04d}.forma"
            zf.writestr(member, shape_to_bytes(entry.shape))
            item: dict[str, Any] = {
                "name": entry.name,
                "file": member,
                "cells": len(entry.shape.weights_m3),
                "cell_m": entry.shape.cell_m,
                "volume_m3": entry.shape.volume_m3,
                "centroid_m": list(entry.shape.centroid_m),
            }
            if entry.mesh is not None:
                mesh_member = f"mallas/{i:04d}.malla"
                zf.writestr(mesh_member, mesh_to_bytes(entry.mesh))
                item["mesh"] = mesh_member
                item["triangles"] = entry.mesh.triangle_count
            items.append(item)
        manifest["components"] = items
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
    return buffer.getvalue()


def write_shapes_file(path: Path, entries: list[ShapeEntry], source: dict[str, Any]) -> None:
    path.write_bytes(shapes_file_bytes(entries, source))


def read_shapes_file(data: bytes) -> tuple[list[ShapeEntry], dict[str, Any]]:
    """Lee y valida un `.rovformas`. Devuelve las formas y el origen (`source`)."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise InputError("No es un fichero de formas (.rovformas)") from exc
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ENTRIES:
            raise InputError("El fichero de formas tiene demasiadas entradas")
        if sum(i.file_size for i in infos) > MAX_UNCOMPRESSED_BYTES:
            raise InputError("El fichero de formas es demasiado grande")
        try:
            manifest = json.loads(zf.read("manifest.json"))
        except (KeyError, ValueError) as exc:
            raise InputError("El fichero de formas no tiene un manifest.json válido") from exc
        if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
            raise InputError("No es un fichero de formas de ROV Engineering Lab")
        if manifest.get("version") != VERSION:
            raise InputError(f"Versión de fichero de formas no admitida: {manifest.get('version')}")
        items = manifest.get("components")
        if not isinstance(items, list):
            raise InputError("El manifest.json no lista los componentes")
        entries: list[ShapeEntry] = []
        seen: set[str] = set()
        names = set(zf.namelist())
        for item in items:
            if not isinstance(item, dict):
                raise InputError("Entrada de componente no válida en manifest.json")
            name, member = item.get("name"), item.get("file")
            if not isinstance(name, str) or not name.strip() or len(name) > 200:
                raise InputError("Nombre de componente no válido en manifest.json")
            if not isinstance(member, str) or member not in names:
                raise InputError(f"Falta la forma de '{name}'")
            if name in seen:
                raise InputError(f"'{name}' aparece dos veces en el fichero de formas")
            seen.add(name)
            try:
                shape = shape_from_bytes(zf.read(member))
            except InputError as exc:
                raise InputError(f"Forma de '{name}': {exc}") from exc
            mesh: Mesh | None = None
            mesh_member = item.get("mesh")
            if mesh_member is not None:
                if not isinstance(mesh_member, str) or mesh_member not in names:
                    raise InputError(f"Falta la malla de '{name}'")
                try:
                    mesh = mesh_from_bytes(zf.read(mesh_member))
                except ValueError as exc:
                    raise InputError(f"Malla de '{name}': {exc}") from exc
            entries.append(ShapeEntry(name=name, shape=shape, mesh=mesh))
        source = manifest.get("source")
        return entries, source if isinstance(source, dict) else {}
