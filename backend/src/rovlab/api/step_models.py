"""Importar el STEP desde la web (incremento 11).

Un ROV guarda sus ensamblajes STEP con las reglas que les dan significado físico (tipo,
material o masa). El flujo es el de `rovlab reglas-step` + `rovlab importar-step`, pero en
la web: subir el STEP (se lee en segundo plano), completar las reglas viendo al momento qué
regla encaja con cada componente y pieza, generar el CSV y las formas (en segundo plano) y
aplicarlos a una configuración nueva o a un borrador.

- `GET/POST /rovs/{id}/step-models`: lista y subida.
- `GET/DELETE /step-models/{id}`: detalle (componentes del STEP, reglas, resultado) y borrado.
- `PUT /step-models/{id}/settings`: guardar reglas, ejes, origen y opciones.
- `POST /step-models/{id}/preview`: resolución de las reglas al momento (sin OpenCascade).
- `POST /step-models/{id}/generate`: generar el CSV y las formas (trabajo en segundo plano).
- `GET/DELETE /step-models/{id}/job`: estado del trabajo y cancelarlo.
- `POST /step-models/{id}/apply`: aplicar el resultado a una configuración.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from rovlab.api import schemas
from rovlab.api.auth import get_session, require_editor, require_user
from rovlab.api.field_tests import attachment_store
from rovlab.api.mapping import apply_component_fields, physics_to_fields
from rovlab.api.routes import (
    _audit,  # pyright: ignore[reportPrivateUsage]
    _commit,  # pyright: ignore[reportPrivateUsage]
    _config_out,  # pyright: ignore[reportPrivateUsage]
    _editable,  # pyright: ignore[reportPrivateUsage]
    _flush,  # pyright: ignore[reportPrivateUsage]
    _get_rov,  # pyright: ignore[reportPrivateUsage]
    _next_order,  # pyright: ignore[reportPrivateUsage]
)
from rovlab.api.step_jobs import Job, JobKind, JobState, StepJobs
from rovlab.api.surface import assign_shapes
from rovlab.cad.frames import AxesError, AxesMap, parse_axes
from rovlab.cad.model import CadModel, Envelope, model_from_dict
from rovlab.cad.step_import import StepImportOptions
from rovlab.cad.step_reader import StepSession
from rovlab.cad.step_worker import CSV_NAME, SHAPES_NAME
from rovlab.db.attachments import AttachmentError, AttachmentStore, TooLargeError, unreferenced
from rovlab.db.models import ComponentRow, Configuration, StepModel
from rovlab.importers.csv_import import IssueLevel, decode_bytes, import_csv_text
from rovlab.importers.shapes_file import read_shapes_file
from rovlab.importers.step_rules import (
    EXCLUDE,
    SOURCE_LABEL_ES,
    TYPE_LABEL_ES,
    Rule,
    VolumeMode,
    component_rule,
    envelope_components,
    missing_rule_rows,
    parse_rules,
    part_rule,
    resolve,
    rules_rows_from_text,
    rules_template_rows,
    rules_text_from_rows,
)
from rovlab.physics import InputError

router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_user)])
SessionDep = Annotated[Session, Depends(get_session)]
UserDep = Annotated[str, Depends(require_editor)]

MAX_STEP_MB = 1024
CACHE_DIRNAME = "cache"
WORK_DIRNAME = "trabajos-step"


# --- esquemas --------------------------------------------------------------------------------


class RuleRow(BaseModel):
    """Una fila del fichero de reglas, con los valores como texto (coma decimal). Una fila
    cuyo patrón empieza por # es un comentario."""

    patron: str = Field(default="", max_length=500)
    tipo: str = Field(default="", max_length=40)
    volumen: str = Field(default="", max_length=40)
    masa: str = Field(default="", max_length=40, description="kg")
    densidad: str = Field(default="", max_length=40, description="kg/m³")
    fuente_masa: str = Field(default="", max_length=40)
    grupo: str = Field(default="", max_length=100)
    notas: str = Field(default="", max_length=1000)


