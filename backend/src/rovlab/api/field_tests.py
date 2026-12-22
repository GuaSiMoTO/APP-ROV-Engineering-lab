"""Ensayos (P1–P5) e identificación inversa.

- `POST /configurations/{id}/test-sessions`: nuevo ensayo; congela la configuración.
- `GET /rovs/{id}/test-sessions`: ensayos del ROV y si el modelo está validado (§5.4).
- `GET|PATCH|DELETE /test-sessions/{id}` y `…/measurements[/{mid}]`.
- `GET /test-sessions/{id}/analysis`: modelo frente a medido, correcciones más probables y
  diagnóstico en texto.
- `POST /test-sessions/{id}/corrected-configuration`: versión derivada (borrador) con las
  correcciones elegidas, para seguir con el solver (P5).
- `POST /test-sessions/{id}/attachments`, `GET /attachments/{id}/file`, `PATCH|DELETE
  /attachments/{id}`: fotos, vídeos y documentos del ensayo.
"""

from __future__ import annotations

import mimetypes
from collections.abc import AsyncIterator
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from rovlab.api import schemas
from rovlab.api.auth import get_session, require_editor, require_user
from rovlab.api.mapping import apply_component_fields, configuration_content_hash, to_physics_config
from rovlab.api.routes import (
    _audit,  # pyright: ignore[reportPrivateUsage]
    _commit,  # pyright: ignore[reportPrivateUsage]
    _config_out,  # pyright: ignore[reportPrivateUsage]
    _get_config,  # pyright: ignore[reportPrivateUsage]
    _get_rov,  # pyright: ignore[reportPrivateUsage]
    derive_copy,
    freeze,
)
from rovlab.db.attachments import AttachmentError, AttachmentStore, TooLargeError, unreferenced
from rovlab.db.models import Attachment, Configuration, MeasurementRow, TestSession
from rovlab.physics import ENGINE_VERSION, Environment, InputError, RovConfiguration
from rovlab.physics import identification as ident

router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_user)])
SessionDep = Annotated[Session, Depends(get_session)]
UserDep = Annotated[str, Depends(require_editor)]
Vec3 = tuple[float, float, float]

DEFAULT_TOL_NET_KG = 0.2
DEFAULT_TOL_PITCH_DEG = 1.0
MIN_SCORE_SHOWN = 0.1
MAX_ADJUSTMENTS_SHOWN = 15
MAX_ATTACHMENT_MB = 500


# --- datos de cada medición ------------------------------------------------------------------


class AddedItemIn(BaseModel):
    name: str = Field(default="peso", max_length=100)
    mass_kg: float = Field(ge=0)
    volume_m3: float = Field(default=0.0, ge=0)
    position_m: Vec3


class AirWeightData(BaseModel):
    """P1: pesada en aire del ROV completo."""

    kind: Literal["air_weight"] = "air_weight"
    mass_kg: float = Field(gt=0)
    sigma_kg: float = Field(default=0.01, ge=0)


class SupportIn(BaseModel):
    reading_kg: float = Field(ge=0)
    x_m: float
    y_m: float = 0.0


class SupportsData(BaseModel):
    """P1: pesada sobre 2–6 apoyos en posiciones conocidas."""

    kind: Literal["supports"] = "supports"
    supports: list[SupportIn] = Field(min_length=2, max_length=6)
    sigma_kg: float = Field(default=0.01, ge=0)
    position_sigma_m: float = Field(default=0.002, ge=0)


class SubmergedData(BaseModel):
    """P2: pesada sumergida con célula de carga (positiva si tira hacia abajo)."""

    kind: Literal["submerged"] = "submerged"
    reading_kg: float
    sigma_kg: float = Field(default=0.005, ge=0)
    sinker_mass_kg: float = Field(default=0.0, ge=0)
    sinker_volume_m3: float = Field(default=0.0, ge=0)
    sinker_sigma_kg: float = Field(default=0.0, ge=0)


class AttitudeReadingIn(BaseModel):
    pitch_deg: float = Field(ge=-90, le=90)
    roll_deg: float = Field(ge=-90, le=90)


class AttitudeData(BaseModel):
    """P3: actitud en reposo, sumergido (lecturas repetidas)."""

    kind: Literal["attitude"] = "attitude"
    readings: list[AttitudeReadingIn] = Field(min_length=1, max_length=20)
    sigma_deg: float = Field(default=0.5, ge=0)
    added: list[AddedItemIn] = Field(default_factory=list[AddedItemIn], max_length=10)


class IncliningReadingIn(BaseModel):
    shift_m: float
    pitch_deg: float = Field(ge=-90, le=90)


