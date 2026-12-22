"""Informes reproducibles (incremento 4).

Un informe guarda una copia completa de sus **entradas** (configuración con todos sus
componentes, agua, mediciones, tolerancias…) y de los **resultados** que dio el motor. La
página del informe se dibuja solo con esa copia, así que siempre muestra lo mismo aunque se
borre o cambie lo demás. «Comprobar» recalcula los resultados con el motor actual a partir de
las entradas guardadas y dice si salen los mismos números (spec §6, incremento 4).

- `POST /configurations/{id}/reports`, `POST /test-sessions/{id}/reports`,
  `POST /reports/comparison`: generan el informe y congelan las configuraciones que usan.
- `GET /rovs/{id}/reports`, `GET /reports/{id}`, `POST /reports/{id}/verify`,
  `GET /reports/{id}/files/{sha256}` (fotos del ensayo), `DELETE /reports/{id}` (admin).
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from rovlab.api import schemas
from rovlab.api.auth import get_session, require_admin, require_editor, require_user
from rovlab.api.field_tests import (
    DEFAULT_TOL_NET_KG,
    DEFAULT_TOL_PITCH_DEG,
    AnalysisOut,
    TestSessionOut,
    _get_session,  # pyright: ignore[reportPrivateUsage]
    _session_out,  # pyright: ignore[reportPrivateUsage]
    analysis_out,
    attachment_store,
    file_response,
)
from rovlab.api.mapping import (
    apply_component_fields,
    apply_load_fields,
    compute_out,
    configuration_content_hash,
    to_physics_component,
    to_physics_load,
    uncertainty_out,
)
from rovlab.api.routes import (
    _audit,  # pyright: ignore[reportPrivateUsage]
    _commit,  # pyright: ignore[reportPrivateUsage]
    _config_out,  # pyright: ignore[reportPrivateUsage]
    _environment,  # pyright: ignore[reportPrivateUsage]
    _get_config,  # pyright: ignore[reportPrivateUsage]
    _get_rov,  # pyright: ignore[reportPrivateUsage]
    freeze,
)
from rovlab.api.scenarios import MAX_COMPARE, CompareMeta, CompareOut, compare_out
from rovlab.api.surface import ShapeLoader, SurfaceOut, compute_surface, shape_loader
from rovlab.db.attachments import unreferenced
from rovlab.db.models import ComponentRow, Configuration, ExternalLoadRow, Report, Rov, User
from rovlab.physics import (
    ENGINE_VERSION,
    STANDARD_GRAVITY,
    Environment,
    InputError,
    RovConfiguration,
)
from rovlab.physics.depth import at_depth
from rovlab.physics.uncertainty import DEFAULT_SAMPLES, DEFAULT_SEED, propagate

router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_user)])
SessionDep = Annotated[Session, Depends(get_session)]
UserDep = Annotated[str, Depends(require_editor)]
AdminDep = Annotated[User, Depends(require_admin)]

ReportKind = Literal["configuration", "test_session", "comparison"]

HYPOTHESES = (
    "Hidrostática estática: ROV totalmente sumergido y en reposo, en agua quieta de "
    "densidad uniforme.",
    "Cuerpo rígido, sin superficies libres internas (aire atrapado que se mueve, líquidos): "
    "el centro de carena (CB) es fijo en el marco del ROV.",
    "Sin fuerzas externas salvo las cargas declaradas (cabo, sumidero…).",
    "Sin compresión de la espuma con la profundidad, sin dinámica, propulsores ni arrastre.",
    "Ejes del ROV: X hacia proa, Y hacia babor, Z hacia arriba; unidades SI.",
    "Incertidumbre por Monte Carlo con las σ propias de cada dato o, si no tiene, la σ por "
    "defecto de su fuente (spec §2.9); bandas de ± 2σ.",
)
SURFACE_HYPOTHESIS = (
    "Flotando en superficie: forma de cada componente en celdas del STEP, escalada a su "
    "volumen y centrada en su CB; los componentes sin forma cuentan como cubos del mismo "
    "volumen. Agua quieta, sin olas ni viento (spec §2.11)."
)

FLOAT_REL_TOL = 1e-9
FLOAT_ABS_TOL = 1e-12
MAX_DIFFERENCES_SHOWN = 20


def depth_hypothesis(depth_m: float) -> str:
    depth = f"{depth_m:g}".replace(".", ",")
    return (
        f"Calculado a {depth} m de profundidad: el volumen de los componentes con curva de "
        "compresión se reduce según su curva, sin mover su centro; el resto, como en "
        "superficie. La flotación en superficie se calcula sin compresión (spec §2.12)."
    )


# --- contenido del informe -----------------------------------------------------------------------


class RovInfo(BaseModel):
    id: int
    code: str
    name: str
    rov_type: str
    frame_origin_description: str


class ConfigurationSection(BaseModel):
    """Entradas (configuración, agua, BG mínimo, Monte Carlo) y resultados."""

    configuration: schemas.ConfigurationOut
    environment: schemas.EnvironmentUsed
    bg_min_m: float | None = None
    depth_m: float = 0.0
    """Profundidad de cálculo (compresión); 0 en los informes anteriores al incremento 6."""
    samples: int = DEFAULT_SAMPLES
    seed: int = DEFAULT_SEED
    result: schemas.ResultOut | None = None
    uncertainty: schemas.UncertaintyOut | None = None
    error: str | None = None
    surface_requested: bool = False
    """Incluye la flotación en superficie (la configuración tenía formas)."""
    surface: SurfaceOut | None = None
    surface_error: str | None = None


class TestSessionSection(BaseModel):
    """Ensayo con sus mediciones y adjuntos; el modelo con el agua del ensayo y el análisis."""

    session: TestSessionOut
    tolerance_net_buoyancy_kg: float
    tolerance_pitch_deg: float
    model: ConfigurationSection
    analysis: AnalysisOut | None = None
    analysis_error: str | None = None


class ComparisonSection(BaseModel):
    environment: schemas.EnvironmentUsed
    configurations: list[schemas.ConfigurationOut]
    comparison: CompareOut | None = None


class ReportContent(BaseModel):
    kind: ReportKind
    title: str
    notes: str = ""
    rov: RovInfo
    generated_at: datetime
    generated_by: str
    engine_version: str
    hypotheses: list[str]
    configuration: ConfigurationSection | None = None
    test_session: TestSessionSection | None = None
    comparison: ComparisonSection | None = None


class ReportSummary(BaseModel):
    id: int
    kind: ReportKind
    title: str
    notes: str
    rov_id: int
    configuration_id: int | None
    test_session_id: int | None
    subject: str
    """Configuración, ensayo o configuraciones comparadas (nombres en el momento del informe)."""
    engine_version: str
    content_sha256: str
    created_by: str
    created_at: datetime


class ReportOut(ReportSummary):
    content: ReportContent


class Difference(BaseModel):
    path: str
    stored: Any
    recomputed: Any


class VerifyOut(BaseModel):
    identical: bool
    """Los resultados recalculados con el motor actual coinciden con los guardados."""
    content_intact: bool
    """La huella del contenido guardado sigue coincidiendo (nadie lo ha modificado)."""
    engine_version_stored: str
    engine_version_now: str
    differences: list[Difference]
    difference_count: int
    sources: list[str]
    """Qué ha pasado desde entonces con las configuraciones de las que salió."""


class ReportIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    notes: str = ""


class ConfigurationReportIn(ReportIn):
    environment_id: int | None = None
    rho: float | None = Field(default=None, gt=0)
    g: float | None = Field(default=None, gt=0)
    bg_min_mm: float | None = Field(default=None, ge=0)
    depth_m: float = Field(default=0.0, ge=0, le=11_000)


class TestSessionReportIn(ReportIn):
    tol_net_kg: float = Field(default=DEFAULT_TOL_NET_KG, gt=0)
    tol_pitch_deg: float = Field(default=DEFAULT_TOL_PITCH_DEG, gt=0)


class ComparisonReportIn(ReportIn):
    configuration_ids: list[int] = Field(min_length=2, max_length=MAX_COMPARE)
    environment_id: int | None = None
    rho: float | None = Field(default=None, gt=0)
    g: float | None = Field(default=None, gt=0)


# --- cálculo a partir de las entradas guardadas ----------------------------------------------


def physics_of(snapshot: schemas.ConfigurationOut) -> RovConfiguration:
    """El mismo camino que `to_physics_config`, pero desde la copia guardada."""
    components: list[ComponentRow] = []
    for c in snapshot.components:
        row = ComponentRow()
        apply_component_fields(row, c.model_dump())
        components.append(row)
    loads: list[ExternalLoadRow] = []
    for x in snapshot.external_loads:
        load = ExternalLoadRow()
        apply_load_fields(load, x.model_dump())
        loads.append(load)
    return RovConfiguration(
        components=tuple(to_physics_component(r) for r in components),
        external_loads=tuple(to_physics_load(r) for r in loads),
        name=snapshot.name,
    )


def _env(used: schemas.EnvironmentUsed) -> Environment:
    return Environment(
        water_density_kg_m3=used.water_density_kg_m3,
        gravity_m_s2=used.gravity_m_s2,
        name=used.name,
    )


def _env_used(env: Environment) -> schemas.EnvironmentUsed:
    return schemas.EnvironmentUsed(
        name=env.name, water_density_kg_m3=env.water_density_kg_m3, gravity_m_s2=env.gravity_m_s2
    )


def _compute_configuration(
    s: ConfigurationSection, load: ShapeLoader | None = None
) -> ConfigurationSection:
    physics = physics_of(s.configuration)
    env = _env(s.environment)
    component_ids: list[int | None] = [c.id for c in s.configuration.components]
    out = s.model_copy(
        update={
            "result": None,
            "uncertainty": None,
            "error": None,
            "surface": None,
            "surface_error": None,
        }
    )
    try:
        out.result = compute_out(
            physics,
            env,
            bg_min_m=s.bg_min_m,
            component_ids=component_ids,
            load_ids=[x.id for x in s.configuration.external_loads],
            depth_m=s.depth_m,
        )
        deep, _ = at_depth(physics, s.depth_m)
        u = propagate(deep, env, samples=s.samples, seed=s.seed)
        out.uncertainty = uncertainty_out(u, physics, component_ids)
    except InputError as exc:
        out.error = str(exc)
        return out
    if s.surface_requested:
        if load is None:
            out.surface_error = "Este servidor no tiene carpeta de adjuntos: faltan las formas"
        else:
            try:
                out.surface = compute_surface(
                    physics,
                    env,
                    [c.shape_sha256 for c in s.configuration.components],
                    component_ids,
                    load,
                )
            except InputError as exc:
                out.surface_error = str(exc)
    return out


def _compute_test_session(
    s: TestSessionSection, load: ShapeLoader | None = None
) -> TestSessionSection:
    model = _compute_configuration(s.model, load)
    out = s.model_copy(update={"model": model, "analysis": None, "analysis_error": None})
    measurements = s.session.measurements
    if not measurements:
        out.analysis_error = "El ensayo no tenía mediciones"
        return out
    try:
        out.analysis = analysis_out(
            physics_of(s.model.configuration),
            _env(s.model.environment),
            [m.data for m in measurements],
            [m.id for m in measurements],
            [c.id for c in s.model.configuration.components],
            s.tolerance_net_buoyancy_kg,
            s.tolerance_pitch_deg,
        )
    except InputError as exc:
        out.analysis_error = str(exc)
    return out


def _compute_comparison(s: ComparisonSection) -> ComparisonSection:
    configs = s.configurations
    return s.model_copy(
        update={
            "comparison": compare_out(
                [
                    CompareMeta(
                        id=c.id, name=c.name, rov_id=c.rov_id, rov_code=c.rov_code, status=c.status
                    )
                    for c in configs
                ],
                [physics_of(c) for c in configs],
                [c.components for c in configs],
                _env(s.environment),
            )
        }
    )


def compute_content(content: ReportContent, load: ShapeLoader | None = None) -> ReportContent:
    """Recalcula todos los resultados del informe a partir de sus entradas. `load` lee las
    formas de los componentes (flotación en superficie)."""
    return content.model_copy(
        update={
            "engine_version": ENGINE_VERSION,
            "configuration": None
            if content.configuration is None
            else _compute_configuration(content.configuration, load),
            "test_session": None
            if content.test_session is None
            else _compute_test_session(content.test_session, load),
            "comparison": None
            if content.comparison is None
            else _compute_comparison(content.comparison),
        }
    )


def content_json(content: ReportContent) -> dict[str, Any]:
    return content.model_dump(mode="json")


def sha256_of(data: dict[str, Any]) -> str:
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _is_empty(value: Any) -> bool:
    return value is None or value is False or value == 0 or value == [] or value == {}


def differences(stored: Any, recomputed: Any, path: str = "") -> list[Difference]:
    """Diferencias hoja a hoja. Los números se comparan con tolerancia relativa de 1e-9 (ruido
    de coma flotante); las versiones del motor no cuentan (se informa de ellas aparte)."""
    if isinstance(stored, dict) and isinstance(recomputed, dict):
        a: dict[str, Any] = stored  # pyright: ignore[reportUnknownVariableType]
        b: dict[str, Any] = recomputed  # pyright: ignore[reportUnknownVariableType]
        out: list[Difference] = []
        for key in sorted(set(a) | set(b)):
            if key == "engine_version":
                continue
            sub = f"{path}.{key}" if path else key
            if key not in a and _is_empty(b[key]):
                continue  # campo añadido después del informe, sin valor: no cambia nada
            if key not in a or key not in b:
                out.append(Difference(path=sub, stored=a.get(key), recomputed=b.get(key)))
            else:
                out.extend(differences(a[key], b[key], sub))
        return out
    if isinstance(stored, list) and isinstance(recomputed, list):
        la: list[Any] = stored  # pyright: ignore[reportUnknownVariableType]
        lb: list[Any] = recomputed  # pyright: ignore[reportUnknownVariableType]
        if len(la) != len(lb):
            return [Difference(path=f"{path} (longitud)", stored=len(la), recomputed=len(lb))]
        out = []
        for i, (x, y) in enumerate(zip(la, lb, strict=True)):
            out.extend(differences(x, y, f"{path}[{i}]"))
        return out
    numeric = (int, float)
    if (
        isinstance(stored, numeric)
        and isinstance(recomputed, numeric)
        and not isinstance(stored, bool)
        and not isinstance(recomputed, bool)
    ):
        if math.isclose(stored, recomputed, rel_tol=FLOAT_REL_TOL, abs_tol=FLOAT_ABS_TOL):
            return []
    elif stored == recomputed:
        return []
    return [Difference(path=path, stored=stored, recomputed=recomputed)]


# --- utilidades -----------------------------------------------------------------------------------


def _rov_info(rov: Rov) -> RovInfo:
    return RovInfo(
        id=rov.id,
        code=rov.code,
        name=rov.name,
        rov_type=rov.rov_type,
        frame_origin_description=rov.frame_origin_description,
    )


def _subject(c: ReportContent) -> str:
    if c.configuration is not None:
        return c.configuration.configuration.name
    if c.test_session is not None:
        s = c.test_session.session
        return f"{s.name} · {s.configuration_name}"
    if c.comparison is not None:
        return " · ".join(x.name for x in c.comparison.configurations)
    return ""


def _content(row: Report) -> ReportContent:
    return ReportContent.model_validate(row.content)


def _summary(row: Report, content: ReportContent | None = None) -> ReportSummary:
    c = content or _content(row)
    return ReportSummary(
        id=row.id,
        kind=c.kind,
        title=row.title,
        notes=row.notes,
        rov_id=row.rov_id,
        configuration_id=row.configuration_id,
        test_session_id=row.test_session_id,
        subject=_subject(c),
        engine_version=row.engine_version,
        content_sha256=row.content_sha256,
        created_by=row.created_by,
        created_at=row.created_at,
    )


def _get_report(session: Session, report_id: int) -> Report:
    row = session.get(Report, report_id)
    if row is None:
        raise HTTPException(404, "El informe no existe")
    return row


def _snapshot(session: Session, config: Configuration) -> schemas.ConfigurationOut:
    session.flush()
    session.refresh(config)
    return _config_out(config)


def _save(
    session: Session,
    user: str,
    rov: Rov,
    content: ReportContent,
    *,
    configuration_id: int | None = None,
    test_session_id: int | None = None,
    attachments: list[str] | None = None,
    load: ShapeLoader | None = None,
) -> ReportOut:
    computed = compute_content(content, load)
    data = content_json(computed)
    row = Report(
        rov_id=rov.id,
        kind=computed.kind,
        title=computed.title,
        notes=computed.notes,
        configuration_id=configuration_id,
        test_session_id=test_session_id,
        engine_version=ENGINE_VERSION,
        content_sha256=sha256_of(data),
        content=data,
        attachment_sha256s={"sha256": sorted(set(attachments or []))},
        created_by=user,
    )
    session.add(row)
    _commit(session, flush_only=True)
    _audit(
        session, user, "report", row.id, "create",
        {"title": row.title, "kind": row.kind, "content_sha256": row.content_sha256},
        configuration_id, rov_id=rov.id,
    )  # fmt: skip
    _commit(session)
    return ReportOut(**_summary(row, computed).model_dump(), content=computed)


def _loader(request: Request) -> ShapeLoader | None:
    store = request.app.state.attachments
    return None if store is None else shape_loader(store)


def _base(kind: ReportKind, body: ReportIn, rov: Rov, user: str) -> dict[str, Any]:
    return {
        "kind": kind,
        "title": body.title.strip(),
        "notes": body.notes,
        "rov": _rov_info(rov),
        "generated_at": datetime.now().astimezone(),
        "generated_by": user,
        "engine_version": ENGINE_VERSION,
        "hypotheses": list(HYPOTHESES),
    }


# --- endpoints ----------------------------------------------------------------------------------


@router.post("/configurations/{config_id}/reports", response_model=ReportOut, status_code=201)
def create_configuration_report(
    config_id: int,
    body: ConfigurationReportIn,
    request: Request,
    session: SessionDep,
    user: UserDep,
) -> ReportOut:
    """Informe de una configuración con el agua indicada. La configuración queda congelada.
    Si sus componentes tienen forma, incluye la flotación en superficie."""
    config = _get_config(session, config_id)
    env = _environment(session, body.environment_id, body.rho, body.g)
    freeze(session, config, user, reason="informe")
    with_surface = any(c.shape_sha256 for c in config.components)
    section = ConfigurationSection(
        configuration=_snapshot(session, config),
        environment=_env_used(env),
        bg_min_m=None if body.bg_min_mm is None else body.bg_min_mm / 1000,
        depth_m=body.depth_m,
        surface_requested=with_surface,
    )
    base = _base("configuration", body, config.rov, user)
    if body.depth_m > 0:
        base["hypotheses"].append(depth_hypothesis(body.depth_m))
    if with_surface:
        base["hypotheses"].append(SURFACE_HYPOTHESIS)
    content = ReportContent(**base, configuration=section)
    return _save(
        session, user, config.rov, content, configuration_id=config.id, load=_loader(request)
    )


@router.post("/test-sessions/{session_id}/reports", response_model=ReportOut, status_code=201)
def create_test_session_report(
    session_id: int, body: TestSessionReportIn, session: SessionDep, user: UserDep
) -> ReportOut:
    """Informe del ensayo: mediciones, fotos, modelo frente a medido y diagnóstico."""
    row = _get_session(session, session_id)
    config = row.configuration
    model = ConfigurationSection(
        configuration=_snapshot(session, config),
        environment=schemas.EnvironmentUsed(
            name="Agua del ensayo",
            water_density_kg_m3=row.water_density_kg_m3,
            gravity_m_s2=STANDARD_GRAVITY,
        ),
    )
    section = TestSessionSection(
        session=_session_out(row),
        tolerance_net_buoyancy_kg=body.tol_net_kg,
        tolerance_pitch_deg=body.tol_pitch_deg,
        model=model,
    )
    content = ReportContent(**_base("test_session", body, config.rov, user), test_session=section)
    return _save(
        session,
        user,
        config.rov,
        content,
        configuration_id=config.id,
        test_session_id=row.id,
        attachments=[a.sha256 for a in row.attachments],
    )


@router.post("/reports/comparison", response_model=ReportOut, status_code=201)
def create_comparison_report(
    body: ComparisonReportIn, session: SessionDep, user: UserDep
) -> ReportOut:
    """Informe de una comparación; la primera configuración es la referencia. Congela todas."""
    ids = body.configuration_ids
    if len(set(ids)) != len(ids):
        raise HTTPException(422, "Hay configuraciones repetidas en la comparación")
    configs = [_get_config(session, i) for i in ids]
    env = _environment(session, body.environment_id, body.rho, body.g)
    for c in configs:
        freeze(session, c, user, reason="informe")
    section = ComparisonSection(
        environment=_env_used(env), configurations=[_snapshot(session, c) for c in configs]
    )
    rov = configs[0].rov
    content = ReportContent(**_base("comparison", body, rov, user), comparison=section)
    return _save(session, user, rov, content, configuration_id=configs[0].id)


@router.get("/rovs/{rov_id}/reports", response_model=list[ReportSummary])
def list_reports(rov_id: int, session: SessionDep) -> list[ReportSummary]:
    _get_rov(session, rov_id)
    rows = session.scalars(
        select(Report).where(Report.rov_id == rov_id).order_by(Report.created_at.desc())
    )
    return [_summary(r) for r in rows]


@router.get("/reports/{report_id}", response_model=ReportOut)
def get_report(report_id: int, session: SessionDep) -> ReportOut:
    row = _get_report(session, report_id)
    content = _content(row)
    return ReportOut(**_summary(row, content).model_dump(), content=content)


def _source_notes(session: Session, content: ReportContent) -> list[str]:
    snapshots: list[schemas.ConfigurationOut] = []
    if content.configuration is not None:
        snapshots.append(content.configuration.configuration)
    if content.test_session is not None:
        snapshots.append(content.test_session.model.configuration)
    if content.comparison is not None:
        snapshots.extend(content.comparison.configurations)
    notes: list[str] = []
    for snap in snapshots:
        current = session.get(Configuration, snap.id)
        if current is None:
            notes.append(f"«{snap.name}» se ha borrado; el informe conserva sus datos.")
        elif configuration_content_hash(current) != snap.content_hash:
            notes.append(f"«{snap.name}» ha cambiado desde el informe; el informe no.")
        else:
            notes.append(f"«{snap.name}» sigue igual que en el informe.")
    return notes


@router.post("/reports/{report_id}/verify", response_model=VerifyOut)
def verify_report(report_id: int, request: Request, session: SessionDep) -> VerifyOut:
    """Recalcula el informe con el motor actual a partir de sus entradas guardadas."""
    row = _get_report(session, report_id)
    stored = row.content
    content = ReportContent.model_validate(stored)
    recomputed = content_json(compute_content(content, _loader(request)))
    diffs = differences(stored, recomputed)
    return VerifyOut(
        identical=not diffs,
        content_intact=sha256_of(stored) == row.content_sha256,
        engine_version_stored=row.engine_version,
        engine_version_now=ENGINE_VERSION,
        differences=diffs[:MAX_DIFFERENCES_SHOWN],
        difference_count=len(diffs),
        sources=_source_notes(session, content),
    )


@router.get("/reports/{report_id}/files/{sha256}", response_class=FileResponse)
def report_file(report_id: int, sha256: str, request: Request, session: SessionDep) -> FileResponse:
    """Un adjunto que muestra el informe (sigue disponible aunque se borre del ensayo)."""
    row = _get_report(session, report_id)
    if sha256 not in row.attachment_sha256s.get("sha256", []):
        raise HTTPException(404, "El informe no tiene ese adjunto")
    content = _content(row)
    name, mime = sha256, "application/octet-stream"
    if content.test_session is not None:
        for a in content.test_session.session.attachments:
            if a.sha256 == sha256:
                name, mime = a.filename, a.mime
                break
    return file_response(attachment_store(request), sha256, name, mime)


@router.delete("/reports/{report_id}", status_code=204)
def delete_report(
    report_id: int,
    request: Request,
    session: SessionDep,
    admin: AdminDep,
    confirm: Annotated[bool, Query(description="Confirma el borrado")] = False,
) -> Response:
    """Solo el administrador; las configuraciones siguen congeladas."""
    if not confirm:
        raise HTTPException(422, "Confirma el borrado con confirm=true")
    row = _get_report(session, report_id)
    shas = set(row.attachment_sha256s.get("sha256", []))
    _audit(
        session, admin.username, "report", row.id, "delete",
        {"title": row.title, "content_sha256": row.content_sha256},
        row.configuration_id, rov_id=row.rov_id,
    )  # fmt: skip
    session.delete(row)
    _commit(session)
    store = request.app.state.attachments
    if store is not None:
        for sha in unreferenced(session, shas):
            store.delete(sha)
    return Response(status_code=204)