class StepOptions(BaseModel):
    voxel_mm: float = Field(default=1.0, ge=0.2, le=10)
    closing_mm: float = Field(default=3.0, ge=0, le=20)
    cell_mm: float = Field(default=4.0, ge=1, le=20)
    mesh_mm: float = Field(default=1.0, ge=0.05, le=20)
    shapes: bool = True
    meshes: bool = True


class StepSettings(BaseModel):
    rules: list[RuleRow] = Field(default_factory=lambda: list[RuleRow](), max_length=5000)
    axes: str = Field(default="", max_length=20, description="p. ej. 'z,x,y'")
    origin_mm: tuple[float, float, float] = (0.0, 0.0, 0.0)
    options: StepOptions = Field(default_factory=StepOptions)


class JobOut(BaseModel):
    id: str
    kind: JobKind
    state: JobState
    message: str
    stage_label: str
    done: int
    total: int
    error: str | None
    log: list[str]


class StepResultOut(BaseModel):
    components: int = 0
    mass_kg: float = 0.0
    volume_m3: float = 0.0
    excluded: list[str] = Field(default_factory=lambda: list[str]())
    warnings: list[str] = Field(default_factory=lambda: list[str]())
    errors: list[str] = Field(default_factory=lambda: list[str]())
    shapes: int = 0
    triangles: int = 0
    has_shapes: bool = False
    current: bool = False
    """Generado con las reglas, los ejes, el origen y las opciones guardados ahora."""


class StepModelSummary(BaseModel):
    id: int
    rov_id: int
    filename: str
    size_bytes: int
    uploaded_by: str
    uploaded_at: datetime
    analyzed: bool
    components: int | None
    result_at: datetime | None
    result_ok: bool
    result_current: bool
    job: JobOut | None


class CadPartOut(BaseModel):
    path: str
    count: int
    volume_m3: float


class CadComponentOut(BaseModel):
    id: str
    name: str
    volume_m3: float
    parts: list[CadPartOut]


class StepModelOut(StepModelSummary):
    settings: StepSettings
    cad_components: list[CadComponentOut]
    cad_warnings: list[str]
    root_name: str
    result: StepResultOut | None


class RuleRef(BaseModel):
    row: int
    """Índice de la fila en la tabla de reglas (desde 0)."""
    pattern: str


class PreviewPart(BaseModel):
    path: str
    count: int
    volume_m3: float
    rule: RuleRef | None
    excluded: bool


class PreviewComponent(BaseModel):
    id: str
    name: str
    rule: RuleRef | None
    kind: str | None
    """Tipo de la regla (solido, estanco… o excluir)."""
    volume_mode: str | None
    mass_kg: float | None
    mass_source: str | None
    volume_m3: float | None
    volume_pending: bool
    """La envolvente aún no está calculada: el volumen es el del material, provisional."""
    cg_mm: tuple[float, float, float] | None
    cb_mm: tuple[float, float, float] | None
    notes: str
    errors: list[str]
    parts: list[PreviewPart]


class PreviewIssue(BaseModel):
    level: Literal["error", "warning"]
    message: str
    row: int | None = None


class StepPreviewOut(BaseModel):
    issues: list[PreviewIssue]
    components: list[PreviewComponent]
    included: int
    excluded: int
    mass_kg: float
    volume_m3: float
    pending_envelopes: int
    ok: bool
    """Sin errores: se puede generar."""


class ParsedRulesOut(BaseModel):
    rows: list[RuleRow]
    issues: list[PreviewIssue]


class ApplyIn(BaseModel):
    configuration_id: int | None = None
    """Borrador en el que reemplazar los componentes; sin él, se crea una configuración."""
    name: str | None = Field(default=None, max_length=200)
    notes: str = Field(default="", max_length=5000)


# --- utilidades ------------------------------------------------------------------------------


def jobs_of(request: Request) -> StepJobs:
    jobs: StepJobs | None = getattr(request.app.state, "step_jobs", None)
    if jobs is None:
        store = attachment_store(request)
        jobs = StepJobs(store.root.parent / CACHE_DIRNAME / WORK_DIRNAME)
        request.app.state.step_jobs = jobs
    return jobs


def _cache_dir(store: AttachmentStore) -> Path:
    return store.root.parent / CACHE_DIRNAME / "step"