class IncliningData(BaseModel):
    """P4: inclinación con una masa conocida que se desplaza en X."""

    kind: Literal["inclining"] = "inclining"
    mass_kg: float = Field(gt=0)
    position_m: Vec3
    volume_m3: float = Field(default=0.0, ge=0)
    readings: list[IncliningReadingIn] = Field(min_length=2, max_length=20)
    sigma_deg: float = Field(default=0.2, ge=0)
    shift_sigma_m: float = Field(default=0.002, ge=0)
    added: list[AddedItemIn] = Field(default_factory=list[AddedItemIn], max_length=10)


MeasurementData = Annotated[
    AirWeightData | SupportsData | SubmergedData | AttitudeData | IncliningData,
    Field(discriminator="kind"),
]
_DATA = TypeAdapter[MeasurementData](MeasurementData)


def _items(items: list[AddedItemIn]) -> tuple[ident.AddedItem, ...]:
    return tuple(ident.AddedItem(a.name, a.mass_kg, a.volume_m3, a.position_m) for a in items)


def to_physics(data: MeasurementData) -> ident.Measurement:
    if isinstance(data, AirWeightData):
        return ident.AirWeighing(data.mass_kg, data.sigma_kg)
    if isinstance(data, SupportsData):
        return ident.SupportWeighing(
            tuple(ident.Support(s.reading_kg, s.x_m, s.y_m) for s in data.supports),
            data.sigma_kg,
            data.position_sigma_m,
        )
    if isinstance(data, SubmergedData):
        return ident.SubmergedWeighing(
            data.reading_kg,
            data.sigma_kg,
            data.sinker_mass_kg,
            data.sinker_volume_m3,
            data.sinker_sigma_kg,
        )
    if isinstance(data, AttitudeData):
        return ident.AttitudeTest(
            tuple(ident.AttitudeReading(r.pitch_deg, r.roll_deg) for r in data.readings),
            data.sigma_deg,
            _items(data.added),
        )
    return ident.IncliningTest(
        data.mass_kg,
        data.position_m,
        tuple(ident.IncliningReading(r.shift_m, r.pitch_deg) for r in data.readings),
        data.sigma_deg,
        data.volume_m3,
        data.shift_sigma_m,
        _items(data.added),
    )


# --- esquemas de ensayo --------------------------------------------------------------------------


class MeasurementIn(BaseModel):
    data: MeasurementData
    instrument: str = Field(default="", max_length=200)
    notes: str = ""


class MeasurementPatch(BaseModel):
    data: MeasurementData | None = None
    instrument: str | None = Field(default=None, max_length=200)
    notes: str | None = None


class MeasurementOut(BaseModel):
    id: int
    kind: str
    data: MeasurementData
    instrument: str
    notes: str
    created_by: str
    created_at: datetime


class TestSessionIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    performed_at: datetime
    operator: str = Field(default="", max_length=100)
    location: str = Field(default="", max_length=200)
    water_density_kg_m3: float = Field(gt=900, lt=1100)
    water_density_sigma_kg_m3: float | None = Field(default=None, ge=0)
    water_temperature_c: float | None = None
    notes: str = ""


class TestSessionPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    performed_at: datetime | None = None
    operator: str | None = Field(default=None, max_length=100)
    location: str | None = Field(default=None, max_length=200)
    water_density_kg_m3: float | None = Field(default=None, gt=900, lt=1100)
    water_density_sigma_kg_m3: float | None = Field(default=None, ge=0)
    water_temperature_c: float | None = None
    notes: str | None = None


class TestSessionSummary(BaseModel):
    id: int
    name: str
    performed_at: datetime
    operator: str
    location: str
    configuration_id: int
    configuration_name: str
    rov_id: int
    rov_code: str
    measurement_count: int
    within_tolerance: bool | None
    """Criterio de §5.4 con las tolerancias por defecto (None si falta medir algo)."""


class AttachmentOut(BaseModel):
    id: int
    sha256: str
    filename: str
    mime: str
    size_bytes: int
    caption: str
    uploaded_by: str
    uploaded_at: datetime


class AttachmentPatch(BaseModel):
    caption: str


class TestSessionOut(TestSessionSummary):
    water_density_kg_m3: float
    water_density_sigma_kg_m3: float | None
    water_temperature_c: float | None
    notes: str
    content_hash: str
    created_by: str
    created_at: datetime
    measurements: list[MeasurementOut]
    attachments: list[AttachmentOut] = []


class RovTestsOut(BaseModel):
    sessions: list[TestSessionSummary]
    validated: bool
    """Spec §5.4: dentro de tolerancia en al menos dos ensayos de configuraciones distintas."""
    validated_configurations: int


