"""Escenarios: comparador de configuraciones y solver de lastre, espuma y recolocaciones.

- `GET  /configurations/compare?ids=…`: resultados y diferencias componente a componente.
- `GET|PUT /rovs/{id}/solver-settings`: puntos de montaje, movibles y objetivo del ROV.
- `POST /configurations/{id}/ballast-solve`: alternativas (no cambia nada).
- `POST /configurations/{id}/scenarios`: crea un escenario (configuración derivada en
  borrador) con los cambios de una alternativa. La configuración de origen no se toca.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session

from rovlab.api import schemas
from rovlab.api.auth import get_session, require_editor, require_user
from rovlab.api.mapping import (
    apply_component_fields,
    component_to_dict,
    physics_to_fields,
    to_physics_config,
)
from rovlab.api.routes import (
    DepthQuery,
    _audit,  # pyright: ignore[reportPrivateUsage]
    _commit,  # pyright: ignore[reportPrivateUsage]
    _config_out,  # pyright: ignore[reportPrivateUsage]
    _environment,  # pyright: ignore[reportPrivateUsage]
    _get_config,  # pyright: ignore[reportPrivateUsage]
    _get_rov,  # pyright: ignore[reportPrivateUsage]
    derive_copy,
)
from rovlab.db.models import ComponentRow, Configuration
from rovlab.domain.compare import COMPARED_FIELDS, compare_configurations
from rovlab.physics import ENGINE_VERSION, Environment, InputError, RovConfiguration, compute
from rovlab.physics.ballast_solver import (
    LEAD_DENSITY,
    Addition,
    Minimize,
    MountKind,
    MountPoint,
    Movable,
    Move,
    Objective,
    SolverInput,
    apply_changes,
    check,
    solve,
)
from rovlab.physics.depth import at_depth
from rovlab.physics.hydrostatics import HydrostaticResult

router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_user)])
SessionDep = Annotated[Session, Depends(get_session)]
UserDep = Annotated[str, Depends(require_editor)]
Vec3 = tuple[float, float, float]

FOAM_DENSITY = 288.0
"""Espuma sintáctica R-3318 (la del 10inchRov); se cambia en cada punto."""
DEFAULT_DENSITY = {MountKind.BALLAST: LEAD_DENSITY, MountKind.FOAM: FOAM_DENSITY}
MAX_COMPARE = 4


# --- esquemas ------------------------------------------------------------------------------


class MountPointIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    kind: MountKind
    position_m: Vec3
    max_amount: float = Field(gt=0, description="kg de lastre o m³ de espuma")
    step: float = Field(gt=0, description="kg o m³ por incremento")
    density_kg_m3: float | None = Field(default=None, gt=0)
    """Si falta: plomo 11 340 kg/m³, espuma 288 kg/m³."""

    def to_physics(self) -> MountPoint:
        density = self.density_kg_m3 or DEFAULT_DENSITY[self.kind]
        return MountPoint(
            self.name, self.kind, self.position_m, self.max_amount, self.step, density
        )


class MovableIn(BaseModel):
    component_name: str = Field(min_length=1, max_length=200)
    """Por nombre: los ajustes son del ROV y valen para todas sus configuraciones."""
    min_shift_m: Vec3
    max_shift_m: Vec3
    step_m: float = Field(default=0.01, gt=0)


class ObjectiveIn(BaseModel):
    net_buoyancy_min_kg: float = 0.05
    net_buoyancy_max_kg: float = 0.3
    pitch_tolerance_deg: float = Field(default=1.0, gt=0, lt=45)
    roll_tolerance_deg: float = Field(default=1.0, gt=0, lt=45)
    bg_min_m: float = Field(default=0.0, ge=0)
    minimize: Minimize = Minimize.COMBINED

    @model_validator(mode="after")
    def _range(self) -> ObjectiveIn:
        if self.net_buoyancy_min_kg > self.net_buoyancy_max_kg:
            raise ValueError("El rango de flotabilidad está invertido")
        return self


class SolverSettings(BaseModel):
    points: list[MountPointIn] = Field(default_factory=list[MountPointIn], max_length=30)
    movables: list[MovableIn] = Field(default_factory=list[MovableIn], max_length=10)
    objective: ObjectiveIn = Field(default_factory=ObjectiveIn)
    alternatives: int = Field(default=5, ge=1, le=20)
    max_levers: int = Field(default=3, ge=1, le=4)

    @model_validator(mode="after")
    def _unique_names(self) -> SolverSettings:
        names = [p.name for p in self.points]
        if len(names) != len(set(names)):
            raise ValueError("Hay puntos de montaje con el mismo nombre")
        return self


class ResultSummaryOut(BaseModel):
    """Las cifras clave de un resultado (sin contribuciones)."""

    total_mass_kg: float
    displaced_volume_m3: float
    net_buoyancy_kg: float
    cg_m: Vec3
    cb_m: Vec3
    cb_minus_cg_m: Vec3
    effective_offset_m: Vec3 | None
    attitude: schemas.AttitudeOut | None
    righting_stiffness_nm_per_rad: float | None
    input_hash: str


class AdditionOut(BaseModel):
    point: MountPointIn
    amount: float
    mass_kg: float
    volume_m3: float


class MoveOut(BaseModel):
    component_id: int
    component_name: str
    shift_m: Vec3


class AlternativeOut(BaseModel):
    additions: list[AdditionOut]
    moves: list[MoveOut]
    result: ResultSummaryOut
    meets: bool
    violations: list[str]
    added_mass_kg: float
    changes: int


class SolveOut(BaseModel):
    engine_version: str
    environment: schemas.EnvironmentUsed
    base: ResultSummaryOut
    base_meets: bool
    base_violations: list[str]
    method: Literal["exhaustive", "optimization"]
    evaluated: int
    alternatives: list[AlternativeOut]


class AdditionIn(BaseModel):
    point: MountPointIn
    amount: float = Field(gt=0)


class MoveIn(BaseModel):
    component_id: int
    shift_m: Vec3


class ScenarioIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    notes: str = ""
    additions: list[AdditionIn] = Field(default_factory=list[AdditionIn])
    moves: list[MoveIn] = Field(default_factory=list[MoveIn])
    origin: Literal["solver", "3d"] = "solver"
    """De dónde salen los cambios: una propuesta del solver o piezas movidas a mano en el 3D."""


class CompareConfigOut(BaseModel):
    id: int
    name: str
    rov_id: int
    rov_code: str
    status: str
    result: ResultSummaryOut | None
    error: str | None


class ComponentDiffOut(BaseModel):
    key: str
    name: str
    status: Literal["same", "changed", "added", "removed"]
    changed_fields: list[str]
    components: list[schemas.ComponentOut | None]
    """Uno por configuración, en el orden de `configurations`."""


class CompareOut(BaseModel):
    environment: schemas.EnvironmentUsed
    configurations: list[CompareConfigOut]
    components: list[ComponentDiffOut]
    compared_fields: list[str]


# --- utilidades ----------------------------------------------------------------------------


def _summary(result: HydrostaticResult) -> ResultSummaryOut:
    att = result.attitude
    return ResultSummaryOut(
        total_mass_kg=result.total_mass_kg,
        displaced_volume_m3=result.displaced_volume_m3,
        net_buoyancy_kg=result.net_buoyancy_kg,
        cg_m=result.cg_m,
        cb_m=result.cb_m,
        cb_minus_cg_m=result.cb_minus_cg_m,
        effective_offset_m=result.effective_offset_m,
        attitude=None
        if att is None
        else schemas.AttitudeOut(
            bow_up_deg=att.bow_up_deg, heel_starboard_deg=att.heel_starboard_deg
        ),
        righting_stiffness_nm_per_rad=result.righting_stiffness_nm_per_rad,
        input_hash=result.input_hash,
    )


def _env_used(env: Environment) -> schemas.EnvironmentUsed:
    return schemas.EnvironmentUsed(
        name=env.name, water_density_kg_m3=env.water_density_kg_m3, gravity_m_s2=env.gravity_m_s2
    )


def _point_in(p: MountPoint) -> MountPointIn:
    return MountPointIn(
        name=p.name,
        kind=p.kind,
        position_m=p.position_m,
        max_amount=p.max_amount,
        step=p.step,
        density_kg_m3=p.density_kg_m3,
    )


def _solver_input(config: Configuration, settings: SolverSettings) -> SolverInput:
    movables: list[Movable] = []
    for m in settings.movables:
        index = next(
            (i for i, c in enumerate(config.components) if c.name == m.component_name), None
        )
        if index is None:
            raise HTTPException(
                422, f"«{m.component_name}» no está en esta configuración: no se puede mover"
            )
        movables.append(Movable(index, m.min_shift_m, m.max_shift_m, m.step_m))
    o = settings.objective
    return SolverInput(
        points=tuple(p.to_physics() for p in settings.points),
        movables=tuple(movables),
        objective=Objective(
            o.net_buoyancy_min_kg,
            o.net_buoyancy_max_kg,
            o.pitch_tolerance_deg,
            o.roll_tolerance_deg,
            o.bg_min_m,
            o.minimize,
        ),
        alternatives=settings.alternatives,
        max_levers=settings.max_levers,
    )


def _settings_of(raw: object) -> SolverSettings:
    if raw is None:
        return SolverSettings()
    try:
        return SolverSettings.model_validate(raw)
    except ValueError:
        return SolverSettings()  # ajustes guardados con un formato anterior: se empieza de cero


# --- comparador ----------------------------------------------------------------------------


@router.get("/configurations/compare", response_model=CompareOut)
def compare(
    session: SessionDep,
    ids: Annotated[list[int], Query(min_length=2, max_length=MAX_COMPARE)],
    environment_id: int | None = None,
    rho: Annotated[float | None, Query(gt=0)] = None,
    g: Annotated[float | None, Query(gt=0)] = None,
    depth_m: DepthQuery = 0.0,
) -> CompareOut:
    """Compara de 2 a 4 configuraciones; la primera es la referencia."""
    if len(set(ids)) != len(ids):
        raise HTTPException(422, "Hay configuraciones repetidas en la comparación")
    configs = [_get_config(session, i) for i in ids]
    env = _environment(session, environment_id, rho, g)
    return compare_out(
        [
            CompareMeta(id=c.id, name=c.name, rov_id=c.rov_id, rov_code=c.rov.code, status=c.status)
            for c in configs
        ],
        [to_physics_config(c) for c in configs],
        [[schemas.ComponentOut(**component_to_dict(r)) for r in c.components] for c in configs],
        env,
        depth_m=depth_m,
    )


class CompareMeta(BaseModel):
    id: int
    name: str
    rov_id: int
    rov_code: str
    status: str


def compare_out(
    metas: list[CompareMeta],
    physics: list[RovConfiguration],
    components: list[list[schemas.ComponentOut]],
    env: Environment,
    *,
    depth_m: float = 0.0,
) -> CompareOut:
    """Comparación a partir solo de entradas (lo usa también el informe)."""
    out_configs: list[CompareConfigOut] = []
    for meta, cfg in zip(metas, physics, strict=True):
        result: ResultSummaryOut | None = None
        error: str | None = None
        try:
            result = _summary(compute(at_depth(cfg, depth_m)[0], env))
        except InputError as exc:
            error = str(exc)
        out_configs.append(
            CompareConfigOut(
                id=meta.id,
                name=meta.name,
                rov_id=meta.rov_id,
                rov_code=meta.rov_code,
                status=str(meta.status),
                result=result,
                error=error,
            )
        )
    diffs = compare_configurations(physics)
    out_diffs = [
        ComponentDiffOut(
            key=d.key,
            name=d.name,
            status=d.status.value,
            changed_fields=list(d.changed_fields),
            components=[None if i is None else components[ci][i] for ci, i in enumerate(d.indexes)],
        )
        for d in diffs
    ]
    return CompareOut(
        environment=_env_used(env),
        configurations=out_configs,
        components=out_diffs,
        compared_fields=list(COMPARED_FIELDS),
    )


# --- ajustes del solver ----------------------------------------------------------------------


@router.get("/rovs/{rov_id}/solver-settings", response_model=SolverSettings)
def get_solver_settings(rov_id: int, session: SessionDep) -> SolverSettings:
    return _settings_of(_get_rov(session, rov_id).solver_settings)


@router.put("/rovs/{rov_id}/solver-settings", response_model=SolverSettings)
def put_solver_settings(
    rov_id: int, body: SolverSettings, session: SessionDep, user: UserDep
) -> SolverSettings:
    rov = _get_rov(session, rov_id)
    rov.solver_settings = body.model_dump(mode="json")
    _audit(
        session,
        user,
        "rov",
        rov.id,
        "solver-settings",
        {"points": len(body.points), "movables": len(body.movables)},
    )
    _commit(session)
    return body


# --- resolver y crear escenarios ---------------------------------------------------------------


@router.post("/configurations/{config_id}/ballast-solve", response_model=SolveOut)
def ballast_solve(
    config_id: int,
    body: SolverSettings,
    session: SessionDep,
    environment_id: int | None = None,
    rho: Annotated[float | None, Query(gt=0)] = None,
    g: Annotated[float | None, Query(gt=0)] = None,
    depth_m: DepthQuery = 0.0,
) -> SolveOut:
    """Busca alternativas para llegar al objetivo (a `depth_m`, con las espumas comprimidas).
    No guarda nada."""
    config = _get_config(session, config_id)
    env = _environment(session, environment_id, rho, g)
    try:
        physics, _ = at_depth(to_physics_config(config), depth_m)
        inp = _solver_input(config, body)
        result = solve(physics, env, inp)
    except InputError as exc:
        raise HTTPException(422, str(exc)) from exc
    alternatives = [
        AlternativeOut(
            additions=[_addition_out(a) for a in alt.additions],
            moves=[_move_out(config, m) for m in alt.moves],
            result=_summary(alt.result),
            meets=alt.meets,
            violations=list(alt.violations),
            added_mass_kg=alt.added_mass_kg,
            changes=alt.changes,
        )
        for alt in result.alternatives
    ]
    return SolveOut(
        engine_version=ENGINE_VERSION,
        environment=_env_used(env),
        base=_summary(result.base),
        base_meets=result.base_meets,
        base_violations=check(result.base, inp.objective),
        method="exhaustive" if result.method == "exhaustive" else "optimization",
        evaluated=result.evaluated,
        alternatives=alternatives,
    )


def _addition_out(a: Addition) -> AdditionOut:
    return AdditionOut(
        point=_point_in(a.point), amount=a.amount, mass_kg=a.mass_kg, volume_m3=a.volume_m3
    )


def _move_out(config: Configuration, m: Move) -> MoveOut:
    row = config.components[m.movable.component_index]
    return MoveOut(component_id=row.id, component_name=row.name, shift_m=m.shift_m)


@router.post(
    "/configurations/{config_id}/scenarios",
    response_model=schemas.ConfigurationOut,
    status_code=201,
)
def create_scenario(
    config_id: int, body: ScenarioIn, session: SessionDep, user: UserDep
) -> schemas.ConfigurationOut:
    """Escenario nuevo (borrador derivado) con lastre o espuma añadidos y piezas movidas."""
    if not body.additions and not body.moves:
        raise HTTPException(422, "El escenario no tiene cambios")
    source = _get_config(session, config_id)
    physics = to_physics_config(source)
    index_of = {row.id: i for i, row in enumerate(source.components)}
    moves: list[Move] = []
    for m in body.moves:
        if m.component_id not in index_of:
            raise HTTPException(422, "Un componente movido no es de esta configuración")
        i = index_of[m.component_id]
        lo = tuple(min(0.0, s) for s in m.shift_m)
        hi = tuple(max(0.0, s) for s in m.shift_m)
        movable = Movable(i, (lo[0], lo[1], lo[2]), (hi[0], hi[1], hi[2]), 0.001)
        moves.append(Move(movable, source.components[i].name, m.shift_m))
    try:
        additions = [_addition(a) for a in body.additions]
    except InputError as exc:
        raise HTTPException(422, str(exc)) from exc
    modified = apply_changes(physics, additions, moves)

    child = derive_copy(session, source, body.name, body.notes, user)
    _apply_to_rows(child, physics, modified, moves, body.origin)
    _commit(session, flush_only=True)
    _audit(
        session,
        user,
        "configuration",
        child.id,
        "scenario",
        {
            "parent_id": source.id,
            "additions": [
                {"point": a.point.name, "kind": a.point.kind.value, "amount": a.amount}
                for a in additions
            ],
            "moves": [{"component": m.name, "shift_m": list(m.shift_m)} for m in moves],
            "origin": body.origin,
        },
        child.id,
    )
    _commit(session)
    session.refresh(child)
    return _config_out(child)


def _addition(a: AdditionIn) -> Addition:
    point = a.point.to_physics()
    if a.amount > point.max_amount + 1e-9:
        raise InputError(f"Punto «{point.name}»: la cantidad supera el máximo")
    mass, vol = point.mass_volume(a.amount)
    return Addition(point, a.amount, mass, vol)


def _apply_to_rows(
    child: Configuration,
    before: RovConfiguration,
    after: RovConfiguration,
    moves: list[Move],
    origin: str = "solver",
) -> None:
    """Lleva a las filas del escenario lo que `apply_changes` hizo en el modelo físico."""
    rows = child.components  # misma longitud y orden que `before`
    for m in moves:
        i = m.movable.component_index
        c = after.components[i]
        mm = ", ".join(f"{s * 1000:+.0f}" for s in m.shift_m)
        apply_component_fields(rows[i], {"cg_m": c.cg_m, "cb_m": c.cb_m})
        by = "en el visor 3D" if origin == "3d" else "por el solver"
        note = f"Movido ({mm}) mm {by}."
        rows[i].notes = f"{rows[i].notes} {note}".strip()
    next_order = max((r.sort_order for r in rows), default=-1) + 1
    for k, c in enumerate(after.components[len(before.components) :]):
        row = ComponentRow(sort_order=next_order + k)
        fields = physics_to_fields(c, notes="Propuesto por el solver: confirmar al montarlo.")
        apply_component_fields(row, fields.model_dump())
        child.components.append(row)