def _get(session: Session, step_id: int) -> StepModel:
    row = session.get(StepModel, step_id)
    if row is None:
        raise HTTPException(404, "El STEP no existe")
    return row


def _job_out(job: Job | None) -> JobOut | None:
    if job is None:
        return None
    return JobOut(
        id=job.id,
        kind=job.kind,
        state=job.state,
        message=job.message,
        stage_label=job.stage_label,
        done=job.done,
        total=job.total,
        error=job.error,
        log=job.log[-30:],
    )


def _settings(row: StepModel) -> StepSettings:
    rows, _ = rules_rows_from_text(row.rules_text) if row.rules_text.strip() else ([], [])
    xyz = row.origin_mm.get("xyz") or [0.0, 0.0, 0.0]
    return StepSettings(
        rules=[RuleRow(**r) for r in rows],
        axes=row.axes,
        origin_mm=(float(xyz[0]), float(xyz[1]), float(xyz[2])),
        options=StepOptions(**row.options) if row.options else StepOptions(),
    )


def _rules_text(settings: StepSettings) -> str:
    # Una fila por línea: así la línea del CSV dice la fila de la tabla (línea = fila + 2).
    return rules_text_from_rows(
        [
            {k: " ".join(v.split()) if isinstance(v, str) else v for k, v in r.model_dump().items()}
            for r in settings.rules
        ]
    )


