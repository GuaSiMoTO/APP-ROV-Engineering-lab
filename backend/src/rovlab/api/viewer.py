"""Visor 3D: el ROV como glTF binario.

Cada componente se dibuja con la malla del CAD si se importó con las formas (incremento 9),
con sus celdas si solo tiene forma (incremento 7) o como un cubo de su volumen si no tiene
ninguna. La malla y las celdas se colocan igual que en la flotación en superficie: el
centroide de la forma en el CB del componente.
"""

from __future__ import annotations

import gzip
import re
from collections import OrderedDict
from threading import Lock
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from rovlab.api.auth import require_user
from rovlab.api.mapping import to_physics_component
from rovlab.api.routes import (
    SessionDep,
    _get_config,  # pyright: ignore[reportPrivateUsage]
)
from rovlab.api.surface import ShapeLoader, shape_loader
from rovlab.cad.gltf import MeshNode, glb_bytes
from rovlab.cad.mesh import Mesh, cube_mesh, mesh_from_bytes, shape_mesh
from rovlab.db.attachments import AttachmentStore, is_sha256
from rovlab.db.models import Configuration
from rovlab.physics import ENGINE_VERSION, DisplacementType, InputError, Vec3

router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_user)])

GLB_MEDIA_TYPE = "model/gltf-binary"

# Colores por tipo para los visores externos (el de la web colorea a su manera).
TYPE_COLOR: dict[DisplacementType, tuple[float, float, float]] = {
    DisplacementType.SOLID: (0.62, 0.64, 0.67),
    DisplacementType.WATERTIGHT: (0.36, 0.55, 0.78),
    DisplacementType.FLOODED: (0.75, 0.77, 0.80),
    DisplacementType.FOAM: (0.98, 0.80, 0.25),
    DisplacementType.BALLAST: (0.30, 0.30, 0.33),
    DisplacementType.CABLE: (0.15, 0.15, 0.15),
    DisplacementType.TRAPPED_AIR: (0.55, 0.85, 0.95),
}
SHAPELESS_ALPHA = 0.45

_MESHES: OrderedDict[tuple[str, str, float], tuple[Mesh, Vec3]] = OrderedDict()
_MESHES_LOCK = Lock()
_MESHES_SIZE = 256


def _shape_mesh(
    root: str, sha: str, load: ShapeLoader, resolution_m: float
) -> tuple[Mesh, Vec3] | None:
    """Malla de una forma (sin trasladar) y su centroide, con caché: no cambian nunca."""
    key = (root, sha, resolution_m)
    with _MESHES_LOCK:
        if key in _MESHES:
            _MESHES.move_to_end(key)
            return _MESHES[key]
    shape = load(sha)
    if shape is None:
        return None
    entry = (shape_mesh(shape, resolution_m), shape.centroid_m)
    with _MESHES_LOCK:
        _MESHES[key] = entry
        while len(_MESHES) > _MESHES_SIZE:
            _MESHES.popitem(last=False)
    return entry


def _cad_mesh(store: AttachmentStore, sha: str) -> Mesh | None:
    """Malla del CAD guardada en el almacén, con caché (por contenido: nunca cambian)."""
    key = (str(store.root), sha, 0.0)
    with _MESHES_LOCK:
        if key in _MESHES:
            _MESHES.move_to_end(key)
            return _MESHES[key][0]
    if not is_sha256(sha) or not store.exists(sha):
        return None
    try:
        mesh = mesh_from_bytes(store.path(sha).read_bytes())
    except (OSError, ValueError):
        return None
    with _MESHES_LOCK:
        _MESHES[key] = (mesh, mesh.centroid_m())
        while len(_MESHES) > _MESHES_SIZE:
            _MESHES.popitem(last=False)
    return mesh


