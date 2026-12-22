"""Esquemas de la API (Pydantic v2). Unidades SI; la interfaz convierte para mostrar."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from rovlab.db.models import ConfigurationStatus
from rovlab.physics import DisplacementType, InputError, Severity, Source
from rovlab.physics.model import validate_compression

Vec3 = tuple[float, float, float]


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- ROV ------------------------------------------------------------------------------


class RovIn(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    rov_type: str = ""
    notes: str = ""
    frame_origin_description: str = ""
    working_depth_m: float | None = Field(default=None, ge=0, le=11_000)


class RovPatch(BaseModel):
    code: str | None = Field(default=None, min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    rov_type: str | None = None
    notes: str | None = None
    frame_origin_description: str | None = None
    working_depth_m: float | None = Field(default=None, ge=0, le=11_000)
    """`null` la quita."""


class ConfigurationSummary(_Out):
    id: int
    rov_id: int
    name: str
    parent_id: int | None
    status: ConfigurationStatus
    notes: str
    created_by: str
    created_at: datetime
    updated_at: datetime
    frozen_at: datetime | None
    component_count: int = 0


class RovOut(_Out):
    id: int
    code: str
    name: str
    rov_type: str
    notes: str
    frame_origin_description: str
    working_depth_m: float | None = None
    created_at: datetime
    updated_at: datetime
    configurations: list[ConfigurationSummary] = []


# --- componentes y cargas ----------------------------------------------------------------


CompressionCurve = list[tuple[float, float]]
"""Curva de compresión: [[profundidad m, volumen / volumen en superficie], ...]."""


def _valid_curve(v: CompressionCurve | None) -> CompressionCurve | None:
    if v is None:
        return None
    try:
        validate_compression(tuple(v), "Curva de compresión")
    except InputError as exc:
        raise ValueError(str(exc)) from exc
    return v


class ComponentFields(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    category: str = ""
    group: str = ""
    installed: bool = True
    quantity: int = Field(default=1, ge=1)
    mass_kg: float = Field(ge=0)
    mass_source: Source
    mass_sigma_kg: float | None = Field(default=None, ge=0)
    displacement_type: DisplacementType
    volume_m3: float = Field(ge=0)
    volume_source: Source
    volume_sigma_m3: float | None = Field(default=None, ge=0)
    cg_m: Vec3
    cb_m: Vec3 | None = None
    position_source: Source | None = None
    position_sigma_m: float | None = Field(default=None, ge=0)
    compression: CompressionCurve | None = None
    notes: str = ""

    @field_validator("compression")
    @classmethod
    def _check_curve(cls, v: CompressionCurve | None) -> CompressionCurve | None:
        return _valid_curve(v)


class ComponentIn(ComponentFields):
    sort_order: int | None = None


class ComponentPatch(BaseModel):
    """Solo se cambian los campos enviados; `cb_m: null` vuelve a «CB = CG»."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    category: str | None = None
    group: str | None = None
    installed: bool | None = None
    quantity: int | None = Field(default=None, ge=1)
    mass_kg: float | None = Field(default=None, ge=0)
    mass_source: Source | None = None
    mass_sigma_kg: float | None = Field(default=None, ge=0)
    displacement_type: DisplacementType | None = None
    volume_m3: float | None = Field(default=None, ge=0)
    volume_source: Source | None = None
    volume_sigma_m3: float | None = Field(default=None, ge=0)
    cg_m: Vec3 | None = None
    cb_m: Vec3 | None = None
    position_source: Source | None = None
    position_sigma_m: float | None = Field(default=None, ge=0)
    compression: CompressionCurve | None = None
    """`null` quita la curva."""
    notes: str | None = None
    sort_order: int | None = None

    @field_validator("compression")
    @classmethod
    def _check_curve(cls, v: CompressionCurve | None) -> CompressionCurve | None:
        return _valid_curve(v)


class ComponentOut(ComponentFields):
    id: int
    sort_order: int
    shape_sha256: str | None = None
    """Forma para la flotación en superficie (se importa del .rovformas de importar-step)."""
    mesh_sha256: str | None = None
    """Malla del CAD para el visor 3D (viene en el mismo .rovformas, si se generó con ella)."""