def _inputs_sha(rules_text: str, axes: str, origin: list[float], options: dict[str, Any]) -> str:
    payload = json.dumps(
        {"rules": rules_text, "axes": axes, "origin": origin, "options": options}, sort_keys=True
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def _row_inputs_sha(row: StepModel) -> str:
    return _inputs_sha(
        row.rules_text,
        row.axes,
        list(row.origin_mm.get("xyz") or [0.0, 0.0, 0.0]),
        row.options or StepOptions().model_dump(),
    )


def _result(row: StepModel) -> StepResultOut | None:
    if row.result_summary is None:
        return None
    out = StepResultOut(**row.result_summary)
    out.current = row.result_inputs_sha256 == _row_inputs_sha(row)
    return out


def _summary(row: StepModel, jobs: StepJobs) -> StepModelSummary:
    result = _result(row)
    components = None if row.cad_model is None else len(row.cad_model.get("components", []))
    return StepModelSummary(
        id=row.id,
        rov_id=row.rov_id,
        filename=row.filename,
        size_bytes=row.size_bytes,
        uploaded_by=row.uploaded_by,
        uploaded_at=row.uploaded_at,
        analyzed=row.cad_model is not None,
        components=components,
        result_at=row.result_at,
        result_ok=result is not None and row.result_csv_sha256 is not None,
        result_current=result is not None and result.current,
        job=_job_out(jobs.latest(row.id)),
    )


def _model(row: StepModel) -> CadModel:
    if row.cad_model is None:
        raise HTTPException(409, "El STEP aún no se ha leído: espera a que termine")
    return model_from_dict(row.cad_model)


def _parts(model: CadModel, component_id: str) -> list[CadPartOut]:
    comp = model.component(component_id)
    counts: dict[str, list[float]] = {}
    for p in comp.parts:
        counts.setdefault(p.path, []).append(p.volume_m3)
    return [
        CadPartOut(path=path, count=len(volumes), volume_m3=volumes[0])
        for path, volumes in counts.items()
    ]


def _out(row: StepModel, jobs: StepJobs) -> StepModelOut:
    model = None if row.cad_model is None else model_from_dict(row.cad_model)
    return StepModelOut(
        **_summary(row, jobs).model_dump(),
        settings=_settings(row),
        cad_components=[]
        if model is None
        else [
            CadComponentOut(
                id=c.id,
                name=c.name,
                volume_m3=c.volume_m3,
                parts=_parts(model, c.id) if c.is_assembly else [],
            )
            for c in model.components
        ],
        cad_warnings=[] if model is None else list(model.warnings),
        root_name="" if model is None else model.root_name,
        result=_result(row),
    )


def _session_for(row: StepModel, store: AttachmentStore) -> StepSession:
    return StepSession(
        store.path(row.sha256), cache_dir=_cache_dir(store), sha256=row.sha256, progress=print
    )


def _start_analysis(request: Request, row: StepModel) -> Job:
    store = attachment_store(request)
    factory: sessionmaker[Session] = request.app.state.session_factory
    step_id = row.id

    def on_result(_job: Job, result: dict[str, Any], _folder: Path) -> None:
        with factory() as session:
            target = session.get(StepModel, step_id)
            if target is not None:
                target.cad_model = result["model"]
                session.commit()

    return jobs_of(request).submit(
        row.id,
        "analyze",
        {
            "action": "analyze",
            "step_path": str(store.path(row.sha256)),
            "step_name": row.filename,
            "sha256": row.sha256,
            "cache_dir": str(_cache_dir(store)),
        },
        on_result,
    )


# --- previsualización ---------------------------------------------------------------------


def _ref(rule: Rule | None) -> RuleRef | None:
    return None if rule is None else RuleRef(row=rule.line - 2, pattern=rule.pattern)


def _mm(v: tuple[float, float, float]) -> tuple[float, float, float]:
    return (v[0] * 1000, v[1] * 1000, v[2] * 1000)


def preview(
    model: CadModel,
    settings: StepSettings,
    cached: dict[str, Envelope],
) -> StepPreviewOut:
    """Qué regla encaja con cada componente y pieza, y lo que saldría (sin OpenCascade).

    Las envolventes que no están en `cached` se sustituyen por el volumen del material,
    marcado como provisional: se calculan al generar.
    """
    issues: list[PreviewIssue] = []
    ruleset = parse_rules(_rules_text(settings))
    for issue in ruleset.issues:
        level: Literal["error", "warning"] = (
            "error" if issue.level is IssueLevel.ERROR else "warning"
        )
        issues.append(PreviewIssue(level=level, message=issue.message))
    axes: AxesMap | None = None
    if not settings.axes.strip():
        issues.append(
            PreviewIssue(
                level="error",
                message="Indica qué eje del CAD es X proa, Y babor y Z arriba del ROV",
            )
        )
    else:
        try:
            axes = parse_axes(settings.axes)
        except AxesError as exc:
            issues.append(PreviewIssue(level="error", message=f"Ejes: {exc}"))
    rules = ruleset.rules
    origin = (
        settings.origin_mm[0] / 1000,
        settings.origin_mm[1] / 1000,
        settings.origin_mm[2] / 1000,
    )
    pending: set[str] = set()
    envelopes: dict[str, Envelope] = {}
    for cid in envelope_components(model, rules):
        if cid in cached:
            envelopes[cid] = cached[cid]
        else:
            comp = model.component(cid)
            pending.add(cid)
            envelopes[cid] = Envelope(cid, comp.volume_m3, comp.centroid_m, 0.0, 0.0, ())
    resolution = resolve(model, rules, envelopes, axes or parse_axes("x,y,z"), origin)
    resolved = {c.name: c for c in resolution.components}
    by_component: dict[str, list[str]] = {}
    for issue in resolution.issues:
        cid = next((c.id for c in model.components if issue.message.startswith(f"'{c.id}'")), None)
        if cid is not None and issue.level is IssueLevel.ERROR:
            by_component.setdefault(cid, []).append(issue.message[len(cid) + 4 :])
        else:
            level = "error" if issue.level is IssueLevel.ERROR else "warning"
            issues.append(PreviewIssue(level=level, message=issue.message))

    components: list[PreviewComponent] = []
    for comp in model.components:
        rule = component_rule(rules, comp)
        r = resolved.get(comp.id)
        kind = None
        if rule is not None and rule.kind is not None:
            kind = EXCLUDE if rule.kind == EXCLUDE else TYPE_LABEL_ES[rule.kind]  # type: ignore[index]
        parts: list[PreviewPart] = []
        if comp.is_assembly:
            seen: dict[str, PreviewPart] = {}
            for part in comp.parts:
                if part.path in seen:
                    seen[part.path].count += 1
                    continue
                prule = part_rule(rules, part)
                seen[part.path] = PreviewPart(
                    path=part.path,
                    count=1,
                    volume_m3=part.volume_m3,
                    rule=_ref(prule),
                    excluded=prule is not None and prule.kind == EXCLUDE,
                )
            parts = list(seen.values())
        mode = None
        if rule is not None and rule.kind not in (None, EXCLUDE):
            mode = (rule.volume_mode or VolumeMode.GEOMETRY).value
        components.append(
            PreviewComponent(
                id=comp.id,
                name=comp.name,
                rule=_ref(rule),
                kind=kind,
                volume_mode=mode,
                mass_kg=None if r is None else r.mass_kg,
                mass_source=None if r is None else SOURCE_LABEL_ES[r.mass_source],
                volume_m3=None if r is None else r.volume_m3,
                volume_pending=comp.id in pending,
                cg_mm=None if r is None or axes is None else _mm(r.cg_m),
                cb_mm=None if r is None or axes is None else _mm(r.cb_m),
                notes=""
                if r is None
                else re.sub(
                    r"volumen envolvente \(voxel 0 mm\)",
                    "envolvente pendiente: se calcula al generar",
                    r.notes,
                ),
                errors=by_component.get(comp.id, []),
                parts=parts,
            )
        )
    if pending:
        issues.append(
            PreviewIssue(
                level="warning",
                message=f"{len(pending)} envolvente(s) se calcularán al generar: hasta "
                "entonces, el volumen que se muestra es el del material",
            )
        )
    ok = not any(i.level == "error" for i in issues) and not resolution.errors
    return StepPreviewOut(
        issues=issues,
        components=components,
        included=len(resolution.components),
        excluded=len(resolution.excluded),
        mass_kg=math.fsum(c.mass_kg for c in resolution.components),
        volume_m3=math.fsum(c.volume_m3 for c in resolution.components),
        pending_envelopes=len(pending),
        ok=ok,
    )


def _cached_envelopes(
    row: StepModel, model: CadModel, settings: StepSettings, store: AttachmentStore
) -> dict[str, Envelope]:
    rules = parse_rules(_rules_text(settings)).rules
    step = _session_for(row, store)
    out: dict[str, Envelope] = {}
    for cid in envelope_components(model, rules):
        env = step.cached_envelope(
            cid, voxel_mm=settings.options.voxel_mm, closing_mm=settings.options.closing_mm
        )
        if env is not None:
            out[cid] = env
    return out


# --- endpoints -------------------------------------------------------------------------------


@router.get("/rovs/{rov_id}/step-models", response_model=list[StepModelSummary])
def list_step_models(rov_id: int, request: Request, session: SessionDep) -> list[StepModelSummary]:
    _get_rov(session, rov_id)
    rows = session.scalars(
        select(StepModel).where(StepModel.rov_id == rov_id).order_by(StepModel.id.desc())
    )
    jobs = jobs_of(request)
    return [_summary(r, jobs) for r in rows]


@router.post("/rovs/{rov_id}/step-models", response_model=StepModelOut, status_code=201)
async def upload_step_model(
    rov_id: int,
    request: Request,
    session: SessionDep,
    user: UserDep,
    file: Annotated[UploadFile, File()],
) -> StepModelOut:
    """Sube un STEP (hasta 1 GB) y lo lee en segundo plano. Toma las reglas, los ejes y el
    origen del STEP anterior del mismo ROV, si lo hay."""
    rov = _get_rov(session, rov_id)
    store = attachment_store(request)

    async def chunks() -> AsyncIterator[bytes]:
        while chunk := await file.read(1024 * 1024):
            yield chunk

    try:
        stored = await store.put_stream(chunks(), MAX_STEP_MB * 1024 * 1024)
    except TooLargeError as exc:
        raise HTTPException(413, str(exc)) from exc
    except (AttachmentError, OSError) as exc:
        raise HTTPException(500, f"No se ha podido guardar el STEP: {exc}") from exc
    with store.path(stored.sha256).open("rb") as fh:
        head = fh.read(64)
    if b"ISO-10303-21" not in head:
        if unreferenced(session, {stored.sha256}):
            store.delete(stored.sha256)
        raise HTTPException(422, "No es un fichero STEP (falta la cabecera ISO-10303-21)")

    previous = session.scalars(
        select(StepModel).where(StepModel.rov_id == rov.id).order_by(StepModel.id.desc())
    ).first()
    same = session.scalars(
        select(StepModel).where(StepModel.sha256 == stored.sha256, StepModel.cad_model.is_not(None))
    ).first()
    row = StepModel(
        rov_id=rov.id,
        filename=Path(file.filename or "modelo.step").name[:255],
        sha256=stored.sha256,
        size_bytes=stored.size_bytes,
        uploaded_by=user,
        cad_model=None if same is None else same.cad_model,
        rules_text="" if previous is None else previous.rules_text,
        axes="" if previous is None else previous.axes,
        origin_mm={"xyz": [0.0, 0.0, 0.0]} if previous is None else dict(previous.origin_mm),
        options=StepOptions().model_dump() if previous is None else dict(previous.options),
    )
    session.add(row)
    _flush(session)
    _audit(
        session, user, "step_model", row.id, "create",
        {"filename": row.filename, "sha256": row.sha256, "size_bytes": row.size_bytes},
        rov_id=rov.id,
    )  # fmt: skip
    _commit(session)
    if row.cad_model is None:
        _start_analysis(request, row)
    return _out(row, jobs_of(request))


@router.get("/step-models/{step_id}", response_model=StepModelOut)
def get_step_model(step_id: int, request: Request, session: SessionDep) -> StepModelOut:
    return _out(_get(session, step_id), jobs_of(request))


@router.delete("/step-models/{step_id}", status_code=204)
def delete_step_model(step_id: int, request: Request, session: SessionDep, user: UserDep) -> None:
    row = _get(session, step_id)
    jobs_of(request).cancel_for(row.id)
    shas = {s for s in (row.sha256, row.result_csv_sha256, row.result_shapes_sha256) if s}
    _audit(
        session, user, "step_model", row.id, "delete", {"filename": row.filename},
        rov_id=row.rov_id,
    )  # fmt: skip
    session.delete(row)
    _commit(session)
    store: AttachmentStore | None = request.app.state.attachments
    if store is not None:
        for sha in unreferenced(session, shas):
            store.delete(sha)


@router.post("/step-models/{step_id}/analyze", response_model=JobOut)
def analyze_step_model(
    step_id: int, request: Request, session: SessionDep, _user: UserDep
) -> JobOut:
    """Vuelve a leer el STEP (si la lectura anterior falló o se canceló)."""
    job = _start_analysis(request, _get(session, step_id))
    out = _job_out(job)
    assert out is not None
    return out


def _save_settings(row: StepModel, settings: StepSettings) -> None:
    row.rules_text = _rules_text(settings)
    row.axes = settings.axes.strip()
    row.origin_mm = {"xyz": list(settings.origin_mm)}
    row.options = settings.options.model_dump()


@router.put("/step-models/{step_id}/settings", response_model=StepModelOut)
def save_step_settings(
    step_id: int, body: StepSettings, request: Request, session: SessionDep, _user: UserDep
) -> StepModelOut:
    row = _get(session, step_id)
    _save_settings(row, body)
    _commit(session)
    return _out(row, jobs_of(request))


@router.post("/step-models/{step_id}/preview", response_model=StepPreviewOut)
def preview_step(
    step_id: int, body: StepSettings, request: Request, session: SessionDep
) -> StepPreviewOut:
    row = _get(session, step_id)
    model = _model(row)
    store = attachment_store(request)
    return preview(model, body, _cached_envelopes(row, model, body, store))


@router.get("/step-models/{step_id}/rules-template", response_model=list[RuleRow])
def step_rules_template(step_id: int, session: SessionDep) -> list[RuleRow]:
    """Una fila por componente distinto y por pieza de subconjunto (como `rovlab reglas-step`)."""
    return [RuleRow(**r) for r in rules_template_rows(_model(_get(session, step_id)))]


@router.post("/step-models/{step_id}/missing-rules", response_model=list[RuleRow])
def step_missing_rules(step_id: int, body: StepSettings, session: SessionDep) -> list[RuleRow]:
    """Filas para los componentes y las piezas que aún no tienen regla."""
    model = _model(_get(session, step_id))
    rules = parse_rules(_rules_text(body)).rules
    return [RuleRow(**r) for r in missing_rule_rows(model, rules)]


@router.post("/step-rules/parse", response_model=ParsedRulesOut)
async def parse_rules_file(file: Annotated[UploadFile, File()]) -> ParsedRulesOut:
    """Lee un CSV de reglas (el de `rovlab importar-step --reglas`) como filas de la tabla."""
    raw = await file.read(5 * 1024 * 1024 + 1)
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(413, "El fichero de reglas supera 5 MB")
    rows, issues = rules_rows_from_text(decode_bytes(raw))
    return ParsedRulesOut(
        rows=[RuleRow(**r) for r in rows],
        issues=[
            PreviewIssue(
                level="error" if i.level is IssueLevel.ERROR else "warning", message=i.message
            )
            for i in issues
        ],
    )


def _download(content: bytes, filename: str, media_type: str) -> Response:
    from urllib.parse import quote

    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


@router.get("/step-models/{step_id}/rules.csv")
def download_rules(step_id: int, session: SessionDep) -> Response:
    row = _get(session, step_id)
    text = row.rules_text or rules_text_from_rows([])
    return _download(
        ("\ufeff" + text).encode("utf-8"), f"{Path(row.filename).stem}_reglas.csv", "text/csv"
    )


@router.get("/step-models/{step_id}/result.csv")
def download_result_csv(step_id: int, request: Request, session: SessionDep) -> Response:
    row = _get(session, step_id)
    if row.result_csv_sha256 is None:
        raise HTTPException(404, "Todavía no se han generado los componentes")
    data = attachment_store(request).path(row.result_csv_sha256).read_bytes()
    return _download(data, f"{Path(row.filename).stem}_componentes.csv", "text/csv")


@router.get("/step-models/{step_id}/result.rovformas")
def download_result_shapes(step_id: int, request: Request, session: SessionDep) -> Response:
    row = _get(session, step_id)
    if row.result_shapes_sha256 is None:
        raise HTTPException(404, "Todavía no se han generado las formas")
    data = attachment_store(request).path(row.result_shapes_sha256).read_bytes()
    return _download(
        data, f"{Path(row.filename).stem}_componentes.rovformas", "application/octet-stream"
    )


@router.post("/step-models/{step_id}/generate", response_model=JobOut)
def generate_step(
    step_id: int, body: StepSettings, request: Request, session: SessionDep, user: UserDep
) -> JobOut:
    """Guarda los ajustes y genera en segundo plano el CSV de componentes y las formas."""
    row = _get(session, step_id)
    model = _model(row)
    store = attachment_store(request)
    check = preview(model, body, _cached_envelopes(row, model, body, store))
    errors = [i.message for i in check.issues if i.level == "error"]
    errors += [f"'{c.id}': {e}" for c in check.components for e in c.errors]
    if errors:
        raise HTTPException(422, "; ".join(errors[:5]) + (" …" if len(errors) > 5 else ""))
    _save_settings(row, body)
    _audit(
        session, user, "step_model", row.id, "generate",
        {"filename": row.filename, "axes": row.axes}, rov_id=row.rov_id,
    )  # fmt: skip
    _commit(session)

    factory: sessionmaker[Session] = request.app.state.session_factory
    inputs = _row_inputs_sha(row)

    def on_result(_job: Job, result: dict[str, Any], folder: Path) -> None:
        summary = StepResultOut(
            components=int(result.get("components", 0)),
            mass_kg=float(result.get("mass_kg", 0.0)),
            volume_m3=float(result.get("volume_m3", 0.0)),
            excluded=list(result.get("excluded", [])),
            warnings=list(result.get("warnings", [])),
            errors=list(result.get("errors", [])),
            shapes=len(result.get("shapes", [])),
            triangles=sum(int(s.get("triangles") or 0) for s in result.get("shapes", [])),
            has_shapes=bool(result.get("has_shapes", False)),
        )
        csv_sha = shapes_sha = None
        if (folder / CSV_NAME).is_file():
            csv_sha = store.put_bytes((folder / CSV_NAME).read_bytes()).sha256
        if (folder / SHAPES_NAME).is_file():
            shapes_sha = store.put_bytes((folder / SHAPES_NAME).read_bytes()).sha256
        with factory() as db:
            target = db.get(StepModel, step_id)
            if target is None:
                return
            old = {s for s in (target.result_csv_sha256, target.result_shapes_sha256) if s} - {
                csv_sha,
                shapes_sha,
            }
            target.result_csv_sha256 = csv_sha
            target.result_shapes_sha256 = shapes_sha
            target.result_inputs_sha256 = inputs
            target.result_summary = summary.model_dump(exclude={"current"})
            target.result_at = datetime.now(UTC)
            db.commit()
            for sha in unreferenced(db, old):
                store.delete(sha)

    job = jobs_of(request).submit(
        row.id,
        "generate",
        {
            "action": "generate",
            "step_path": str(store.path(row.sha256)),
            "step_name": row.filename,
            "sha256": row.sha256,
            "cache_dir": str(_cache_dir(store)),
            "rules_text": row.rules_text,
            "axes": row.axes,
            "origin_mm": list(body.origin_mm),
            "options": StepImportOptions.from_dict(row.options).to_dict(),
        },
        on_result,
    )
    out = _job_out(job)
    assert out is not None
    return out


@router.get("/step-models/{step_id}/job", response_model=JobOut | None)
def step_job(step_id: int, request: Request, session: SessionDep) -> JobOut | None:
    _get(session, step_id)
    return _job_out(jobs_of(request).latest(step_id))


@router.delete("/step-models/{step_id}/job", status_code=204)
def cancel_step_job(step_id: int, request: Request, session: SessionDep, _user: UserDep) -> None:
    _get(session, step_id)
    jobs_of(request).cancel_for(step_id)


@router.post("/step-models/{step_id}/apply", response_model=schemas.ConfigurationOut)
def apply_step_result(
    step_id: int, body: ApplyIn, request: Request, session: SessionDep, user: UserDep
) -> schemas.ConfigurationOut:
    """Pone los componentes generados (con sus formas y mallas) en un borrador o en una
    configuración nueva. En un borrador se reemplazan los componentes; las cargas externas
    se conservan."""
    row = _get(session, step_id)
    if row.result_csv_sha256 is None:
        raise HTTPException(409, "Primero genera los componentes")
    store = attachment_store(request)
    parsed = import_csv_text(
        decode_bytes(store.path(row.result_csv_sha256).read_bytes()), name=row.filename
    )
    if parsed.config is None:
        raise HTTPException(422, "; ".join(str(i) for i in parsed.errors) or "CSV no válido")
    entries = []
    if row.result_shapes_sha256 is not None:
        try:
            entries, _source = read_shapes_file(store.path(row.result_shapes_sha256).read_bytes())
        except InputError as exc:
            raise HTTPException(422, f"Formas: {exc}") from exc

    if body.configuration_id is not None:
        config = _editable(session, body.configuration_id)
        if config.rov_id != row.rov_id:
            raise HTTPException(422, "La configuración es de otro ROV")
        config.components.clear()
        session.flush()
    else:
        name = (body.name or "").strip() or Path(row.filename).stem
        config = Configuration(
            rov_id=row.rov_id, name=name[:200], notes=body.notes, created_by=user
        )
        session.add(config)
        _flush(session)
        _audit(
            session, user, "configuration", config.id, "create",
            {"name": config.name, "notes": config.notes}, config.id,
        )  # fmt: skip
    start = _next_order(session, ComponentRow, config.id)
    notes = parsed.component_notes
    for i, c in enumerate(parsed.config.components):
        comp = ComponentRow(sort_order=start + i)
        fields = physics_to_fields(c, notes[i] if i < len(notes) else "")
        apply_component_fields(comp, fields.model_dump())
        config.components.append(comp)
    session.flush()
    matched, meshes = assign_shapes(config, entries, store) if entries else ([], 0)
    _audit(
        session, user, "configuration", config.id, "step_import",
        {
            "filename": row.filename,
            "sha256": row.sha256,
            "step_model_id": row.id,
            "components": len(parsed.config.components),
            "shapes": len(matched),
            "meshes": meshes,
        },
        config.id,
    )  # fmt: skip
    _commit(session)
    session.refresh(config)
    return _config_out(config)