# --- esquemas del análisis ------------------------------------------------------------------------


class ComparisonOut(BaseModel):
    quantity: ident.Quantity
    label: str
    unit: str
    measurement_id: int
    measured: float
    measured_sigma: float
    model: float
    model_sigma: float
    difference: float
    z: float
    significant: bool
    adjusted_model: float
    derived: bool
    with_added_items: bool


class AdjustmentOut(BaseModel):
    component_id: int
    component_name: str
    variable: Literal["mass", "volume", "x", "y", "z"]
    nominal: float
    shift: float
    prior_sigma: float
    posterior_sigma: float
    score: float
    """Corrección en unidades de su σ."""


class ShiftOut(BaseModel):
    total: float
    x_m: float | None
    """Posición X equivalente de lo que falta o sobra (None si el total es casi cero)."""
    moment_x: float
    centre_shift_x_m: float
    """Cuánto se mueve en X el centro (CG o CB) con la corrección."""


class ValidationOut(BaseModel):
    net_buoyancy_ok: bool | None
    pitch_ok: bool | None
    within: bool | None
    tolerance_net_buoyancy_kg: float
    tolerance_pitch_deg: float


class AnalysisOut(BaseModel):
    engine_version: str
    environment: schemas.EnvironmentUsed
    comparisons: list[ComparisonOut]
    adjustments: list[AdjustmentOut]
    mass_shift: ShiftOut
    volume_shift: ShiftOut
    chi2_before: float
    chi2_after: float
    explained: bool
    observations_used: int
    validation: ValidationOut
    diagnosis: list[str]


class CorrectedIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    adjustments: list[AdjustmentKey] | None = None
    """Correcciones a aplicar. Si falta, las de |corrección| ≥ 1σ."""


class AdjustmentKey(BaseModel):
    component_id: int
    variable: Literal["mass", "volume", "x", "y", "z"]


CorrectedIn.model_rebuild()


# --- utilidades -------------------------------------------------------------------------------


QUANTITY_LABEL: dict[ident.Quantity, tuple[str, str]] = {
    ident.Quantity.MASS: ("Masa", "kg"),
    ident.Quantity.CG_X: ("CG x", "m"),
    ident.Quantity.CG_Y: ("CG y", "m"),
    ident.Quantity.NET_BUOYANCY: ("Flotabilidad neta", "kg"),
    ident.Quantity.PITCH: ("Cabeceo", "°"),
    ident.Quantity.ROLL: ("Escora", "°"),
    ident.Quantity.BG: ("BG vertical (inclinación)", "m"),
    ident.Quantity.VOLUME: ("Volumen (masa + flotabilidad)", "m³"),
}


def _get_session(session: Session, session_id: int) -> TestSession:
    row = session.get(TestSession, session_id)
    if row is None:
        raise HTTPException(404, "El ensayo no existe")
    return row


def _get_measurement(row: TestSession, measurement_id: int) -> MeasurementRow:
    for m in row.measurements:
        if m.id == measurement_id:
            return m
    raise HTTPException(404, "La medición no existe en este ensayo")


def _data(m: MeasurementRow) -> MeasurementData:
    try:
        return _DATA.validate_python(m.data)
    except ValidationError as exc:  # datos guardados con un formato anterior
        raise HTTPException(500, f"Medición {m.id} con datos no válidos") from exc


def _measurement_out(m: MeasurementRow) -> MeasurementOut:
    return MeasurementOut(
        id=m.id,
        kind=m.kind,
        data=_data(m),
        instrument=m.instrument,
        notes=m.notes,
        created_by=m.created_by,
        created_at=m.created_at,
    )


def _environment(row: TestSession) -> Environment:
    return Environment(water_density_kg_m3=row.water_density_kg_m3, name="Agua del ensayo")


def _analyze(
    row: TestSession, tol_net: float = DEFAULT_TOL_NET_KG, tol_pitch: float = DEFAULT_TOL_PITCH_DEG
) -> ident.Identification:
    if not row.measurements:
        raise InputError("Añade al menos una medición para comparar con el modelo")
    return ident.identify(
        to_physics_config(row.configuration),
        _environment(row),
        [to_physics(_data(m)) for m in row.measurements],
        tolerance_net_buoyancy_kg=tol_net,
        tolerance_pitch_deg=tol_pitch,
    )


def _within(row: TestSession) -> bool | None:
    try:
        return _analyze(row).validation.within
    except (InputError, HTTPException):
        return None


