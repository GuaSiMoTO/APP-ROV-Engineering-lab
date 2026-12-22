"""Flotación en superficie (incremento 5): formas de los componentes y equilibrio flotando.

- `POST /configurations/{id}/shapes`: importa el `.rovformas` de `rovlab importar-step`
  (borrador). Las formas se asignan por nombre de componente y se guardan por contenido en
  la carpeta de adjuntos.
- `DELETE /configurations/{id}/shapes`: quita todas las formas (borrador).
- `GET /configurations/{id}/surface`: calado, trimado, escora y estabilidad flotando.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable, Sequence
from threading import Lock
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from rovlab.api import schemas
from rovlab.api.auth import get_session, require_editor, require_user
from rovlab.api.field_tests import attachment_store
from rovlab.api.mapping import to_physics_config
from rovlab.api.routes import (
    _audit,  # pyright: ignore[reportPrivateUsage]
    _commit,  # pyright: ignore[reportPrivateUsage]
    _editable,  # pyright: ignore[reportPrivateUsage]
    _environment,  # pyright: ignore[reportPrivateUsage]
    _get_config,  # pyright: ignore[reportPrivateUsage]
)
from rovlab.cad.mesh import mesh_to_bytes
from rovlab.db.attachments import AttachmentStore, is_sha256
from rovlab.db.models import Configuration
from rovlab.importers.shapes_file import ShapeEntry, read_shapes_file
from rovlab.physics import ENGINE_VERSION, Environment, InputError, RovConfiguration, Vec3
from rovlab.physics.surface import (
    Shape,
    SurfaceResult,
    shape_from_bytes,
    shape_to_bytes,
    surface_equilibrium,
)

router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_user)])
SessionDep = Annotated[Session, Depends(get_session)]
UserDep = Annotated[str, Depends(require_editor)]

MAX_SHAPES_FILE_MB = 100
ShapeLoader = Callable[[str], Shape | None]


# --- esquemas -------------------------------------------------------------------------------


class SurfaceComponentOut(BaseModel):
    component_id: int | None
    name: str
    volume_m3: float
    emerged_fraction: float
    has_shape: bool


class SilhouetteOut(BaseModel):
    cell_m: float
    u0_m: float
    v0_m: float
    rows: list[list[int]]


class SurfaceOut(BaseModel):
    engine_version: str
    environment: schemas.EnvironmentUsed
    floats: bool
    reserve_buoyancy_kg: float
    attitude: schemas.AttitudeOut | None
    submerged_volume_m3: float
    emerged_volume_fraction: float
    waterplane_area_m2: float
    freeboard_m: float
    draft_m: float
    cg_depth_m: float
    trim_stiffness_nm_per_rad: float | None
    heel_stiffness_nm_per_rad: float | None
    gm_longitudinal_m: float | None
    gm_transverse_m: float | None
    stable: bool
    waterplane_normal: Vec3
    waterplane_offset_m: float
    shaped_volume_fraction: float
    components: list[SurfaceComponentOut]
    profile: SilhouetteOut | None
    stern: SilhouetteOut | None
    cg_world_m: Vec3 | None
    cb_world_m: Vec3 | None
    notices: list[schemas.NoticeOut]


class ShapesImportOut(BaseModel):
    matched: list[str]
    """Componentes que han recibido su forma."""
    unmatched: list[str]
    """Formas del fichero sin componente con ese nombre."""
    missing: list[str]
    """Componentes con volumen que se han quedado sin forma."""
    meshes: int = 0
    """Componentes que han recibido también la malla del CAD para el visor 3D."""
    source: dict[str, Any]


# --- formas ---------------------------------------------------------------------------------

_CACHE: OrderedDict[tuple[str, str], Shape] = OrderedDict()
_CACHE_LOCK = Lock()
_CACHE_SIZE = 256


def shape_loader(store: AttachmentStore) -> ShapeLoader:
    """Lee formas del almacén, con caché (por contenido: nunca cambian)."""

    def load(sha: str) -> Shape | None:
        key = (str(store.root), sha)
        with _CACHE_LOCK:
            if key in _CACHE:
                _CACHE.move_to_end(key)
                return _CACHE[key]
        if not is_sha256(sha) or not store.exists(sha):
            return None
        shape = shape_from_bytes(store.path(sha).read_bytes())
        with _CACHE_LOCK:
            _CACHE[key] = shape
            while len(_CACHE) > _CACHE_SIZE:
                _CACHE.popitem(last=False)
        return shape

    return load


def _silhouette(s: Any) -> SilhouetteOut | None:
    if s is None:
        return None
    return SilhouetteOut(cell_m=s.cell_m, u0_m=s.u0_m, v0_m=s.v0_m, rows=[list(r) for r in s.rows])


def surface_out(
    result: SurfaceResult, component_ids: Sequence[int | None], env: Environment
) -> SurfaceOut:
    att = result.attitude
    return SurfaceOut(
        engine_version=ENGINE_VERSION,
        environment=schemas.EnvironmentUsed(
            name=env.name,
            water_density_kg_m3=env.water_density_kg_m3,
            gravity_m_s2=env.gravity_m_s2,
        ),
        floats=result.floats,
        reserve_buoyancy_kg=result.reserve_buoyancy_kg,
        attitude=None
        if att is None
        else schemas.AttitudeOut(
            bow_up_deg=att.bow_up_deg, heel_starboard_deg=att.heel_starboard_deg
        ),
        submerged_volume_m3=result.submerged_volume_m3,
        emerged_volume_fraction=result.emerged_volume_fraction,
        waterplane_area_m2=result.waterplane_area_m2,
        freeboard_m=result.freeboard_m,
        draft_m=result.draft_m,
        cg_depth_m=result.cg_depth_m,
        trim_stiffness_nm_per_rad=result.trim_stiffness_nm_per_rad,
        heel_stiffness_nm_per_rad=result.heel_stiffness_nm_per_rad,
        gm_longitudinal_m=result.gm_longitudinal_m,
        gm_transverse_m=result.gm_transverse_m,
        stable=result.stable,
        waterplane_normal=result.waterplane_normal,
        waterplane_offset_m=result.waterplane_offset_m,
        shaped_volume_fraction=result.shaped_volume_fraction,
        components=[
            SurfaceComponentOut(
                component_id=component_ids[c.index],
                name=c.name,
                volume_m3=c.volume_m3,
                emerged_fraction=c.emerged_fraction,
                has_shape=c.has_shape,
            )
            for c in result.components
        ],
        profile=_silhouette(result.profile),
        stern=_silhouette(result.stern),
        cg_world_m=result.cg_world_m,
        cb_world_m=result.cb_world_m,
        notices=[
            schemas.NoticeOut(
                code=n.code, severity=n.severity, message=n.message, subject=n.subject
            )
            for n in result.notices
        ],
    )


def compute_surface(
    physics: RovConfiguration,
    env: Environment,
    shape_shas: Sequence[str | None],
    component_ids: Sequence[int | None],
    load: ShapeLoader,
) -> SurfaceOut:
    """Equilibrio flotando. Una forma que falta en el almacén cuenta como «sin forma»."""
    shapes = [load(sha) if sha else None for sha in shape_shas]
    if not any(shapes):
        raise InputError(
            "Ningún componente tiene forma: importa el fichero .rovformas que genera "
            "rovlab importar-step"
        )
    return surface_out(surface_equilibrium(physics, env, shapes), component_ids, env)


# --- endpoints ------------------------------------------------------------------------------


@router.get("/configurations/{config_id}/surface", response_model=SurfaceOut)
def configuration_surface(
    config_id: int,
    request: Request,
    session: SessionDep,
    environment_id: int | None = None,
    rho: Annotated[float | None, Query(gt=0, description="kg/m³")] = None,
    g: Annotated[float | None, Query(gt=0, description="m/s²")] = None,
) -> SurfaceOut:
    """Calado, trimado, escora y estabilidad del ROV flotando en superficie."""
    config = _get_config(session, config_id)
    env = _environment(session, environment_id, rho, g)
    store = attachment_store(request)
    try:
        return compute_surface(
            to_physics_config(config),
            env,
            [c.shape_sha256 for c in config.components],
            [c.id for c in config.components],
            shape_loader(store),
        )
    except InputError as exc:
        raise HTTPException(422, str(exc)) from exc


def assign_shapes(
    config: Configuration, entries: list[ShapeEntry], store: AttachmentStore
) -> tuple[list[str], int]:
    """Da a cada componente la forma (y la malla) con su mismo nombre y las guarda por
    contenido. Devuelve los nombres asignados y cuántos llevan malla."""
    by_name = {e.name: e for e in entries}
    matched: list[str] = []
    meshes = 0
    for row in config.components:
        entry = by_name.get(row.name)
        if entry is not None:
            row.shape_sha256 = store.put_bytes(shape_to_bytes(entry.shape)).sha256
            # Un fichero sin mallas quita las que hubiera: no corresponderían a estas formas.
            row.mesh_sha256 = (
                None if entry.mesh is None else store.put_bytes(mesh_to_bytes(entry.mesh)).sha256
            )
            meshes += entry.mesh is not None
            matched.append(row.name)
    return matched, meshes


@router.post("/configurations/{config_id}/shapes", response_model=ShapesImportOut)
async def import_shapes(
    config_id: int,
    request: Request,
    session: SessionDep,
    user: UserDep,
    file: Annotated[UploadFile, File()],
) -> ShapesImportOut:
    """Asigna a cada componente la forma con su mismo nombre (fichero .rovformas)."""
    config = _editable(session, config_id)
    store = attachment_store(request)
    raw = await file.read(MAX_SHAPES_FILE_MB * 1024 * 1024 + 1)
    if len(raw) > MAX_SHAPES_FILE_MB * 1024 * 1024:
        raise HTTPException(413, f"El fichero de formas supera {MAX_SHAPES_FILE_MB} MB")
    try:
        entries, source = read_shapes_file(raw)
    except InputError as exc:
        raise HTTPException(422, str(exc)) from exc
    matched, meshes = assign_shapes(config, entries, store)
    if not matched:
        raise HTTPException(
            422, "Ninguna forma del fichero corresponde a un componente con el mismo nombre"
        )
    names = {c.name for c in config.components}
    unmatched = [e.name for e in entries if e.name not in names]
    missing = [
        c.name
        for c in config.components
        if c.shape_sha256 is None and c.installed and c.volume_m3 > 0
    ]
    _audit(
        session,
        user,
        "configuration",
        config.id,
        "shapes",
        {
            "filename": file.filename,
            "matched": len(matched),
            "meshes": meshes,
            "step": source.get("step"),
        },
        config.id,
    )
    _commit(session)
    return ShapesImportOut(
        matched=matched, unmatched=unmatched, missing=missing, meshes=meshes, source=source
    )


@router.delete("/configurations/{config_id}/shapes", status_code=204)
def delete_shapes(config_id: int, session: SessionDep, user: UserDep) -> None:
    """Quita las formas de todos los componentes (los ficheros se conservan)."""
    config = _editable(session, config_id)
    count = 0
    for row in config.components:
        if row.shape_sha256 is not None:
            row.shape_sha256 = None
            count += 1
        row.mesh_sha256 = None
    _audit(session, user, "configuration", config.id, "shapes_removed", {"count": count}, config.id)
    _commit(session)
