"""Endpoints REST /api/v1."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from rovlab.api import schemas
from rovlab.api.auth import get_session, require_editor, require_user
from rovlab.api.mapping import (
    apply_component_fields,
    apply_load_fields,
    component_to_dict,
    compute_out,
    configuration_content_hash,
    load_to_dict,
    load_to_fields,
    physics_to_fields,
    to_physics_config,
    uncertainty_out,
)
from rovlab.db.models import (
    AuditEvent,
    ComponentRow,
    Configuration,
    ConfigurationStatus,
    EnvironmentPreset,
    ExternalLoadRow,
    Rov,
)
from rovlab.importers.csv_export import configuration_csv_text
from rovlab.importers.csv_import import decode_bytes, import_csv_text
from rovlab.importers.template import template_text
from rovlab.importers.xlsx import (
    XLSX_MIME,
    configuration_xlsx_bytes,
    import_xlsx_bytes,
    looks_like_xlsx,
    template_xlsx_bytes,
)
from rovlab.physics import ENGINE_VERSION, Environment, InputError
from rovlab.physics.depth import at_depth
from rovlab.physics.uncertainty import DEFAULT_SAMPLES, propagate

# Todo lo de este router exige sesión iniciada; las escrituras, además, rol editor o admin.
router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_user)])
public_router = APIRouter(prefix="/api/v1")


# --- dependencias --------------------------------------------------------------------------

SessionDep = Annotated[Session, Depends(get_session)]
UserDep = Annotated[str, Depends(require_editor)]
"""Nombre del usuario que modifica, para la auditoría (exige rol editor o admin)."""


def _not_found(what: str) -> HTTPException:
    return HTTPException(status_code=404, detail=f"{what} no existe")


def _audit(
    session: Session,
    user: str,
    entity: str,
    entity_id: int,
    action: str,
    diff: dict[str, Any] | None = None,
    configuration_id: int | None = None,
    rov_id: int | None = None,
) -> None:
    if rov_id is None:
        if entity == "rov":
            rov_id = entity_id
        elif configuration_id is not None:
            config = session.get(Configuration, configuration_id)
            rov_id = config.rov_id if config is not None else None
    session.add(
        AuditEvent(
            user=user,
            entity=entity,
            entity_id=entity_id,
            configuration_id=configuration_id,
            rov_id=rov_id,
            action=action,
            diff=_jsonable(diff or {}),
        )
    )


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]  # pyright: ignore[reportUnknownVariableType]
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _changes(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    return {k: [before.get(k), v] for k, v in after.items() if before.get(k) != v}


def _commit(session: Session, *, flush_only: bool = False) -> None:
    try:
        if flush_only:
            session.flush()
        else:
            session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(409, "Ya existe un elemento con ese nombre o código") from exc


def _flush(session: Session) -> None:
    _commit(session, flush_only=True)


# --- salud y preajustes ------------------------------------------------------------------


@public_router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "engine_version": ENGINE_VERSION}


@router.get("/environments", response_model=list[schemas.EnvironmentOut])
def list_environments(session: SessionDep) -> list[EnvironmentPreset]:
    return list(session.scalars(select(EnvironmentPreset).order_by(EnvironmentPreset.id)))


@router.get("/template.csv")
def download_template() -> Response:
    return _csv_response(template_text(), "plantilla_componentes.csv")


@router.get("/template.xlsx")
def download_template_xlsx() -> Response:
    return _xlsx_response(template_xlsx_bytes(), "plantilla_componentes.xlsx")


# --- ROV ------------------------------------------------------------------------------------


def _summary(config: Configuration) -> schemas.ConfigurationSummary:
    summary = schemas.ConfigurationSummary.model_validate(config)
    summary.component_count = len(config.components)
    return summary


def _rov_out(rov: Rov) -> schemas.RovOut:
    out = schemas.RovOut.model_validate(rov, from_attributes=True)
    out.configurations = [_summary(c) for c in rov.configurations]
    return out


@router.get("/rovs", response_model=list[schemas.RovOut])
def list_rovs(session: SessionDep) -> list[schemas.RovOut]:
    return [_rov_out(r) for r in session.scalars(select(Rov).order_by(Rov.code))]


@router.post("/rovs", response_model=schemas.RovOut, status_code=201)
def create_rov(body: schemas.RovIn, session: SessionDep, user: UserDep) -> schemas.RovOut:
    rov = Rov(**body.model_dump())
    session.add(rov)
    _flush(session)
    _audit(session, user, "rov", rov.id, "create", body.model_dump())
    _commit(session)
    return _rov_out(rov)


def _get_rov(session: Session, rov_id: int) -> Rov:
    rov = session.get(Rov, rov_id)
    if rov is None:
        raise _not_found("El ROV")
    return rov


@router.get("/rovs/{rov_id}", response_model=schemas.RovOut)
def get_rov(rov_id: int, session: SessionDep) -> schemas.RovOut:
    return _rov_out(_get_rov(session, rov_id))


@router.patch("/rovs/{rov_id}", response_model=schemas.RovOut)
def update_rov(
    rov_id: int, body: schemas.RovPatch, session: SessionDep, user: UserDep
) -> schemas.RovOut:
    rov = _get_rov(session, rov_id)
    values = body.model_dump(exclude_unset=True)
    before = {k: getattr(rov, k) for k in values}
    for k, v in values.items():
        setattr(rov, k, v)
    _audit(session, user, "rov", rov.id, "update", _changes(before, values))
    _commit(session)
    return _rov_out(rov)


@router.delete("/rovs/{rov_id}", status_code=204)
def delete_rov(rov_id: int, session: SessionDep, user: UserDep) -> Response:
    rov = _get_rov(session, rov_id)
    if any(c.status == ConfigurationStatus.FROZEN for c in rov.configurations):
        raise HTTPException(409, "El ROV tiene configuraciones congeladas: no se puede borrar")
    _audit(session, user, "rov", rov.id, "delete", {"code": rov.code, "name": rov.name})
    session.delete(rov)
    _commit(session)
    return Response(status_code=204)


# --- configuraciones -------------------------------------------------------------------------


def _get_config(session: Session, config_id: int) -> Configuration:
    config = session.get(Configuration, config_id)
    if config is None:
        raise _not_found("La configuración")
    return config


def _editable(session: Session, config_id: int) -> Configuration:
    config = _get_config(session, config_id)
    if config.status == ConfigurationStatus.FROZEN:
        raise HTTPException(
            409, "La configuración está congelada: crea una nueva a partir de ella para cambiarla"
        )
    return config


def _config_out(config: Configuration) -> schemas.ConfigurationOut:
    summary = _summary(config)
    return schemas.ConfigurationOut(
        **summary.model_dump(),
        rov_code=config.rov.code,
        rov_name=config.rov.name,
        content_hash=configuration_content_hash(config),
        components=[schemas.ComponentOut(**component_to_dict(c)) for c in config.components],
        external_loads=[schemas.ExternalLoadOut(**load_to_dict(x)) for x in config.external_loads],
    )


@router.post(
    "/rovs/{rov_id}/configurations", response_model=schemas.ConfigurationOut, status_code=201
)
def create_configuration(
    rov_id: int, body: schemas.ConfigurationIn, session: SessionDep, user: UserDep
) -> schemas.ConfigurationOut:
    rov = _get_rov(session, rov_id)
    config = Configuration(rov=rov, name=body.name, notes=body.notes, created_by=user)
    session.add(config)
    _flush(session)
    _audit(session, user, "configuration", config.id, "create", body.model_dump(), config.id)
    _commit(session)
    return _config_out(config)


@router.get("/configurations/{config_id}", response_model=schemas.ConfigurationOut)
def get_configuration(config_id: int, session: SessionDep) -> schemas.ConfigurationOut:
    return _config_out(_get_config(session, config_id))


@router.patch("/configurations/{config_id}", response_model=schemas.ConfigurationOut)
def update_configuration(
    config_id: int, body: schemas.ConfigurationPatch, session: SessionDep, user: UserDep
) -> schemas.ConfigurationOut:
    config = _get_config(session, config_id)
    values = body.model_dump(exclude_unset=True)
    if config.status == ConfigurationStatus.FROZEN and set(values) - {"notes"}:
        raise HTTPException(409, "En una configuración congelada solo se pueden cambiar las notas")
    before = {k: getattr(config, k) for k in values}
    for k, v in values.items():
        setattr(config, k, v)
    _audit(session, user, "configuration", config.id, "update", _changes(before, values), config.id)
    _commit(session)
    return _config_out(config)


@router.delete("/configurations/{config_id}", status_code=204)
def delete_configuration(config_id: int, session: SessionDep, user: UserDep) -> Response:
    config = _editable(session, config_id)
    _audit(session, user, "configuration", config.id, "delete", {"name": config.name}, config.id)
    session.delete(config)
    _commit(session)
    return Response(status_code=204)


@router.post(
    "/configurations/{config_id}/derive",
    response_model=schemas.ConfigurationOut,
    status_code=201,
)
def derive_configuration(
    config_id: int, body: schemas.DeriveIn, session: SessionDep, user: UserDep
) -> schemas.ConfigurationOut:
    """Nueva configuración en borrador copiada de esta (escenario o versión siguiente)."""
    source = _get_config(session, config_id)
    child = derive_copy(session, source, body.name, body.notes, user)
    _audit(session, user, "configuration", child.id, "derive", {"parent_id": source.id}, child.id)
    _commit(session)
    return _config_out(child)


def derive_copy(
    session: Session, source: Configuration, name: str, notes: str, user: str
) -> Configuration:
    """Copia en borrador de `source` (componentes y cargas), ya con id. Sin commit."""
    child = Configuration(
        rov_id=source.rov_id,
        name=name,
        notes=notes,
        parent_id=source.id,
        created_by=user,
    )
    for c in source.components:
        row = ComponentRow(sort_order=c.sort_order)
        values = component_to_dict(c)
        values.pop("id")
        apply_component_fields(row, values)
        child.components.append(row)
    for load in source.external_loads:
        row = ExternalLoadRow(sort_order=load.sort_order)
        values = load_to_dict(load)
        values.pop("id")
        apply_load_fields(row, values)
        child.external_loads.append(row)
    session.add(child)
    _flush(session)
    return child


@router.post("/configurations/{config_id}/freeze", response_model=schemas.ConfigurationOut)
def freeze_configuration(
    config_id: int, session: SessionDep, user: UserDep
) -> schemas.ConfigurationOut:
    config = _editable(session, config_id)
    freeze(session, config, user)
    _commit(session)
    return _config_out(config)


def freeze(session: Session, config: Configuration, user: str, reason: str = "") -> None:
    """Congela la configuración (sin commit). No hace nada si ya lo está."""
    if config.status == ConfigurationStatus.FROZEN:
        return
    if not config.components:
        raise HTTPException(409, "No se puede congelar una configuración sin componentes")
    config.status = ConfigurationStatus.FROZEN
    config.frozen_at = datetime.now(UTC)
    diff: dict[str, Any] = {"content_hash": configuration_content_hash(config)}
    if reason:
        diff["reason"] = reason
    _audit(session, user, "configuration", config.id, "freeze", diff, config.id)


@router.get("/configurations/{config_id}/audit", response_model=list[schemas.AuditEventOut])
def configuration_audit(config_id: int, session: SessionDep) -> list[AuditEvent]:
    _get_config(session, config_id)
    query = (
        select(AuditEvent)
        .where(AuditEvent.configuration_id == config_id)
        .order_by(AuditEvent.id.desc())
        .limit(500)
    )
    return list(session.scalars(query))


# --- componentes -----------------------------------------------------------------------------


def _next_order(
    session: Session, model: type[ComponentRow] | type[ExternalLoadRow], cid: int
) -> int:
    current = session.scalar(
        select(func.max(model.sort_order)).where(model.configuration_id == cid)
    )
    return 0 if current is None else current + 1


def _validated_component(row: ComponentRow) -> None:
    """Comprueba con el motor que la fila es un componente válido (lanza 422 si no)."""
    from rovlab.api.mapping import to_physics_component

    try:
        to_physics_component(row)
    except (InputError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post(
    "/configurations/{config_id}/components",
    response_model=schemas.ComponentOut,
    status_code=201,
)
def create_component(
    config_id: int, body: schemas.ComponentIn, session: SessionDep, user: UserDep
) -> schemas.ComponentOut:
    config = _editable(session, config_id)
    values = body.model_dump()
    order = values.pop("sort_order")
    row = ComponentRow(
        configuration_id=config.id,
        sort_order=order if order is not None else _next_order(session, ComponentRow, config.id),
    )
    apply_component_fields(row, values)
    _validated_component(row)
    session.add(row)
    _flush(session)
    _audit(session, user, "component", row.id, "create", values, config.id)
    _commit(session)
    return schemas.ComponentOut(**component_to_dict(row))


def _get_component(session: Session, config_id: int, component_id: int) -> ComponentRow:
    row = session.get(ComponentRow, component_id)
    if row is None or row.configuration_id != config_id:
        raise _not_found("El componente")
    return row


@router.patch(
    "/configurations/{config_id}/components/{component_id}",
    response_model=schemas.ComponentOut,
)
def update_component(
    config_id: int,
    component_id: int,
    body: schemas.ComponentPatch,
    session: SessionDep,
    user: UserDep,
) -> schemas.ComponentOut:
    _editable(session, config_id)
    row = _get_component(session, config_id, component_id)
    values = body.model_dump(exclude_unset=True)
    for required in ("name", "mass_kg", "mass_source", "displacement_type", "volume_m3"):
        if required in values and values[required] is None:
            raise HTTPException(422, f"'{required}' no puede quedar vacío")
    if "volume_source" in values and values["volume_source"] is None:
        raise HTTPException(422, "'volume_source' no puede quedar vacío")
    if "cg_m" in values and values["cg_m"] is None:
        raise HTTPException(422, "'cg_m' no puede quedar vacío")
    before = component_to_dict(row)
    apply_component_fields(row, values)
    _validated_component(row)
    after = component_to_dict(row)
    _audit(
        session,
        user,
        "component",
        row.id,
        "update",
        {"_subject": before["name"], **_changes(before, {k: after[k] for k in values})},
        config_id,
    )
    _commit(session)
    return schemas.ComponentOut(**after)


@router.delete("/configurations/{config_id}/components/{component_id}", status_code=204)
def delete_component(
    config_id: int, component_id: int, session: SessionDep, user: UserDep
) -> Response:
    _editable(session, config_id)
    row = _get_component(session, config_id, component_id)
    _audit(session, user, "component", row.id, "delete", component_to_dict(row), config_id)
    session.delete(row)
    _commit(session)
    return Response(status_code=204)


# --- cargas externas ------------------------------------------------------------------------


@router.post(
    "/configurations/{config_id}/loads",
    response_model=schemas.ExternalLoadOut,
    status_code=201,
)
def create_load(
    config_id: int, body: schemas.ExternalLoadFields, session: SessionDep, user: UserDep
) -> schemas.ExternalLoadOut:
    config = _editable(session, config_id)
    row = ExternalLoadRow(
        configuration_id=config.id, sort_order=_next_order(session, ExternalLoadRow, config.id)
    )
    apply_load_fields(row, body.model_dump())
    session.add(row)
    _flush(session)
    _audit(session, user, "external_load", row.id, "create", body.model_dump(), config.id)
    _commit(session)
    return schemas.ExternalLoadOut(**load_to_dict(row))


def _get_load(session: Session, config_id: int, load_id: int) -> ExternalLoadRow:
    row = session.get(ExternalLoadRow, load_id)
    if row is None or row.configuration_id != config_id:
        raise _not_found("La carga externa")
    return row


@router.patch("/configurations/{config_id}/loads/{load_id}", response_model=schemas.ExternalLoadOut)
def update_load(
    config_id: int,
    load_id: int,
    body: schemas.ExternalLoadPatch,
    session: SessionDep,
    user: UserDep,
) -> schemas.ExternalLoadOut:
    _editable(session, config_id)
    row = _get_load(session, config_id, load_id)
    values = body.model_dump(exclude_unset=True)
    for required in ("name", "force_z_n", "point_m"):
        if required in values and values[required] is None:
            raise HTTPException(422, f"'{required}' no puede quedar vacío")
    before = load_to_dict(row)
    apply_load_fields(row, values)
    after = load_to_dict(row)
    _audit(
        session,
        user,
        "external_load",
        row.id,
        "update",
        _changes(before, {k: after[k] for k in values}),
        config_id,
    )
    _commit(session)
    return schemas.ExternalLoadOut(**after)


@router.delete("/configurations/{config_id}/loads/{load_id}", status_code=204)
def delete_load(config_id: int, load_id: int, session: SessionDep, user: UserDep) -> Response:
    _editable(session, config_id)
    row = _get_load(session, config_id, load_id)
    _audit(session, user, "external_load", row.id, "delete", load_to_dict(row), config_id)
    session.delete(row)
    _commit(session)
    return Response(status_code=204)


# --- resultados -------------------------------------------------------------------------------


DepthQuery = Annotated[
    float, Query(ge=0, le=11_000, description="Profundidad de cálculo en m (compresión)")
]


def _environment(
    session: Session, environment_id: int | None, rho: float | None, g: float | None
) -> Environment:
    if environment_id is not None:
        preset = session.get(EnvironmentPreset, environment_id)
        if preset is None:
            raise _not_found("El entorno")
        return Environment(
            water_density_kg_m3=rho if rho is not None else preset.water_density_kg_m3,
            gravity_m_s2=g if g is not None else preset.gravity_m_s2,
            name=preset.name,
        )
    if rho is None:
        raise HTTPException(422, "Indica el agua: environment_id o rho (kg/m³)")
    try:
        if g is None:
            return Environment(water_density_kg_m3=rho, name=f"ρ = {rho:g} kg/m³")
        return Environment(water_density_kg_m3=rho, gravity_m_s2=g, name=f"ρ = {rho:g} kg/m³")
    except InputError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/configurations/{config_id}/result", response_model=schemas.ResultOut)
def configuration_result(
    config_id: int,
    session: SessionDep,
    environment_id: int | None = None,
    rho: Annotated[float | None, Query(gt=0, description="kg/m³")] = None,
    g: Annotated[float | None, Query(gt=0, description="m/s²")] = None,
    bg_min_mm: Annotated[float | None, Query(ge=0)] = None,
    depth_m: DepthQuery = 0.0,
) -> schemas.ResultOut:
    config = _get_config(session, config_id)
    env = _environment(session, environment_id, rho, g)
    physics_config = to_physics_config(config)
    try:
        return compute_out(
            physics_config,
            env,
            bg_min_m=None if bg_min_mm is None else bg_min_mm / 1000,
            component_ids=[c.id for c in config.components],
            load_ids=[x.id for x in config.external_loads],
            depth_m=depth_m,
        )
    except InputError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/configurations/{config_id}/uncertainty", response_model=schemas.UncertaintyOut)
def configuration_uncertainty(
    config_id: int,
    session: SessionDep,
    environment_id: int | None = None,
    rho: Annotated[float | None, Query(gt=0, description="kg/m³")] = None,
    g: Annotated[float | None, Query(gt=0, description="m/s²")] = None,
    samples: Annotated[int, Query(ge=100, le=100_000)] = DEFAULT_SAMPLES,
    depth_m: DepthQuery = 0.0,
) -> schemas.UncertaintyOut:
    """Monte Carlo (σ propias o por defecto según la fuente): bandas ±2σ y sensibilidad."""
    config = _get_config(session, config_id)
    env = _environment(session, environment_id, rho, g)
    try:
        physics_config, _ = at_depth(to_physics_config(config), depth_m)
        result = propagate(physics_config, env, samples=samples)
    except InputError as exc:
        raise HTTPException(422, str(exc)) from exc
    return uncertainty_out(result, physics_config, [c.id for c in config.components])


# --- importación y exportación ----------------------------------------------------------------


def _attachment(filename: str) -> dict[str, str]:
    """Cabecera de descarga con el nombre en UTF-8 (RFC 6266) y una alternativa ASCII."""
    ascii_name = filename.encode("ascii", "replace").decode().replace("?", "_")
    return {
        "Content-Disposition": f'attachment; filename="{ascii_name}"; '
        f"filename*=UTF-8''{quote(filename)}"
    }


def _csv_response(text: str, filename: str) -> Response:
    return Response(
        content=("\ufeff" + text).encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers=_attachment(filename),
    )


def _xlsx_response(content: bytes, filename: str) -> Response:
    return Response(content=content, media_type=XLSX_MIME, headers=_attachment(filename))


async def _parse_upload(file: UploadFile, name: str) -> Any:
    """CSV o Excel: se distingue por el contenido (un .xlsx es un ZIP), no por la extensión."""
    raw = await file.read()
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(413, "El fichero supera 5 MB")
    if looks_like_xlsx(raw):
        return import_xlsx_bytes(raw, name=name)
    return import_csv_text(decode_bytes(raw), name=name)


@router.post("/configurations/{config_id}/import/preview", response_model=schemas.ImportPreviewOut)
async def import_preview(
    config_id: int,
    session: SessionDep,
    file: Annotated[UploadFile, File()],
    environment_id: int | None = None,
    rho: Annotated[float | None, Query(gt=0)] = None,
) -> schemas.ImportPreviewOut:
    config = _get_config(session, config_id)
    parsed = await _parse_upload(file, config.name)
    issues = [
        schemas.ImportIssueOut(level=str(i.level), message=i.message, line=i.line)
        for i in parsed.issues
    ]
    if parsed.config is None:
        return schemas.ImportPreviewOut(
            ok=False, issues=issues, components=[], external_loads=[], result=None
        )
    result = None
    if environment_id is not None or rho is not None:
        try:
            result = compute_out(parsed.config, _environment(session, environment_id, rho, None))
        except InputError as exc:
            issues.append(schemas.ImportIssueOut(level="error", message=str(exc), line=None))
    notes = parsed.component_notes
    return schemas.ImportPreviewOut(
        ok=True,
        issues=issues,
        components=[
            physics_to_fields(c, notes[i] if i < len(notes) else "")
            for i, c in enumerate(parsed.config.components)
        ],
        external_loads=[load_to_fields(x) for x in parsed.config.external_loads],
        result=result,
    )


@router.post("/configurations/{config_id}/import", response_model=schemas.ConfigurationOut)
async def import_apply(
    config_id: int,
    session: SessionDep,
    user: UserDep,
    file: Annotated[UploadFile, File()],
    mode: Literal["replace", "append"] = "replace",
) -> schemas.ConfigurationOut:
    config = _editable(session, config_id)
    parsed = await _parse_upload(file, config.name)
    if parsed.config is None:
        raise HTTPException(422, "; ".join(str(i) for i in parsed.errors) or "Fichero no válido")
    # Al reemplazar, cada componente conserva la forma del que tenía su mismo nombre.
    kept_shapes = {
        c.name: (c.shape_sha256, c.mesh_sha256) for c in config.components if c.shape_sha256
    }
    if mode == "replace":
        config.components.clear()
        config.external_loads.clear()
        session.flush()
    start = _next_order(session, ComponentRow, config.id)
    notes = parsed.component_notes
    for i, c in enumerate(parsed.config.components):
        row = ComponentRow(sort_order=start + i)
        fields = physics_to_fields(c, notes[i] if i < len(notes) else "")
        apply_component_fields(row, fields.model_dump())
        if mode == "replace":
            row.shape_sha256, row.mesh_sha256 = kept_shapes.get(row.name, (None, None))
        config.components.append(row)
    start = _next_order(session, ExternalLoadRow, config.id)
    for i, load in enumerate(parsed.config.external_loads):
        row = ExternalLoadRow(sort_order=start + i)
        apply_load_fields(row, load_to_fields(load).model_dump())
        config.external_loads.append(row)
    _audit(
        session,
        user,
        "configuration",
        config.id,
        "import",
        {
            "mode": mode,
            "filename": file.filename,
            "components": len(parsed.config.components),
            "external_loads": len(parsed.config.external_loads),
        },
        config.id,
    )
    _commit(session)
    session.refresh(config)
    return _config_out(config)


def _export_name(config: Configuration) -> str:
    return "".join(
        ch if ch.isalnum() or ch in "-_" else "_" for ch in f"{config.rov.code}_{config.name}"
    )


@router.get("/configurations/{config_id}/export.csv")
def export_csv(config_id: int, session: SessionDep) -> Response:
    config = _get_config(session, config_id)
    text = configuration_csv_text(
        to_physics_config(config),
        [c.notes for c in config.components],
        load_notes=[x.notes for x in config.external_loads],
    )
    return _csv_response(text, f"{_export_name(config)}.csv")


@router.get("/configurations/{config_id}/export.xlsx")
def export_xlsx(config_id: int, session: SessionDep) -> Response:
    config = _get_config(session, config_id)
    content = configuration_xlsx_bytes(
        to_physics_config(config),
        [c.notes for c in config.components],
        load_notes=[x.notes for x in config.external_loads],
        title=f"{config.rov.code} · {config.name}",
    )
    return _xlsx_response(content, f"{_export_name(config)}.xlsx")