def _summary(row: TestSession, within: bool | None) -> TestSessionSummary:
    config = row.configuration
    return TestSessionSummary(
        id=row.id,
        name=row.name,
        performed_at=row.performed_at,
        operator=row.operator,
        location=row.location,
        configuration_id=config.id,
        configuration_name=config.name,
        rov_id=config.rov_id,
        rov_code=config.rov.code,
        measurement_count=len(row.measurements),
        within_tolerance=within,
    )


def _session_out(row: TestSession) -> TestSessionOut:
    return TestSessionOut(
        **_summary(row, _within(row)).model_dump(),
        water_density_kg_m3=row.water_density_kg_m3,
        water_density_sigma_kg_m3=row.water_density_sigma_kg_m3,
        water_temperature_c=row.water_temperature_c,
        notes=row.notes,
        content_hash=row.content_hash,
        created_by=row.created_by,
        created_at=row.created_at,
        measurements=[_measurement_out(m) for m in row.measurements],
        attachments=[_attachment_out(a) for a in row.attachments],
    )


def _attachment_out(a: Attachment) -> AttachmentOut:
    return AttachmentOut(
        id=a.id,
        sha256=a.sha256,
        filename=a.filename,
        mime=a.mime,
        size_bytes=a.size_bytes,
        caption=a.caption,
        uploaded_by=a.uploaded_by,
        uploaded_at=a.uploaded_at,
    )


def _es(value: float, spec: str) -> str:
    return format(value, spec).replace(".", ",")


_VARIABLE_TEXT = {
    "x": ("a proa", "a popa"),
    "y": ("a babor", "a estribor"),
    "z": ("arriba", "abajo"),
}


def _adjustment_text(a: ident.Adjustment) -> str:
    p = a.parameter
    sigmas = f"{_es(abs(a.score), '.1f')}σ"
    if p.variable == "mass":
        more = "más" if a.shift > 0 else "menos"
        return f"«{p.name}» pesa {_es(abs(a.shift), '.3f')} kg {more} ({sigmas})"
    if p.variable == "volume":
        more = "más" if a.shift > 0 else "menos"
        return f"«{p.name}» desplaza {_es(abs(a.shift) * 1000, '.3f')} L {more} ({sigmas})"
    pos, neg = _VARIABLE_TEXT[p.variable]
    where = pos if a.shift > 0 else neg
    return f"«{p.name}» está {_es(abs(a.shift) * 1000, '.0f')} mm más {where} ({sigmas})"


def _shift_text(
    what: str, centre: str, unit_factor: float, unit: str, s: ident.Shift
) -> str | None:
    """Dónde está la masa o el volumen que falta (o sobra) según las correcciones.

    Si el total es pequeño (< 2 % o < 50 g / 0,05 L), la «posición equivalente» no tiene
    sentido: se describe como un desplazamiento del centro (CG o CB).
    """
    x = s.x
    small = abs(s.total) * unit_factor < 0.05 or abs(s.total) < 0.02 * s.base
    if x is None or small:
        shift_mm = s.centre_shift_x * 1000
        if abs(shift_mm) < 1:
            return None
        side = "a proa" if shift_mm > 0 else "a popa"
        return f"El {centre} real está {_es(abs(shift_mm), '.0f')} mm más {side} que en el modelo."
    more = "más" if s.total > 0 else "menos"
    side = "a proa" if x > 0.02 else "a popa" if x < -0.02 else "cerca del centro"
    return (
        f"Hay {_es(abs(s.total) * unit_factor, '.3f')} {unit} de {what} {more} que en el "
        f"modelo, {side} (x ≈ {_es(x * 1000, '.0f')} mm)."
    )