class ExternalLoadFields(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    force_z_n: float
    point_m: Vec3
    source: Source | None = None
    notes: str = ""


class ExternalLoadPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    force_z_n: float | None = None
    point_m: Vec3 | None = None
    source: Source | None = None
    notes: str | None = None


class ExternalLoadOut(ExternalLoadFields):
    id: int
    sort_order: int


# --- configuraciones ---------------------------------------------------------------------


class ConfigurationIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    notes: str = ""


class ConfigurationPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    notes: str | None = None


class DeriveIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    notes: str = ""


class ConfigurationOut(ConfigurationSummary):
    rov_code: str
    rov_name: str
    content_hash: str | None
    components: list[ComponentOut]
    external_loads: list[ExternalLoadOut]


# --- entorno y resultados ------------------------------------------------------------------


class EnvironmentOut(_Out):
    id: int
    name: str
    water_density_kg_m3: float
    gravity_m_s2: float
    notes: str


class NoticeOut(BaseModel):
    code: str
    severity: Severity
    message: str
    subject: str | None = None


class AttitudeOut(BaseModel):
    bow_up_deg: float
    heel_starboard_deg: float


class ContributionOut(BaseModel):
    component_id: int | None
    load_id: int | None
    name: str
    group: str
    mass_kg: float
    volume_m3: float
    net_buoyancy_kg: float
    pitch_moment_nm: float
    heel_moment_nm: float


class EnvironmentUsed(BaseModel):
    name: str
    water_density_kg_m3: float
    gravity_m_s2: float


class ResultOut(BaseModel):
    engine_version: str
    input_hash: str
    environment: EnvironmentUsed
    depth_m: float = 0.0
    """Profundidad a la que se ha calculado (compresión de espumas y carcasas)."""
    total_mass_kg: float
    displaced_volume_m3: float
    buoyancy_n: float
    weight_n: float
    external_force_n: float
    net_force_n: float
    net_buoyancy_kg: float
    cg_m: Vec3
    cb_m: Vec3
    cb_minus_cg_m: Vec3
    bg_m: float
    effective_offset_m: Vec3 | None
    attitude: AttitudeOut | None
    righting_stiffness_nm_per_rad: float | None
    contributions: list[ContributionOut]
    notices: list[NoticeOut]
    quality_notices: list[NoticeOut]


class BandOut(BaseModel):
    """Valor nominal, σ y percentiles 2,5 y 97,5 de las muestras."""

    nominal: float
    sigma: float
    p2_5: float
    p97_5: float


class SensitivityOut(BaseModel):
    component_id: int | None
    name: str
    variable: Literal["mass", "volume", "position"]
    net_buoyancy_share: float
    pitch_share: float


class UsedSigmaOut(BaseModel):
    component_id: int | None
    name: str
    mass_kg: float
    volume_m3: float
    position_m: float
    mass_default: bool
    volume_default: bool
    position_default: bool


class UncertaintyOut(BaseModel):
    samples: int
    seed: int
    net_buoyancy_kg: BandOut
    cg_m: tuple[BandOut, BandOut, BandOut]
    cb_m: tuple[BandOut, BandOut, BandOut]
    bg_m: BandOut
    bow_up_deg: BandOut | None
    heel_starboard_deg: BandOut | None
    unstable_fraction: float
    buoyancy_inconclusive: bool
    pitch_sign_inconclusive: bool
    heel_sign_inconclusive: bool
    sensitivity: list[SensitivityOut]
    sigmas: list[UsedSigmaOut]


# --- importación ----------------------------------------------------------------------------


class ImportIssueOut(BaseModel):
    level: str
    message: str
    line: int | None


class ImportPreviewOut(BaseModel):
    ok: bool
    issues: list[ImportIssueOut]
    components: list[ComponentFields]
    external_loads: list[ExternalLoadFields]
    result: ResultOut | None


class AuditEventOut(_Out):
    id: int
    at: datetime
    user: str
    entity: str
    entity_id: int
    action: str
    diff: dict[str, object]