def configuration_nodes(
    config: Configuration,
    load: ShapeLoader | None,
    root: str,
    resolution_m: float,
    store: AttachmentStore | None = None,
) -> list[MeshNode]:
    """Un nodo por componente instalado con volumen: su malla del CAD o su forma, trasladadas
    para que el centroide de la forma caiga en su CB (igual que en la flotación en
    superficie), o, si no tiene forma, el cubo del mismo volumen."""
    nodes: list[MeshNode] = []
    for row in config.components:
        comp = to_physics_component(row)
        if not comp.installed or comp.volume_m3 <= 0:
            continue
        cb = comp.effective_cb_m
        entry = None
        if row.shape_sha256 and load is not None:
            entry = _shape_mesh(root, row.shape_sha256, load, resolution_m)
        cad = None
        if row.mesh_sha256 and store is not None:
            cad = _cad_mesh(store, row.mesh_sha256)
        if entry is not None:
            cells, centroid = entry
            offset = (cb[0] - centroid[0], cb[1] - centroid[1], cb[2] - centroid[2])
            mesh = cad.translated(offset) if cad is not None else cells.translated(offset)
            alpha = 1.0
        elif cad is not None:
            # Malla sin forma (no lo genera importar-step): se deja donde está en el CAD.
            mesh = cad
            alpha = 1.0
        else:
            mesh = cube_mesh(cb, comp.quantity * comp.volume_m3)
            alpha = SHAPELESS_ALPHA
        extras: dict[str, Any] = {
            "component_id": row.id,
            "name": comp.name,
            "group": comp.group,
            "displacement_type": comp.displacement_type.value,
            "has_shape": entry is not None or cad is not None,
            "has_mesh": cad is not None,
        }
        nodes.append(
            MeshNode(
                name=comp.name,
                mesh=mesh,
                color=(*TYPE_COLOR[comp.displacement_type], alpha),
                extras=extras,
            )
        )
    return nodes


def _filename(config: Configuration) -> str:
    base = f"{config.rov.code}_{config.name}"
    return re.sub(r'[\\/:*?"<>|]+', "_", base).strip() + ".glb"


@router.get(
    "/configurations/{config_id}/model.glb",
    response_class=Response,
    responses={200: {"content": {GLB_MEDIA_TYPE: {}}}},
)
def configuration_model(
    config_id: int,
    request: Request,
    session: SessionDep,
    resolution_mm: Annotated[float, Query(ge=2, le=50)] = 8.0,
    download: bool = False,
) -> Response:
    """El ROV en glTF binario (Y arriba, metros): un nodo por componente con su id en
    `extras`. Con la malla del CAD si se importó; si no, con las celdas de la forma
    (`resolution_mm`), y los componentes sin forma como cubos semitransparentes."""
    config = _get_config(session, config_id)
    store: AttachmentStore | None = request.app.state.attachments
    load = None if store is None else shape_loader(store)
    root = "" if store is None else str(store.root)
    try:
        nodes = configuration_nodes(config, load, root, resolution_mm / 1000, store)
    except (InputError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    content = glb_bytes(
        nodes,
        extras={
            "rov": config.rov.code,
            "configuration": config.name,
            "configuration_id": config.id,
            "engine_version": ENGINE_VERSION,
            "frame": "Marco del ROV girado a Y arriba: X proa, Y arriba, Z estribor",
        },
    )
    disposition = "attachment" if download else "inline"
    name = _filename(config)
    ascii_name = name.encode("ascii", "replace").decode().replace("?", "_")
    headers = {
        "Content-Disposition": f'{disposition}; filename="{ascii_name}"; '
        f"filename*=UTF-8''{quote(name)}",
        "Vary": "Accept-Encoding",
    }
    # Comprimido solo aquí (las mallas se reducen a un tercio); un middleware general
    # comprimiría también los vídeos de los ensayos.
    if "gzip" in request.headers.get("accept-encoding", ""):
        content = gzip.compress(content, compresslevel=6)
        headers["Content-Encoding"] = "gzip"
    return Response(content=content, media_type=GLB_MEDIA_TYPE, headers=headers)