def _diagnosis(result: ident.Identification) -> list[str]:
    lines: list[str] = []
    fitted = [c for c in result.comparisons if not c.observation.derived]
    significant = [c for c in fitted if c.significant]
    if not significant and result.validation.within is not False:
        lines.append(
            "El modelo coincide con el ensayo dentro de la incertidumbre: ninguna diferencia "
            "supera 2σ."
        )
    for c in significant:
        label, unit = QUANTITY_LABEL[c.observation.quantity]
        factor = 1000.0 if unit == "m" else 1.0
        shown_unit = "mm" if unit == "m" else unit
        sign = "mayor" if c.difference > 0 else "menor"
        amount = _es(abs(c.difference) * factor, ".3g")
        amount = f"{amount}°" if shown_unit == "°" else f"{amount} {shown_unit}"
        lines.append(
            f"{label}: lo medido es {amount} {sign} que el modelo ({_es(abs(c.z), '.1f')}σ)."
        )
    if significant:
        likely = [a for a in result.adjustments if abs(a.score) >= 1][:4]
        if likely:
            lines.append("Lo más probable: " + "; ".join(_adjustment_text(a) for a in likely) + ".")
        else:
            lines.append(
                "Ninguna corrección destaca: la diferencia se reparte entre muchos datos. "
                "Mide primero los componentes con más incertidumbre."
            )
        for text in (
            _shift_text("masa", "CG", 1.0, "kg", result.mass_shift),
            _shift_text("volumen", "CB", 1000.0, "L", result.volume_shift),
        ):
            if text:
                lines.append(text)
        if not result.explained:
            lines.append(
                "Ni con las correcciones más probables se explican todas las mediciones: "
                "revisa las lecturas o si falta algún componente (cables, tornillería, aire "
                "atrapado)."
            )
    v = result.validation
    if not significant and v.within is False:
        wide: list[str] = []
        for c in fitted:
            q = c.observation.quantity
            if q is ident.Quantity.NET_BUOYANCY:
                wide.append(f"flotabilidad ± {_es(2 * c.model_sigma, '.2f')} kg")
            elif q is ident.Quantity.PITCH:
                wide.append(f"cabeceo ± {_es(2 * c.model_sigma, '.1f')}°")
        detail = f" ({', '.join(wide)}, a 2σ)" if wide else ""
        lines.append(
            "Las diferencias superan la tolerancia, pero caben en la incertidumbre del modelo"
            f"{detail}: con estos datos no se puede saber dónde está el error. Mide primero "
            "los componentes que más pesan en la incertidumbre (tarjeta «Qué medir para "
            "reducir la incertidumbre» de la configuración) y repite la comparación."
        )
    if v.within is True:
        lines.append("Dentro de la tolerancia de validación.")
    elif v.within is False:
        lines.append("Fuera de la tolerancia de validación.")
    return lines


# --- endpoints: ensayos -------------------------------------------------------------------------


@router.get("/rovs/{rov_id}/test-sessions", response_model=RovTestsOut)
def rov_test_sessions(rov_id: int, session: SessionDep) -> RovTestsOut:
    _get_rov(session, rov_id)
    rows = session.scalars(
        select(TestSession)
        .join(Configuration)
        .where(Configuration.rov_id == rov_id)
        .order_by(TestSession.performed_at.desc(), TestSession.id.desc())
    ).all()
    summaries = [_summary(r, _within(r)) for r in rows]
    ok_configs = {s.configuration_id for s in summaries if s.within_tolerance}
    return RovTestsOut(
        sessions=summaries,
        validated=len(ok_configs) >= 2,
        validated_configurations=len(ok_configs),
    )


@router.post(
    "/configurations/{config_id}/test-sessions", response_model=TestSessionOut, status_code=201
)
def create_test_session(
    config_id: int, body: TestSessionIn, session: SessionDep, user: UserDep
) -> TestSessionOut:
    """Nuevo ensayo. La configuración ensayada queda congelada (spec §2.8 y §3)."""
    config = _get_config(session, config_id)
    freeze(session, config, user, reason="ensayo")
    row = TestSession(
        configuration_id=config.id,
        content_hash=configuration_content_hash(config) or "",
        created_by=user,
        **body.model_dump(),
    )
    session.add(row)
    _commit(session, flush_only=True)
    _audit(session, user, "test_session", row.id, "create", {"name": row.name}, config.id)
    _commit(session)
    session.refresh(row)
    return _session_out(row)


@router.get("/test-sessions/{session_id}", response_model=TestSessionOut)
def get_test_session(session_id: int, session: SessionDep) -> TestSessionOut:
    return _session_out(_get_session(session, session_id))


@router.patch("/test-sessions/{session_id}", response_model=TestSessionOut)
def update_test_session(
    session_id: int, body: TestSessionPatch, session: SessionDep, user: UserDep
) -> TestSessionOut:
    row = _get_session(session, session_id)
    values = body.model_dump(exclude_unset=True)
    changes: dict[str, Any] = {}
    for k, v in values.items():
        if getattr(row, k) != v:
            changes[k] = [getattr(row, k), v]
            setattr(row, k, v)
    if changes:
        _audit(session, user, "test_session", row.id, "update", changes, row.configuration_id)
    _commit(session)
    return _session_out(row)


@router.delete("/test-sessions/{session_id}", status_code=204)
def delete_test_session(
    session_id: int, request: Request, session: SessionDep, user: UserDep
) -> Response:
    """Borra el ensayo y sus mediciones. La configuración sigue congelada."""
    row = _get_session(session, session_id)
    _audit(
        session, user, "test_session", row.id, "delete", {"name": row.name}, row.configuration_id
    )
    shas = {a.sha256 for a in row.attachments}
    session.delete(row)
    _commit(session)
    _remove_unused_files(request, session, shas)
    return Response(status_code=204)


