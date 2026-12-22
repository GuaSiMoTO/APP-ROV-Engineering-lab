"""Biblioteca (incremento 6): catálogo de componentes y materiales comunes a todos los ROV,
copia de componentes desde otra configuración y densidad del agua con TEOS-10."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from rovlab.api import schemas
from rovlab.api.auth import require_user
from rovlab.api.mapping import apply_component_fields, component_to_dict
from rovlab.api.routes import (
    SessionDep,
    UserDep,
    _audit,  # pyright: ignore[reportPrivateUsage]
    _commit,  # pyright: ignore[reportPrivateUsage]
    _editable,  # pyright: ignore[reportPrivateUsage]
    _flush,  # pyright: ignore[reportPrivateUsage]
    _next_order,  # pyright: ignore[reportPrivateUsage]
    _not_found,  # pyright: ignore[reportPrivateUsage]
    _validated_component,  # pyright: ignore[reportPrivateUsage]
)
from rovlab.api.schemas import CompressionCurve, _valid_curve  # pyright: ignore[reportPrivateUsage]
from rovlab.db.models import CatalogItem, ComponentRow, Material
from rovlab.physics import DisplacementType, InputError, Source
from rovlab.physics.water import DEFAULT_LATITUDE, DEFAULT_LONGITUDE, seawater_density

router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_user)])

MAX_COPY = 500


# --- materiales -------------------------------------------------------------------------------


class MaterialIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    density_kg_m3: float = Field(gt=0, le=25_000)
    displacement_type: DisplacementType = DisplacementType.SOLID
    density_source: Source = Source.ESTIMATED
    compression: CompressionCurve | None = None
    notes: str = ""

    @field_validator("compression")
    @classmethod
    def _check_curve(cls, v: CompressionCurve | None) -> CompressionCurve | None:
        return _valid_curve(v)


class MaterialOut(MaterialIn):
    id: int
    updated_at: datetime


def _material_out(row: Material) -> MaterialOut:
    return MaterialOut(
        id=row.id,
        name=row.name,
        density_kg_m3=row.density_kg_m3,
        displacement_type=DisplacementType(row.displacement_type),
        density_source=Source(row.density_source),
        compression=row.compression,  # pyright: ignore[reportArgumentType]
        notes=row.notes,
        updated_at=row.updated_at,
    )


def _material_values(body: MaterialIn) -> dict[str, Any]:
    return body.model_dump(mode="json")


@router.get("/materials", response_model=list[MaterialOut])
def list_materials(session: SessionDep) -> list[MaterialOut]:
    rows = session.scalars(select(Material).order_by(Material.name))
    return [_material_out(r) for r in rows]


@router.post("/materials", response_model=MaterialOut, status_code=201)
def create_material(body: MaterialIn, session: SessionDep, user: UserDep) -> MaterialOut:
    values = _material_values(body)
    row = Material(**values)
    session.add(row)
    _flush(session)
    _audit(session, user, "material", row.id, "create", values)
    _commit(session)
    return _material_out(row)


@router.put("/materials/{material_id}", response_model=MaterialOut)
def update_material(
    material_id: int, body: MaterialIn, session: SessionDep, user: UserDep
) -> MaterialOut:
    row = session.get(Material, material_id)
    if row is None:
        raise _not_found("El material")
    values = _material_values(body)
    for key, value in values.items():
        setattr(row, key, value)
    _audit(session, user, "material", row.id, "update", values)
    _commit(session)
    return _material_out(row)


@router.delete("/materials/{material_id}", status_code=204)
def delete_material(material_id: int, session: SessionDep, user: UserDep) -> Response:
    row = session.get(Material, material_id)
    if row is None:
        raise _not_found("El material")
    _audit(session, user, "material", row.id, "delete", {"name": row.name})
    session.delete(row)
    _commit(session)
    return Response(status_code=204)


# --- catálogo de componentes ----------------------------------------------------------------


class CatalogItemIn(BaseModel):
    """Componente sin posición: la pone cada ROV. El CB se guarda respecto al CG."""

    name: str = Field(min_length=1, max_length=200)
    category: str = ""
    group: str = ""
    displacement_type: DisplacementType
    mass_kg: float = Field(ge=0)
    mass_source: Source
    mass_sigma_kg: float | None = Field(default=None, ge=0)
    volume_m3: float = Field(ge=0)
    volume_source: Source
    volume_sigma_m3: float | None = Field(default=None, ge=0)
    cb_offset_m: schemas.Vec3 | None = None
    compression: CompressionCurve | None = None
    notes: str = ""

    @field_validator("compression")
    @classmethod
    def _check_curve(cls, v: CompressionCurve | None) -> CompressionCurve | None:
        return _valid_curve(v)


class CatalogItemOut(CatalogItemIn):
    id: int
    has_shape: bool
    created_by: str
    created_at: datetime
    updated_at: datetime


class FromComponentIn(BaseModel):
    configuration_id: int
    component_id: int
    name: str | None = Field(default=None, min_length=1, max_length=200)
    """Nombre en el catálogo; por defecto, el del componente."""


class InstantiateIn(BaseModel):
    catalog_item_id: int
    cg_m: schemas.Vec3
    quantity: int = Field(default=1, ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=200)


class MaterialComponentIn(BaseModel):
    """Componente nuevo a partir de un material: masa = densidad × volumen."""

    material_id: int
    name: str = Field(min_length=1, max_length=200)
    volume_m3: float = Field(gt=0)
    volume_source: Source = Source.CAD
    cg_m: schemas.Vec3
    cb_m: schemas.Vec3 | None = None
    group: str = ""
    quantity: int = Field(default=1, ge=1)


class CopyIn(BaseModel):
    source_configuration_id: int
    component_ids: list[int] = Field(min_length=1, max_length=MAX_COPY)


def _offset(row: CatalogItem) -> schemas.Vec3 | None:
    if row.cb_offset_x_m is None or row.cb_offset_y_m is None or row.cb_offset_z_m is None:
        return None
    return (row.cb_offset_x_m, row.cb_offset_y_m, row.cb_offset_z_m)


def _catalog_out(row: CatalogItem) -> CatalogItemOut:
    return CatalogItemOut(
        id=row.id,
        name=row.name,
        category=row.category,
        group=row.group,
        displacement_type=DisplacementType(row.displacement_type),
        mass_kg=row.mass_kg,
        mass_source=Source(row.mass_source),
        mass_sigma_kg=row.mass_sigma_kg,
        volume_m3=row.volume_m3,
        volume_source=Source(row.volume_source),
        volume_sigma_m3=row.volume_sigma_m3,
        cb_offset_m=_offset(row),
        compression=row.compression,  # pyright: ignore[reportArgumentType]
        notes=row.notes,
        has_shape=row.shape_sha256 is not None,
        created_by=row.created_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _apply_catalog(row: CatalogItem, body: CatalogItemIn) -> dict[str, Any]:
    values = body.model_dump(mode="json")
    offset = values.pop("cb_offset_m")
    for key, value in values.items():
        setattr(row, key, value)
    if offset is None:
        row.cb_offset_x_m = row.cb_offset_y_m = row.cb_offset_z_m = None
    else:
        row.cb_offset_x_m, row.cb_offset_y_m, row.cb_offset_z_m = (float(v) for v in offset)
    values["cb_offset_m"] = offset
    return values


def _get_item(session: SessionDep, item_id: int) -> CatalogItem:
    row = session.get(CatalogItem, item_id)
    if row is None:
        raise _not_found("El elemento del catálogo")
    return row


@router.get("/catalog", response_model=list[CatalogItemOut])
def list_catalog(session: SessionDep) -> list[CatalogItemOut]:
    rows = session.scalars(select(CatalogItem).order_by(CatalogItem.group, CatalogItem.name))
    return [_catalog_out(r) for r in rows]


@router.post("/catalog", response_model=CatalogItemOut, status_code=201)
def create_catalog_item(body: CatalogItemIn, session: SessionDep, user: UserDep) -> CatalogItemOut:
    row = CatalogItem(created_by=user)
    values = _apply_catalog(row, body)
    session.add(row)
    _flush(session)
    _audit(session, user, "catalog", row.id, "create", values)
    _commit(session)
    return _catalog_out(row)


@router.post("/catalog/from-component", response_model=CatalogItemOut, status_code=201)
def catalog_from_component(
    body: FromComponentIn, session: SessionDep, user: UserDep
) -> CatalogItemOut:
    """Guarda en el catálogo un componente de una configuración (con su forma y su curva)."""
    comp = session.get(ComponentRow, body.component_id)
    if comp is None or comp.configuration_id != body.configuration_id:
        raise _not_found("El componente")
    offset = None
    if comp.cb_x_m is not None and comp.cb_y_m is not None and comp.cb_z_m is not None:
        offset = (comp.cb_x_m - comp.cg_x_m, comp.cb_y_m - comp.cg_y_m, comp.cb_z_m - comp.cg_z_m)
    item = CatalogItemIn(
        name=body.name or comp.name,
        category=comp.category,
        group=comp.group,
        displacement_type=DisplacementType(comp.displacement_type),
        mass_kg=comp.mass_kg,
        mass_source=Source(comp.mass_source),
        mass_sigma_kg=comp.mass_sigma_kg,
        volume_m3=comp.volume_m3,
        volume_source=Source(comp.volume_source),
        volume_sigma_m3=comp.volume_sigma_m3,
        cb_offset_m=offset,
        compression=comp.compression,  # pyright: ignore[reportArgumentType]
        notes=comp.notes,
    )
    row = CatalogItem(created_by=user, shape_sha256=comp.shape_sha256, mesh_sha256=comp.mesh_sha256)
    values = _apply_catalog(row, item)
    session.add(row)
    _flush(session)
    values["from"] = {"configuration_id": comp.configuration_id, "component_id": comp.id}
    _audit(session, user, "catalog", row.id, "create", values)
    _commit(session)
    return _catalog_out(row)


@router.put("/catalog/{item_id}", response_model=CatalogItemOut)
def update_catalog_item(
    item_id: int, body: CatalogItemIn, session: SessionDep, user: UserDep
) -> CatalogItemOut:
    row = _get_item(session, item_id)
    values = _apply_catalog(row, body)
    _audit(session, user, "catalog", row.id, "update", values)
    _commit(session)
    return _catalog_out(row)


@router.delete("/catalog/{item_id}", status_code=204)
def delete_catalog_item(item_id: int, session: SessionDep, user: UserDep) -> Response:
    row = _get_item(session, item_id)
    _audit(session, user, "catalog", row.id, "delete", {"name": row.name})
    session.delete(row)
    _commit(session)
    return Response(status_code=204)


# --- añadir componentes a una configuración ---------------------------------------------------


def _add_component(
    session: SessionDep, user: str, config_id: int, values: dict[str, Any], how: dict[str, Any]
) -> ComponentRow:
    row = ComponentRow(
        configuration_id=config_id, sort_order=_next_order(session, ComponentRow, config_id)
    )
    apply_component_fields(row, values)
    _validated_component(row)
    session.add(row)
    _flush(session)
    _audit(session, user, "component", row.id, "create", {**values, **how}, config_id)
    return row


def _plus(a: schemas.Vec3, b: schemas.Vec3) -> schemas.Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


@router.post(
    "/configurations/{config_id}/components/from-catalog",
    response_model=schemas.ComponentOut,
    status_code=201,
)
def component_from_catalog(
    config_id: int, body: InstantiateIn, session: SessionDep, user: UserDep
) -> schemas.ComponentOut:
    config = _editable(session, config_id)
    item = _get_item(session, body.catalog_item_id)
    offset = _offset(item)
    values: dict[str, Any] = {
        "name": body.name or item.name,
        "category": item.category,
        "group": item.group,
        "installed": True,
        "quantity": body.quantity,
        "mass_kg": item.mass_kg,
        "mass_source": item.mass_source,
        "mass_sigma_kg": item.mass_sigma_kg,
        "displacement_type": item.displacement_type,
        "volume_m3": item.volume_m3,
        "volume_source": item.volume_source,
        "volume_sigma_m3": item.volume_sigma_m3,
        "cg_m": body.cg_m,
        "cb_m": None if offset is None else _plus(body.cg_m, offset),
        "position_source": Source.ESTIMATED.value,
        "position_sigma_m": None,
        "compression": item.compression,
        "shape_sha256": item.shape_sha256,
        "mesh_sha256": item.mesh_sha256,
        "notes": item.notes,
    }
    row = _add_component(
        session, user, config.id, values, {"from_catalog": {"id": item.id, "name": item.name}}
    )
    _commit(session)
    return schemas.ComponentOut(**component_to_dict(row))


@router.post(
    "/configurations/{config_id}/components/from-material",
    response_model=schemas.ComponentOut,
    status_code=201,
)
def component_from_material(
    config_id: int, body: MaterialComponentIn, session: SessionDep, user: UserDep
) -> schemas.ComponentOut:
    config = _editable(session, config_id)
    material = session.get(Material, body.material_id)
    if material is None:
        raise _not_found("El material")
    values: dict[str, Any] = {
        "name": body.name,
        "category": "",
        "group": body.group,
        "installed": True,
        "quantity": body.quantity,
        "mass_kg": material.density_kg_m3 * body.volume_m3,
        "mass_source": material.density_source,
        "mass_sigma_kg": None,
        "displacement_type": material.displacement_type,
        "volume_m3": body.volume_m3,
        "volume_source": body.volume_source.value,
        "volume_sigma_m3": None,
        "cg_m": body.cg_m,
        "cb_m": body.cb_m,
        "position_source": Source.ESTIMATED.value,
        "position_sigma_m": None,
        "compression": material.compression,
        "notes": f"{material.name}, {material.density_kg_m3:g} kg/m³".replace(".", ","),
    }
    row = _add_component(
        session, user, config.id, values, {"material": {"id": material.id, "name": material.name}}
    )
    _commit(session)
    return schemas.ComponentOut(**component_to_dict(row))


@router.post(
    "/configurations/{config_id}/components/copy",
    response_model=list[schemas.ComponentOut],
    status_code=201,
)
def copy_components(
    config_id: int, body: CopyIn, session: SessionDep, user: UserDep
) -> list[schemas.ComponentOut]:
    """Copia componentes de otra configuración (de este u otro ROV), en la misma posición."""
    config = _editable(session, config_id)
    if body.source_configuration_id == config.id:
        raise HTTPException(422, "Elige otra configuración de origen")
    wanted = set(body.component_ids)
    rows = list(
        session.scalars(
            select(ComponentRow)
            .where(ComponentRow.configuration_id == body.source_configuration_id)
            .where(ComponentRow.id.in_(wanted))
            .order_by(ComponentRow.sort_order, ComponentRow.id)
        )
    )
    if len(rows) != len(wanted):
        raise _not_found("Alguno de los componentes")
    out: list[schemas.ComponentOut] = []
    for src in rows:
        values = component_to_dict(src)
        for key in ("id", "sort_order"):
            values.pop(key)
        values = schemas.ComponentFields(**values).model_dump(mode="json") | {
            "shape_sha256": src.shape_sha256,
            "mesh_sha256": src.mesh_sha256,
        }
        how = {"copied_from": {"configuration_id": src.configuration_id, "component_id": src.id}}
        row = _add_component(session, user, config.id, values, how)
        out.append(schemas.ComponentOut(**component_to_dict(row)))
    _commit(session)
    return out


# --- densidad del agua --------------------------------------------------------------------


class WaterDensityOut(BaseModel):
    density_kg_m3: float
    absolute_salinity_g_kg: float
    conservative_temperature_c: float
    pressure_dbar: float
    method: str


@router.get("/water-density", response_model=WaterDensityOut)
def water_density(
    salinity: Annotated[float, Query(ge=0, le=42, description="Salinidad práctica (PSU)")],
    temperature_c: Annotated[float, Query(ge=-2, le=40)],
    depth_m: Annotated[float, Query(ge=0, le=11_000)] = 0.0,
    latitude: Annotated[float, Query(ge=-90, le=90)] = DEFAULT_LATITUDE,
    longitude: Annotated[float, Query(ge=-180, le=360)] = DEFAULT_LONGITUDE,
) -> WaterDensityOut:
    """Densidad in situ con TEOS-10 (GSW). Agua dulce: salinidad 0."""
    try:
        w = seawater_density(salinity, temperature_c, depth_m, latitude, longitude)
    except InputError as exc:
        raise HTTPException(422, str(exc)) from exc
    return WaterDensityOut(
        density_kg_m3=w.density_kg_m3,
        absolute_salinity_g_kg=w.absolute_salinity_g_kg,
        conservative_temperature_c=w.conservative_temperature_c,
        pressure_dbar=w.pressure_dbar,
        method=w.method,
    )
