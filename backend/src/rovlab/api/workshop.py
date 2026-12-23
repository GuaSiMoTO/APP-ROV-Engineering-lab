"""Medir en el taller (incremento 12): plan de medidas, vista previa de las medidas tecleadas
y una versión nueva con ellas.

El plan dice qué datos medir y en qué orden según lo que reducen la incertidumbre
(`physics.measurement_plan`). En el taller se teclean las pesadas, los volúmenes por inmersión
o las posiciones; la vista previa calcula el resultado y la incertidumbre antes y después sin
guardar nada, y al guardar se crea un borrador derivado con esos datos como `medido`.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session

from rovlab.api import schemas
from rovlab.api.auth import get_session, require_editor, require_user
from rovlab.api.mapping import to_physics_config
from rovlab.api.routes import (
    DepthQuery,
    _audit,
    _commit,
    _config_out,
    _environment,
    _get_config,
    derive_copy,
)
from rovlab.db.models import ComponentRow, Configuration
from rovlab.importers.step_rules import SOURCE_LABEL_ES
from rovlab.physics import Environment, InputError
from rovlab.physics.depth import at_depth
from rovlab.physics.hydrostatics import compute
from rovlab.physics.measurement_plan import PLAN_SAMPLES, measurement_plan
from rovlab.physics.model import Component, RovConfiguration, Source
from rovlab.physics.uncertainty import Band, propagate

router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_user)])
SessionDep = Annotated[Session, Depends(get_session)]
UserDep = Annotated[str, Depends(require_editor)]

Variable = Literal["mass", "volume", "position"]

SUSPICIOUS_CHANGE = 0.3
"""Cambio relativo a partir del cual se avisa de que una medida puede estar mal tecleada."""


# --- esquemas -------------------------------------------------------------------------------


def _band(b: Band) -> schemas.BandOut:
    return schemas.BandOut(nominal=b.nominal, sigma=b.sigma, p2_5=b.p2_5, p97_5=b.p97_5)


class PlanStepOut(BaseModel):
    component_id: int
    name: str
    variable: Variable
    quantity: int
    displacement_type: str
    value: float
    """Valor actual del dato por unidad: kg, m³ o, para la posición, la coordenada Z en m."""
    cg_m: schemas.Vec3
    source: str | None
    net_buoyancy_share: float
    pitch_share: float
    sigma_before: float
    sigma_after: float
    net_sigma_after_kg: float
    pitch_sigma_after_deg: float | None


class MeasurementPlanOut(BaseModel):
    samples: int
    net_buoyancy_kg: schemas.BandOut
    bow_up_deg: schemas.BandOut | None
    heel_starboard_deg: schemas.BandOut | None
    estimated_mass_fraction: float
    measured_mass_fraction: float
    steps: list[PlanStepOut]


class WorkshopEntry(BaseModel):
    """Lo medido de un componente. Lo que no se indica se queda como estaba."""

    component_id: int
    mass_kg: float | None = Field(None, ge=0, description="Masa por unidad, en aire")
    mass_sigma_kg: float | None = Field(None, gt=0, description="σ de la pesada (báscula)")
    volume_m3: float | None = Field(None, ge=0, description="Volumen desplazado por unidad")
    volume_sigma_m3: float | None = Field(None, gt=0)
    cg_m: schemas.Vec3 | None = None
    position_sigma_m: float | None = Field(None, gt=0)
    note: str = Field("", max_length=500, description="Cómo se midió, para las notas")

    @model_validator(mode="after")
    def _something(self) -> WorkshopEntry:
        if self.mass_kg is None and self.volume_m3 is None and self.cg_m is None:
            raise ValueError("Cada medida necesita masa, volumen o posición")
        return self


class WorkshopIn(BaseModel):
    entries: list[WorkshopEntry] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def _unique(self) -> WorkshopIn:
        ids = [e.component_id for e in self.entries]
        if len(ids) != len(set(ids)):
            raise ValueError("Hay un componente repetido en las medidas")
        return self


class WorkshopApplyIn(WorkshopIn):
    name: str = Field(min_length=1, max_length=200)
    notes: str = Field("", max_length=5000)


class WorkshopFigures(BaseModel):
    total_mass_kg: float
    displaced_volume_m3: float
    net_buoyancy_kg: schemas.BandOut
    bow_up_deg: schemas.BandOut | None
    heel_starboard_deg: schemas.BandOut | None
    bg_m: float
    estimated_mass_fraction: float


class WorkshopChange(BaseModel):
    component_id: int
    name: str
    variable: Variable
    before: float
    after: float
    """kg o m³ por unidad; para la posición, el desplazamiento del CG en m."""
    before_source: str | None
    suspicious: bool
    """El cambio relativo pasa del 30 %: puede ser una pesada mal tecleada (g por kg)."""


class WorkshopPreviewOut(BaseModel):
    before: WorkshopFigures
    after: WorkshopFigures
    changes: list[WorkshopChange]
    samples: int


# --- cálculo --------------------------------------------------------------------------------


def _indexes(config: Configuration, entries: list[WorkshopEntry]) -> dict[int, int]:
    index_of = {row.id: i for i, row in enumerate(config.components)}
    for e in entries:
        if e.component_id not in index_of:
            raise HTTPException(422, f"El componente {e.component_id} no es de esta configuración")
    return index_of


def _measured(c: Component, e: WorkshopEntry) -> Component:
    if e.mass_kg is not None:
        c = replace(
            c, mass_kg=e.mass_kg, mass_source=Source.MEASURED, mass_sigma_kg=e.mass_sigma_kg
        )
    if e.volume_m3 is not None:
        c = replace(
            c,
            volume_m3=e.volume_m3,
            volume_source=Source.MEASURED,
            volume_sigma_m3=e.volume_sigma_m3,
        )
    if e.cg_m is not None:
        cb = c.cb_m
        if cb is not None:  # el CB se mueve con el CG: se conserva su separación
            d = tuple(n - o for n, o in zip(e.cg_m, c.cg_m, strict=True))
            cb = (cb[0] + d[0], cb[1] + d[1], cb[2] + d[2])
        c = replace(
            c,
            cg_m=e.cg_m,
            cb_m=cb,
            position_source=Source.MEASURED,
            position_sigma_m=e.position_sigma_m,
        )
    return c


def apply_entries(
    physics: RovConfiguration, index_of: dict[int, int], entries: list[WorkshopEntry]
) -> RovConfiguration:
    components = list(physics.components)
    for e in entries:
        i = index_of[e.component_id]
        components[i] = _measured(components[i], e)
    return replace(physics, components=tuple(components))


def _figures(physics: RovConfiguration, env: Environment, depth_m: float) -> WorkshopFigures:
    at, _ = at_depth(physics, depth_m)
    result = compute(at, env)
    u = propagate(at, env, samples=PLAN_SAMPLES)
    installed = [c for c in physics.components if c.installed]
    total = sum(c.mass_kg * c.quantity for c in installed)
    estimated = sum(c.mass_kg * c.quantity for c in installed if c.mass_source is Source.ESTIMATED)
    return WorkshopFigures(
        total_mass_kg=result.total_mass_kg,
        displaced_volume_m3=result.displaced_volume_m3,
        net_buoyancy_kg=_band(u.net_buoyancy_kg),
        bow_up_deg=_band(u.bow_up_deg) if u.bow_up_deg else None,
        heel_starboard_deg=_band(u.heel_starboard_deg) if u.heel_starboard_deg else None,
        bg_m=u.bg_m.nominal,
        estimated_mass_fraction=estimated / total if total > 0 else 0.0,
    )


def _source_label(source: Source | None) -> str | None:
    return None if source is None else SOURCE_LABEL_ES[source]


def _relative(before: float, after: float) -> float:
    return abs(after - before) / before if before > 0 else (0.0 if after == 0 else 1.0)


def _changes(
    config: Configuration, physics: RovConfiguration, entries: list[WorkshopEntry]
) -> list[WorkshopChange]:
    index_of = {row.id: i for i, row in enumerate(config.components)}
    out: list[WorkshopChange] = []
    for e in entries:
        c = physics.components[index_of[e.component_id]]
        base = {"component_id": e.component_id, "name": c.name}
        if e.mass_kg is not None:
            out.append(
                WorkshopChange(
                    **base,
                    variable="mass",
                    before=c.mass_kg,
                    after=e.mass_kg,
                    before_source=_source_label(c.mass_source),
                    suspicious=_relative(c.mass_kg, e.mass_kg) > SUSPICIOUS_CHANGE,
                )
            )
        if e.volume_m3 is not None:
            out.append(
                WorkshopChange(
                    **base,
                    variable="volume",
                    before=c.volume_m3,
                    after=e.volume_m3,
                    before_source=_source_label(c.volume_source),
                    suspicious=_relative(c.volume_m3, e.volume_m3) > SUSPICIOUS_CHANGE,
                )
            )
        if e.cg_m is not None:
            shift = sum((n - o) ** 2 for n, o in zip(e.cg_m, c.cg_m, strict=True)) ** 0.5
            out.append(
                WorkshopChange(
                    **base,
                    variable="position",
                    before=0.0,
                    after=shift,
                    before_source=_source_label(c.position_source),
                    suspicious=shift > 0.05,
                )
            )
    return out


# --- notas ------------------------------------------------------------------------------------


def _num(value: float, decimals: int) -> str:
    return f"{value:.{decimals}f}".replace(".", ",")


def _note(c: ComponentRow, e: WorkshopEntry, when: str, user: str) -> str:
    parts: list[str] = []
    if e.mass_kg is not None:
        before = SOURCE_LABEL_ES[Source(c.mass_source)]
        parts.append(f"masa {_num(e.mass_kg, 3)} kg (antes {_num(c.mass_kg, 3)} kg, {before})")
    if e.volume_m3 is not None:
        before = SOURCE_LABEL_ES[Source(c.volume_source)]
        parts.append(
            f"volumen {_num(e.volume_m3 * 1000, 3)} L "
            f"(antes {_num(c.volume_m3 * 1000, 3)} L, {before})"
        )
    if e.cg_m is not None:
        mm = ", ".join(_num(v * 1000, 0) for v in e.cg_m)
        parts.append(f"CG ({mm}) mm")
    text = f"Medido en taller el {when} por {user}: " + "; ".join(parts)
    if e.note.strip():
        text += f". {e.note.strip()}"
    return text


def _apply_to_row(row: ComponentRow, e: WorkshopEntry, note: str) -> None:
    if e.mass_kg is not None:
        row.mass_kg = e.mass_kg
        row.mass_source = Source.MEASURED.value
        row.mass_sigma_kg = e.mass_sigma_kg
    if e.volume_m3 is not None:
        row.volume_m3 = e.volume_m3
        row.volume_source = Source.MEASURED.value
        row.volume_sigma_m3 = e.volume_sigma_m3
    if e.cg_m is not None:
        if row.cb_x_m is not None and row.cb_y_m is not None and row.cb_z_m is not None:
            row.cb_x_m += e.cg_m[0] - row.cg_x_m
            row.cb_y_m += e.cg_m[1] - row.cg_y_m
            row.cb_z_m += e.cg_m[2] - row.cg_z_m
        row.cg_x_m, row.cg_y_m, row.cg_z_m = e.cg_m
        row.position_source = Source.MEASURED.value
        row.position_sigma_m = e.position_sigma_m
    row.notes = f"{row.notes.rstrip()}\n{note}".strip()


# --- endpoints ------------------------------------------------------------------------------


@router.get("/configurations/{config_id}/measurement-plan", response_model=MeasurementPlanOut)
def get_measurement_plan(
    config_id: int,
    session: SessionDep,
    environment_id: int | None = None,
    rho: Annotated[float | None, Query(gt=0, description="kg/m³")] = None,
    depth_m: DepthQuery = 0.0,
    max_steps: Annotated[int, Query(ge=1, le=40)] = 12,
) -> MeasurementPlanOut:
    """Qué medir y en qué orden, con la incertidumbre que queda tras cada medida."""
    config = _get_config(session, config_id)
    env = _environment(session, environment_id, rho, None)
    try:
        physics, _ = at_depth(to_physics_config(config), depth_m)
        plan = measurement_plan(physics, env, max_steps=max_steps)
    except InputError as exc:
        raise HTTPException(422, str(exc)) from exc
    steps: list[PlanStepOut] = []
    for s in plan.steps:
        row = config.components[s.component_index]
        c = physics.components[s.component_index]
        value = {"mass": c.mass_kg, "volume": c.volume_m3, "position": c.cg_m[2]}[s.variable.value]
        source = {"mass": c.mass_source, "volume": c.volume_source, "position": c.position_source}
        steps.append(
            PlanStepOut(
                component_id=row.id,
                name=s.name,
                variable=s.variable.value,  # type: ignore[arg-type]
                quantity=c.quantity,
                displacement_type=c.displacement_type.value,
                value=value,
                cg_m=c.cg_m,
                source=_source_label(source[s.variable.value]),
                net_buoyancy_share=s.net_buoyancy_share,
                pitch_share=s.pitch_share,
                sigma_before=s.sigma_before,
                sigma_after=s.sigma_after,
                net_sigma_after_kg=s.net_sigma_after_kg,
                pitch_sigma_after_deg=s.pitch_sigma_after_deg,
            )
        )
    return MeasurementPlanOut(
        samples=plan.samples,
        net_buoyancy_kg=_band(plan.net_buoyancy_kg),
        bow_up_deg=_band(plan.bow_up_deg) if plan.bow_up_deg else None,
        heel_starboard_deg=_band(plan.heel_starboard_deg) if plan.heel_starboard_deg else None,
        estimated_mass_fraction=plan.estimated_mass_fraction,
        measured_mass_fraction=plan.measured_mass_fraction,
        steps=steps,
    )


@router.post("/configurations/{config_id}/workshop/preview", response_model=WorkshopPreviewOut)
def preview_workshop(
    config_id: int,
    body: WorkshopIn,
    session: SessionDep,
    environment_id: int | None = None,
    rho: Annotated[float | None, Query(gt=0, description="kg/m³")] = None,
    depth_m: DepthQuery = 0.0,
) -> WorkshopPreviewOut:
    """El resultado y su incertidumbre con las medidas tecleadas, sin guardar nada."""
    config = _get_config(session, config_id)
    env = _environment(session, environment_id, rho, None)
    index_of = _indexes(config, body.entries)
    try:
        physics = to_physics_config(config)
        after = apply_entries(physics, index_of, body.entries)
        return WorkshopPreviewOut(
            before=_figures(physics, env, depth_m),
            after=_figures(after, env, depth_m),
            changes=_changes(config, physics, body.entries),
            samples=PLAN_SAMPLES,
        )
    except InputError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post(
    "/configurations/{config_id}/workshop",
    response_model=schemas.ConfigurationOut,
    status_code=201,
)
def apply_workshop(
    config_id: int, body: WorkshopApplyIn, session: SessionDep, user: UserDep
) -> schemas.ConfigurationOut:
    """Versión nueva (borrador derivado) con las medidas del taller como `medido`."""
    source = _get_config(session, config_id)
    index_of = _indexes(source, body.entries)
    try:  # que las medidas den una configuración válida antes de crear nada
        apply_entries(to_physics_config(source), index_of, body.entries)
    except InputError as exc:
        raise HTTPException(422, str(exc)) from exc
    child = derive_copy(session, source, body.name, body.notes, user)
    when = datetime.now(UTC).astimezone().strftime("%d/%m/%Y")
    log: list[dict[str, object]] = []
    for e in body.entries:
        row = child.components[index_of[e.component_id]]
        before = {"mass_kg": row.mass_kg, "volume_m3": row.volume_m3}
        _apply_to_row(row, e, _note(row, e, when, user))
        log.append(
            {
                "component": row.name,
                **({"mass_kg": [before["mass_kg"], e.mass_kg]} if e.mass_kg is not None else {}),
                **(
                    {"volume_m3": [before["volume_m3"], e.volume_m3]}
                    if e.volume_m3 is not None
                    else {}
                ),
                **({"cg_m": list(e.cg_m)} if e.cg_m is not None else {}),
            }
        )
    _audit(
        session,
        user,
        "configuration",
        child.id,
        "workshop",
        {"parent_id": source.id, "measurements": log},
        child.id,
    )
    _commit(session)
    session.refresh(child)
    return _config_out(child)