@router.post(
    "/test-sessions/{session_id}/measurements", response_model=MeasurementOut, status_code=201
)
def add_measurement(
    session_id: int, body: MeasurementIn, session: SessionDep, user: UserDep
) -> MeasurementOut:
    row = _get_session(session, session_id)
    order = max((m.sort_order for m in row.measurements), default=-1) + 1
    m = MeasurementRow(
        sort_order=order,
        kind=body.data.kind,
        data=body.data.model_dump(mode="json"),
        instrument=body.instrument,
        notes=body.notes,
        created_by=user,
    )
    row.measurements.append(m)
    _commit(session, flush_only=True)
    _audit(
        session, user, "measurement", m.id, "create",
        {"session_id": row.id, "kind": m.kind, "data": m.data}, row.configuration_id,
    )  # fmt: skip
    _commit(session)
    return _measurement_out(m)


@router.patch(
    "/test-sessions/{session_id}/measurements/{measurement_id}", response_model=MeasurementOut
)
def update_measurement(
    session_id: int,
    measurement_id: int,
    body: MeasurementPatch,
    session: SessionDep,
    user: UserDep,
) -> MeasurementOut:
    row = _get_session(session, session_id)
    m = _get_measurement(row, measurement_id)
    before = {"data": m.data, "instrument": m.instrument, "notes": m.notes}
    if body.data is not None:
        if body.data.kind != m.kind:
            raise HTTPException(422, "No se puede cambiar el tipo de una medición")
        m.data = body.data.model_dump(mode="json")
    if body.instrument is not None:
        m.instrument = body.instrument
    if body.notes is not None:
        m.notes = body.notes
    after = {"data": m.data, "instrument": m.instrument, "notes": m.notes}
    changes = {k: [before[k], v] for k, v in after.items() if before[k] != v}
    if changes:
        _audit(session, user, "measurement", m.id, "update", changes, row.configuration_id)
    _commit(session)
    return _measurement_out(m)


@router.delete("/test-sessions/{session_id}/measurements/{measurement_id}", status_code=204)
def delete_measurement(
    session_id: int, measurement_id: int, session: SessionDep, user: UserDep
) -> Response:
    row = _get_session(session, session_id)
    m = _get_measurement(row, measurement_id)
    _audit(
        session, user, "measurement", m.id, "delete",
        {"session_id": row.id, "kind": m.kind, "data": m.data}, row.configuration_id,
    )  # fmt: skip
    row.measurements.remove(m)
    _commit(session)
    return Response(status_code=204)


# --- endpoints: análisis -------------------------------------------------------------------------


@router.get("/test-sessions/{session_id}/analysis", response_model=AnalysisOut)
def analysis(
    session_id: int,
    session: SessionDep,
    tol_net_kg: Annotated[float, Query(gt=0)] = DEFAULT_TOL_NET_KG,
    tol_pitch_deg: Annotated[float, Query(gt=0)] = DEFAULT_TOL_PITCH_DEG,
) -> AnalysisOut:
    row = _get_session(session, session_id)
    try:
        if not row.measurements:
            raise InputError("Añade al menos una medición para comparar con el modelo")
        return analysis_out(
            to_physics_config(row.configuration),
            _environment(row),
            [_data(m) for m in row.measurements],
            [m.id for m in row.measurements],
            [c.id for c in row.configuration.components],
            tol_net_kg,
            tol_pitch_deg,
        )
    except InputError as exc:
        raise HTTPException(422, str(exc)) from exc


