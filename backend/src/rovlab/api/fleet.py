"""Comparar ROV (incremento 16): todos los ROV lado a lado, para ver cuál necesita más trabajo.

Para cada ROV se toma una configuración (la elegida en `pick` o, si no, la que se modificó más
recientemente entre las que tienen componentes) y se calcula su balance, su incertidumbre
(Monte Carlo con pocas muestras: lo justo para saber si la flotabilidad es concluyente), si
cumple el objetivo del solver del ROV (o el objetivo por defecto), cuánta masa es estimada, si
el modelo está validado con ensayos y cuántas preguntas para el técnico tiene abiertas. Con
eso sale una lista de «qué falta» y un estado:

- `fix` (corregir): volcaría o no cumple el objetivo de flotabilidad, cabeceo, escora o BG;
- `measure` (medir): cumple, pero los datos no bastan (no concluyente, mucha masa estimada o
  sin validar con ensayos);
- `ready` (listo): cumple y los datos lo respaldan;
- `empty` (sin datos): ninguna configuración con componentes.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from rovlab.api import schemas
from rovlab.api.auth import get_session, require_user
from rovlab.api.field_tests import rov_test_sessions
from rovlab.api.mapping import to_physics_config
from rovlab.api.routes import DepthQuery, _environment
from rovlab.api.scenarios import ObjectiveIn, SolverSettings
from rovlab.db.models import Configuration, Question, QuestionStatus, Rov
from rovlab.domain.quality import ESTIMATED_FRACTION_LIMIT
from rovlab.physics import ENGINE_VERSION, InputError
from rovlab.physics.depth import at_depth
from rovlab.physics.hydrostatics import compute
from rovlab.physics.model import RovConfiguration, Source
from rovlab.physics.uncertainty import propagate

router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_user)])
SessionDep = Annotated[Session, Depends(get_session)]

FLEET_SAMPLES = 2000
"""Muestras del Monte Carlo de cada ROV: unos 0,04 s con el 10inchRov."""

Status = Literal["fix", "measure", "ready", "empty"]
Severity = Literal["critical", "warning", "info"]
Action = Literal["configuration", "solver", "measure", "test", "questions", "import"]
_WEIGHT = {"critical": 100, "warning": 10, "info": 1}
_STATUS_ORDER = {"fix": 0, "measure": 1, "empty": 2, "ready": 3}


class ConfigurationChoice(BaseModel):
    id: int
    name: str
    status: str
    updated_at: datetime
    components: int


class FleetIssue(BaseModel):
    code: str
    severity: Severity
    text: str
    action: Action
    """Dónde se arregla: la configuración, el solver, medir en taller, un ensayo, las
    preguntas o importar componentes."""


class FleetFigures(BaseModel):
    total_mass_kg: float
    net_buoyancy_kg: float
    net_buoyancy_2sigma_kg: float
    buoyancy_inconclusive: bool
    attitude: schemas.AttitudeOut | None
    bow_up_2sigma_deg: float | None
    heel_2sigma_deg: float | None
    bg_m: float
    estimated_mass_fraction: float


class FleetRow(BaseModel):
    rov_id: int
    code: str
    name: str
    rov_type: str
    configurations: list[ConfigurationChoice]
    configuration: ConfigurationChoice | None
    picked: bool
    """La configuración es la elegida (si no, la última modificada con componentes)."""
    objective: ObjectiveIn
    objective_from_solver: bool
    figures: FleetFigures | None
    meets_objective: bool | None
    tests: int
    validated: bool
    validated_configurations: int
    open_questions: int
    status: Status
    issues: list[FleetIssue]
    score: int
    """Peso de lo que falta: más alto, más trabajo. Ordena las filas dentro de cada estado."""


class FleetOut(BaseModel):
    engine_version: str
    environment: schemas.EnvironmentUsed
    depth_m: float
    samples: int
    rows: list[FleetRow]


def _choice(c: Configuration) -> ConfigurationChoice:
    return ConfigurationChoice(
        id=c.id,
        name=c.name,
        status=str(c.status),
        updated_at=c.updated_at,
        components=sum(1 for row in c.components if row.installed),
    )


def _objective(rov: Rov) -> tuple[ObjectiveIn, bool]:
    if rov.solver_settings:
        try:
            return SolverSettings.model_validate(rov.solver_settings).objective, True
        except ValidationError:
            pass
    return ObjectiveIn(), False


def _estimated_mass(config: RovConfiguration) -> float:
    installed = [c for c in config.components if c.installed]
    total = sum(c.mass_kg * c.quantity for c in installed)
    estimated = sum(c.mass_kg * c.quantity for c in installed if c.mass_source is Source.ESTIMATED)
    return estimated / total if total > 0 else 0.0


def _kg(v: float) -> str:
    return f"{v:+.3f}".replace(".", ",").replace("-", "−") + " kg"


def _deg(v: float) -> str:
    return f"{abs(v):.1f}".replace(".", ",") + "°"


def _balance_issues(f: FleetFigures, o: ObjectiveIn) -> list[FleetIssue]:
    out: list[FleetIssue] = []
    if f.attitude is None:
        out.append(
            FleetIssue(
                code="unstable",
                severity="critical",
                text="Volcaría: el CB queda por debajo del CG",
                action="solver",
            )
        )
    net = f.net_buoyancy_kg
    target = f"objetivo {_kg(o.net_buoyancy_min_kg)} a {_kg(o.net_buoyancy_max_kg)}"
    if net > o.net_buoyancy_max_kg:
        text = f"Flota demasiado: {_kg(net)} ({target})"
        out.append(FleetIssue(code="net_high", severity="warning", text=text, action="solver"))
    elif net < o.net_buoyancy_min_kg:
        text = (
            f"Se hunde: {_kg(net)} ({target})" if net < 0 else f"Flota poco: {_kg(net)} ({target})"
        )
        out.append(FleetIssue(code="net_low", severity="warning", text=text, action="solver"))
    if f.attitude is not None:
        pitch = f.attitude.bow_up_deg
        heel = f.attitude.heel_starboard_deg
        if abs(pitch) > o.pitch_tolerance_deg:
            what = "Popa caída" if pitch > 0 else "Proa caída"
            text = f"{what} {_deg(pitch)} (tolerancia {_deg(o.pitch_tolerance_deg)})"
            out.append(FleetIssue(code="pitch", severity="warning", text=text, action="solver"))
        if abs(heel) > o.roll_tolerance_deg:
            side = "estribor" if heel > 0 else "babor"
            text = f"Escora a {side} {_deg(heel)} (tolerancia {_deg(o.roll_tolerance_deg)})"
            out.append(FleetIssue(code="heel", severity="warning", text=text, action="solver"))
    if f.bg_m < o.bg_min_m:
        bg = f"{f.bg_m * 1000:.1f}".replace(".", ",")
        bg_min = f"{o.bg_min_m * 1000:.0f}"
        text = f"BG de {bg} mm, por debajo del mínimo de {bg_min} mm"
        out.append(FleetIssue(code="bg", severity="warning", text=text, action="solver"))
    return out


def _data_issues(
    f: FleetFigures, tests: int, validated: bool, validated_configs: int, questions: int
) -> list[FleetIssue]:
    out: list[FleetIssue] = []
    if f.buoyancy_inconclusive:
        band = f"{f.net_buoyancy_2sigma_kg:.3f}".replace(".", ",")
        text = f"Flotabilidad no concluyente (± {band} kg): no se sabe si flota o se hunde"
        out.append(FleetIssue(code="inconclusive", severity="warning", text=text, action="measure"))
    if f.estimated_mass_fraction > ESTIMATED_FRACTION_LIMIT:
        text = f"El {f.estimated_mass_fraction:.0%} de la masa es estimada".replace("%", " %")
        out.append(FleetIssue(code="estimated", severity="info", text=text, action="measure"))
    if tests == 0:
        out.append(
            FleetIssue(
                code="no_tests",
                severity="info",
                text="Sin ensayos: el modelo no se ha comparado con el ROV real",
                action="test",
            )
        )
    elif not validated:
        text = (
            f"Modelo sin validar: coincide con los ensayos en {validated_configs} "
            "configuración de las 2 necesarias"
            if validated_configs == 1
            else f"Modelo sin validar: {tests} ensayo{'s' if tests > 1 else ''} fuera de tolerancia"
        )
        out.append(FleetIssue(code="not_validated", severity="info", text=text, action="test"))
    if questions:
        text = f"{questions} pregunta{'s' if questions > 1 else ''} para el técnico sin contestar"
        out.append(FleetIssue(code="questions", severity="info", text=text, action="questions"))
    return out


@router.get("/rovs/overview", response_model=FleetOut)
def fleet_overview(
    session: SessionDep,
    environment_id: int | None = None,
    rho: Annotated[float | None, Query(gt=0, description="kg/m³")] = None,
    g: Annotated[float | None, Query(gt=0, description="m/s²")] = None,
    depth_m: DepthQuery = 0.0,
    pick: Annotated[list[int] | None, Query(description="configuraciones elegidas")] = None,
    samples: Annotated[int, Query(ge=100, le=20_000)] = FLEET_SAMPLES,
) -> FleetOut:
    """Todos los ROV con su balance, la calidad de sus datos y lo que les falta, de más
    trabajo a menos."""
    env = _environment(session, environment_id, rho, g)
    picks = set(pick or [])
    open_by_rov = dict(
        session.execute(
            select(Question.rov_id, func.count(Question.id))
            .where(Question.rov_id.is_not(None), Question.status == QuestionStatus.OPEN)
            .group_by(Question.rov_id)
        ).all()
    )
    rows: list[FleetRow] = []
    for rov in session.scalars(select(Rov).order_by(Rov.code)):
        choices = {c.id: _choice(c) for c in rov.configurations}
        picked = next((c for c in rov.configurations if c.id in picks), None)
        with_components = [c for c in rov.configurations if choices[c.id].components > 0]
        chosen = picked or max(with_components, key=lambda c: (c.updated_at, c.id), default=None)
        objective, from_solver = _objective(rov)
        tests = rov_test_sessions(rov.id, session)
        questions = int(open_by_rov.get(rov.id, 0))
        figures: FleetFigures | None = None
        issues: list[FleetIssue] = []
        if chosen is None or choices[chosen.id].components == 0:
            issues.append(
                FleetIssue(
                    code="empty",
                    severity="critical",
                    text="Sin componentes: importa el CSV, el Excel o el STEP",
                    action="import",
                )
            )
        else:
            try:
                physics, _ = at_depth(to_physics_config(chosen), depth_m)
                r = compute(physics, env)
                u = propagate(physics, env, samples=samples)
            except InputError as exc:
                issues.append(
                    FleetIssue(
                        code="error", severity="critical", text=str(exc), action="configuration"
                    )
                )
            else:
                att = r.attitude
                figures = FleetFigures(
                    total_mass_kg=r.total_mass_kg,
                    net_buoyancy_kg=r.net_buoyancy_kg,
                    net_buoyancy_2sigma_kg=2 * u.net_buoyancy_kg.sigma,
                    buoyancy_inconclusive=u.buoyancy_inconclusive,
                    attitude=None
                    if att is None
                    else schemas.AttitudeOut(
                        bow_up_deg=att.bow_up_deg, heel_starboard_deg=att.heel_starboard_deg
                    ),
                    bow_up_2sigma_deg=None if u.bow_up_deg is None else 2 * u.bow_up_deg.sigma,
                    heel_2sigma_deg=None
                    if u.heel_starboard_deg is None
                    else 2 * u.heel_starboard_deg.sigma,
                    bg_m=r.bg_m,
                    estimated_mass_fraction=_estimated_mass(physics),
                )
                issues += _balance_issues(figures, objective)
                issues += _data_issues(
                    figures,
                    len(tests.sessions),
                    tests.validated,
                    tests.validated_configurations,
                    questions,
                )
        balance = [i for i in issues if i.action == "solver"]
        status: Status
        if figures is None:
            status = "empty"
        elif balance:
            status = "fix"
        elif any(
            i.code in ("inconclusive", "estimated", "no_tests", "not_validated") for i in issues
        ):
            status = "measure"
        else:
            status = "ready"
        rows.append(
            FleetRow(
                rov_id=rov.id,
                code=rov.code,
                name=rov.name,
                rov_type=rov.rov_type,
                configurations=list(choices.values()),
                configuration=choices[chosen.id] if chosen else None,
                picked=picked is not None,
                objective=objective,
                objective_from_solver=from_solver,
                figures=figures,
                meets_objective=None if figures is None else not balance,
                tests=len(tests.sessions),
                validated=tests.validated,
                validated_configurations=tests.validated_configurations,
                open_questions=questions,
                status=status,
                issues=sorted(issues, key=lambda i: -_WEIGHT[i.severity]),
                score=sum(_WEIGHT[i.severity] for i in issues),
            )
        )
    rows.sort(key=lambda row: (_STATUS_ORDER[row.status], -row.score, row.code))
    return FleetOut(
        engine_version=ENGINE_VERSION,
        environment=schemas.EnvironmentUsed(
            name=env.name,
            water_density_kg_m3=env.water_density_kg_m3,
            gravity_m_s2=env.gravity_m_s2,
        ),
        depth_m=depth_m,
        samples=samples,
        rows=rows,
    )