def analysis_out(
    config: RovConfiguration,
    env: Environment,
    data: list[MeasurementData],
    measurement_ids: list[int],
    component_ids: list[int],
    tol_net_kg: float = DEFAULT_TOL_NET_KG,
    tol_pitch_deg: float = DEFAULT_TOL_PITCH_DEG,
) -> AnalysisOut:
    """Modelo frente a medido a partir solo de entradas (lo usa también el informe)."""
    result = ident.identify(
        config,
        env,
        [to_physics(d) for d in data],
        tolerance_net_buoyancy_kg=tol_net_kg,
        tolerance_pitch_deg=tol_pitch_deg,
    )
    comparisons = [
        ComparisonOut(
            quantity=c.observation.quantity,
            label=QUANTITY_LABEL[c.observation.quantity][0],
            unit=QUANTITY_LABEL[c.observation.quantity][1],
            measurement_id=measurement_ids[c.observation.measurement],
            measured=c.observation.value,
            measured_sigma=c.observation.sigma,
            model=c.model,
            model_sigma=c.model_sigma,
            difference=c.difference,
            z=c.z,
            significant=c.significant,
            adjusted_model=c.adjusted_model,
            derived=c.observation.derived,
            with_added_items=bool(c.observation.items) or c.observation.incline_mass is not None,
        )
        for c in result.comparisons
    ]
    adjustments = [
        AdjustmentOut(
            component_id=component_ids[a.parameter.component],
            component_name=a.parameter.name,
            variable=a.parameter.variable,  # type: ignore[arg-type]
            nominal=a.parameter.nominal,
            shift=a.shift,
            prior_sigma=a.parameter.sigma,
            posterior_sigma=a.posterior_sigma,
            score=a.score,
        )
        for a in result.adjustments
        if abs(a.score) >= MIN_SCORE_SHOWN
    ][:MAX_ADJUSTMENTS_SHOWN]
    v = result.validation
    return AnalysisOut(
        engine_version=ENGINE_VERSION,
        environment=schemas.EnvironmentUsed(
            name=env.name,
            water_density_kg_m3=env.water_density_kg_m3,
            gravity_m_s2=env.gravity_m_s2,
        ),
        comparisons=comparisons,
        adjustments=adjustments,
        mass_shift=ShiftOut(
            total=result.mass_shift.total,
            x_m=result.mass_shift.x,
            moment_x=result.mass_shift.moment_x,
            centre_shift_x_m=result.mass_shift.centre_shift_x,
        ),
        volume_shift=ShiftOut(
            total=result.volume_shift.total,
            x_m=result.volume_shift.x,
            moment_x=result.volume_shift.moment_x,
            centre_shift_x_m=result.volume_shift.centre_shift_x,
        ),
        chi2_before=result.chi2_before,
        chi2_after=result.chi2_after,
        explained=result.explained,
        observations_used=result.observations_used,
        validation=ValidationOut(
            net_buoyancy_ok=v.net_buoyancy_ok,
            pitch_ok=v.pitch_ok,
            within=v.within,
            tolerance_net_buoyancy_kg=tol_net_kg,
            tolerance_pitch_deg=tol_pitch_deg,
        ),
        diagnosis=_diagnosis(result),
    )


@router.post(
    "/test-sessions/{session_id}/corrected-configuration",
    response_model=schemas.ConfigurationOut,
    status_code=201,
)
def corrected_configuration(
    session_id: int, body: CorrectedIn, session: SessionDep, user: UserDep
) -> schemas.ConfigurationOut:
    """Versión en borrador con las correcciones de la identificación (marcadas como estimadas)."""
    row = _get_session(session, session_id)
    try:
        result = _analyze(row)
    except InputError as exc:
        raise HTTPException(422, str(exc)) from exc
    source = row.configuration
    rows = source.components
    if body.adjustments is None:
        chosen = [a for a in result.adjustments if abs(a.score) >= 1]
    else:
        wanted = {(k.component_id, k.variable) for k in body.adjustments}
        chosen = [
            a
            for a in result.adjustments
            if (rows[a.parameter.component].id, a.parameter.variable) in wanted
        ]
    if not chosen:
        raise HTTPException(422, "No hay correcciones que aplicar")
    corrected = ident.apply_adjustments(to_physics_config(source), chosen)

    child = derive_copy(
        session,
        source,
        body.name,
        f"Corregida con el ensayo «{row.name}» ({row.performed_at:%d/%m/%Y}). "
        "Los valores corregidos son una inferencia: confírmalos midiendo.",
        user,
    )
    touched: dict[int, list[str]] = {}
    for a in chosen:
        touched.setdefault(a.parameter.component, []).append(_adjustment_text(a))
    for index, texts in touched.items():
        c = corrected.components[index]
        target = child.components[index]
        values: dict[str, Any] = {
            "mass_kg": c.mass_kg,
            "volume_m3": c.volume_m3,
            "cg_m": c.cg_m,
            "cb_m": c.cb_m,
        }
        variables = {a.parameter.variable for a in chosen if a.parameter.component == index}
        if "mass" in variables:
            values["mass_source"] = "estimated"
        if "volume" in variables:
            values["volume_source"] = "estimated"
        if variables & {"x", "y", "z"}:
            values["position_source"] = "estimated"
        apply_component_fields(target, values)
        note = f"Corregido por el ensayo «{row.name}»: " + "; ".join(texts) + "."
        target.notes = f"{target.notes} {note}".strip()
    _commit(session, flush_only=True)
    _audit(
        session, user, "configuration", child.id, "corrected",
        {"parent_id": source.id, "test_session_id": row.id,
         "adjustments": [[rows[a.parameter.component].name, a.parameter.variable, a.shift]
                         for a in chosen]},
        child.id,
    )  # fmt: skip
    _commit(session)
    session.refresh(child)
    return _config_out(child)


# --- adjuntos ------------------------------------------------------------------------------------


def attachment_store(request: Request) -> AttachmentStore:
    store: AttachmentStore | None = request.app.state.attachments
    if store is None:
        raise HTTPException(503, "Este servidor no tiene carpeta de adjuntos")
    return store


def _remove_unused_files(request: Request, session: Session, shas: set[str]) -> None:
    store: AttachmentStore | None = request.app.state.attachments
    if store is not None:
        for sha in unreferenced(session, shas):
            store.delete(sha)


def _get_attachment(session: Session, attachment_id: int) -> Attachment:
    row = session.get(Attachment, attachment_id)
    if row is None:
        raise HTTPException(404, "El adjunto no existe")
    return row


@router.post(
    "/test-sessions/{session_id}/attachments", response_model=AttachmentOut, status_code=201
)
async def upload_attachment(
    session_id: int,
    request: Request,
    file: UploadFile,
    session: SessionDep,
    user: UserDep,
    caption: Annotated[str, Form()] = "",
) -> AttachmentOut:
    """Foto, vídeo o documento del ensayo (hasta 500 MB). Se guarda una vez por contenido."""
    row = _get_session(session, session_id)
    store = attachment_store(request)

    async def chunks() -> AsyncIterator[bytes]:
        while chunk := await file.read(1024 * 1024):
            yield chunk

    try:
        stored = await store.put_stream(chunks(), MAX_ATTACHMENT_MB * 1024 * 1024)
    except TooLargeError as exc:
        raise HTTPException(413, str(exc)) from exc
    except (AttachmentError, OSError) as exc:
        raise HTTPException(500, f"No se ha podido guardar el adjunto: {exc}") from exc
    filename = Path(file.filename or "adjunto").name[:255]
    mime = file.content_type or mimetypes.guess_type(filename)[0] or "application/octet-stream"
    if mime == "application/octet-stream":
        mime = mimetypes.guess_type(filename)[0] or mime
    a = Attachment(
        sha256=stored.sha256,
        filename=filename,
        mime=mime[:100],
        size_bytes=stored.size_bytes,
        caption=caption,
        uploaded_by=user,
    )
    row.attachments.append(a)
    _commit(session, flush_only=True)
    _audit(
        session, user, "attachment", a.id, "create",
        {"session_id": row.id, "filename": filename, "sha256": stored.sha256},
        row.configuration_id,
    )  # fmt: skip
    _commit(session)
    return _attachment_out(a)


@router.get("/attachments/{attachment_id}/file", response_class=FileResponse)
def attachment_file(attachment_id: int, request: Request, session: SessionDep) -> FileResponse:
    a = _get_attachment(session, attachment_id)
    return file_response(attachment_store(request), a.sha256, a.filename, a.mime)


def file_response(store: AttachmentStore, sha256: str, filename: str, mime: str) -> FileResponse:
    path = store.path(sha256)
    if not path.is_file():
        raise HTTPException(404, "Falta el fichero del adjunto en la carpeta de datos")
    inline = mime.startswith(("image/", "video/")) or mime == "application/pdf"
    return FileResponse(
        path,
        media_type=mime,
        filename=filename,
        content_disposition_type="inline" if inline else "attachment",
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )


@router.patch("/attachments/{attachment_id}", response_model=AttachmentOut)
def update_attachment(
    attachment_id: int, body: AttachmentPatch, session: SessionDep, user: UserDep
) -> AttachmentOut:
    a = _get_attachment(session, attachment_id)
    if a.caption != body.caption:
        row = _get_session(session, a.test_session_id)
        _audit(
            session, user, "attachment", a.id, "update",
            {"session_id": row.id, "caption": [a.caption, body.caption]}, row.configuration_id,
        )  # fmt: skip
        a.caption = body.caption
        _commit(session)
    return _attachment_out(a)


@router.delete("/attachments/{attachment_id}", status_code=204)
def delete_attachment(
    attachment_id: int, request: Request, session: SessionDep, user: UserDep
) -> Response:
    a = _get_attachment(session, attachment_id)
    row = _get_session(session, a.test_session_id)
    _audit(
        session, user, "attachment", a.id, "delete",
        {"session_id": row.id, "filename": a.filename, "sha256": a.sha256},
        row.configuration_id,
    )  # fmt: skip
    row.attachments.remove(a)
    _commit(session)
    _remove_unused_files(request, session, {a.sha256})
    return Response(status_code=204)
