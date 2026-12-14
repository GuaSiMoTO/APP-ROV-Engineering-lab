"""Balance hidrostático, centros, actitud de reposo y estabilidad.

Referencia: docs/especificacion/02-modelo-fisico.md (§2.2 a §2.6).

Hipótesis del cálculo de actitud: ROV totalmente sumergido, rígido, sin superficies
libres internas. Con ellas el CB es fijo en el marco del ROV y la actitud de equilibrio
es aquella en la que el vector CG→P apunta hacia arriba, siendo P el punto de aplicación
de la resultante de las fuerzas verticales no gravitatorias (empuje + cargas externas).
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

from rovlab.physics.hashing import input_hash
from rovlab.physics.model import (
    Component,
    DisplacementType,
    Environment,
    InputError,
    RovConfiguration,
    Vec3,
)
from rovlab.physics.notices import Notice, Severity
from rovlab.physics.version import ENGINE_VERSION

# Tolerancia geométrica (1 µm). Por debajo, CG y P se consideran coincidentes (equilibrio
# indiferente) y una altura de P sobre el CG se considera nula (no hay estabilidad). Evita
# que el redondeo de coma flotante convierta "vuelca" en "escora 90°".
COINCIDENT_CENTRES_M = 1e-6
# Rango habitual de densidad del agua (dulce caliente ... mar profunda).
WATER_DENSITY_RANGE = (990.0, 1050.0)


@dataclass(frozen=True, slots=True)
class Attitude:
    """Actitud de equilibrio en términos náuticos (sin signos ambiguos en la interfaz)."""

    bow_up_rad: float
    heel_starboard_rad: float

    @property
    def bow_up_deg(self) -> float:
        return math.degrees(self.bow_up_rad)

    @property
    def heel_starboard_deg(self) -> float:
        return math.degrees(self.heel_starboard_rad)


@dataclass(frozen=True, slots=True)
class Contribution:
    """Aportación de un componente o carga externa al balance, en posición nivelada.

    Los momentos se toman respecto al CG del conjunto. Su suma es el momento que
    hace cabecear/escorar al ROV cuando está nivelado:
    pitch > 0 levanta la proa, heel > 0 escora a estribor.
    """

    name: str
    group: str
    mass_kg: float
    volume_m3: float
    net_buoyancy_kg: float
    pitch_moment_nm: float
    heel_moment_nm: float


@dataclass(frozen=True, slots=True)
class HydrostaticResult:
    engine_version: str
    input_hash: str
    environment: Environment
    total_mass_kg: float
    displaced_volume_m3: float
    buoyancy_n: float
    weight_n: float
    external_force_n: float
    net_force_n: float
    net_buoyancy_kg: float
    """Flotabilidad neta en kg equivalentes: F_net / g (= ρ·V − m sin cargas externas)."""
    cg_m: Vec3
    cb_m: Vec3
    cb_minus_cg_m: Vec3
    bg_m: float
    effective_offset_m: Vec3 | None
    """CG→P incluyendo cargas externas. None si las fuerzas hacia arriba no son positivas."""
    attitude: Attitude | None
    righting_stiffness_nm_per_rad: float | None
    contributions: tuple[Contribution, ...]
    notices: tuple[Notice, ...]


# --- utilidades vectoriales mínimas -------------------------------------------------


def _sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _weighted_centre(weights: Iterable[float], points: Iterable[Vec3]) -> Vec3:
    total = sx = sy = sz = 0.0
    for w, p in zip(weights, points, strict=True):
        total += w
        sx += w * p[0]
        sy += w * p[1]
        sz += w * p[2]
    return (sx / total, sy / total, sz / total)


def _norm(v: Vec3) -> float:
    return math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2)


# --- física ------------------------------------------------------------------------


def equilibrium_attitude(offset_m: Vec3) -> Attitude | None:
    """Actitud en la que el vector CG→P (marco del ROV) queda vertical hacia arriba.

    Usa ángulos de Euler ZYX (guiñada irrelevante): primero escora y luego cabeceo.
    Devuelve None si no hay equilibrio estable cerca de la posición normal
    (P no está por encima del CG) o si los centros coinciden.
    """
    dx, dy, dz = offset_m
    if _norm(offset_m) < COINCIDENT_CENTRES_M or dz <= COINCIDENT_CENTRES_M:
        return None
    heel_starboard = math.atan2(dy, dz)
    bow_up = math.atan2(dx, math.hypot(dy, dz))
    return Attitude(bow_up_rad=bow_up, heel_starboard_rad=heel_starboard)


def righting_moment_curve(
    result: HydrostaticResult, angles_deg: Iterable[float]
) -> list[tuple[float, float]]:
    """Momento restaurador M(α) = K·sin α para inclinaciones α desde el equilibrio."""
    k = result.righting_stiffness_nm_per_rad
    if k is None:
        return []
    return [(a, k * math.sin(math.radians(a))) for a in angles_deg]


def compute(
    config: RovConfiguration,
    environment: Environment,
    *,
    bg_min_m: float | None = None,
) -> HydrostaticResult:
    """Calcula el balance hidrostático completo de una configuración."""
    installed = [c for c in config.components if c.installed]
    if not installed:
        raise InputError("No hay componentes instalados en la configuración")

    rho = environment.water_density_kg_m3
    g = environment.gravity_m_s2
    notices: list[Notice] = []

    masses = [c.quantity * c.mass_kg for c in installed]
    volumes = [c.quantity * c.volume_m3 for c in installed]
    total_mass = math.fsum(masses)
    total_volume = math.fsum(volumes)
    if total_mass <= 0:
        raise InputError("La masa total debe ser mayor que cero")
    if total_volume <= 0:
        raise InputError("El volumen desplazado total debe ser mayor que cero")

    cg = _weighted_centre(masses, (c.cg_m for c in installed))
    cb = _weighted_centre(volumes, (c.effective_cb_m for c in installed))
    d = _sub(cb, cg)

    buoyancy = rho * g * total_volume
    weight = total_mass * g
    loads = config.external_loads
    external_force = math.fsum(load.force_z_n for load in loads)
    net_force = buoyancy - weight + external_force

    # Resultante de fuerzas verticales no gravitatorias y su punto de aplicación P.
    upward = buoyancy + external_force
    effective_offset: Vec3 | None = None
    attitude: Attitude | None = None
    stiffness: float | None = None
    if upward > 0:
        p = _weighted_centre(
            [buoyancy, *(load.force_z_n for load in loads)],
            [cb, *(load.point_m for load in loads)],
        )
        effective_offset = _sub(p, cg)
        attitude = equilibrium_attitude(effective_offset)
        offset_len = _norm(effective_offset)
        if offset_len < COINCIDENT_CENTRES_M:
            notices.append(
                Notice(
                    "indifferent_equilibrium",
                    Severity.WARNING,
                    "CB y CG coinciden: equilibrio indiferente, la actitud no está definida.",
                )
            )
        elif effective_offset[2] <= COINCIDENT_CENTRES_M:
            notices.append(
                Notice(
                    "unstable",
                    Severity.CRITICAL,
                    "El CB no está por encima del CG: el ROV vuelca "
                    "(no hay equilibrio estable cerca de la posición normal).",
                )
            )
        else:
            stiffness = upward * offset_len
            if bg_min_m is not None and offset_len < bg_min_m:
                notices.append(
                    Notice(
                        "bg_below_minimum",
                        Severity.WARNING,
                        f"BG = {offset_len * 1000:.1f} mm es menor que el mínimo "
                        f"exigido ({bg_min_m * 1000:.1f} mm).",
                    )
                )
    else:
        notices.append(
            Notice(
                "no_upward_force",
                Severity.CRITICAL,
                "El empuje más las cargas externas no es positivo: "
                "no se puede determinar la actitud.",
            )
        )

    contributions = _contributions(installed, config, cg, rho, g)
    notices.extend(_hypothesis_notices(config, environment))

    return HydrostaticResult(
        engine_version=ENGINE_VERSION,
        input_hash=input_hash(config, environment),
        environment=environment,
        total_mass_kg=total_mass,
        displaced_volume_m3=total_volume,
        buoyancy_n=buoyancy,
        weight_n=weight,
        external_force_n=external_force,
        net_force_n=net_force,
        net_buoyancy_kg=net_force / g,
        cg_m=cg,
        cb_m=cb,
        cb_minus_cg_m=d,
        bg_m=_norm(d),
        effective_offset_m=effective_offset,
        attitude=attitude,
        righting_stiffness_nm_per_rad=stiffness,
        contributions=contributions,
        notices=tuple(notices),
    )


def _contributions(
    installed: list[Component],
    config: RovConfiguration,
    cg: Vec3,
    rho: float,
    g: float,
) -> tuple[Contribution, ...]:
    out: list[Contribution] = []
    for c in installed:
        m = c.quantity * c.mass_kg
        v = c.quantity * c.volume_m3
        up = rho * v * g
        down = m * g
        rb, rg = c.effective_cb_m, c.cg_m
        out.append(
            Contribution(
                name=c.name,
                group=c.group,
                mass_kg=m,
                volume_m3=v,
                net_buoyancy_kg=rho * v - m,
                pitch_moment_nm=up * (rb[0] - cg[0]) - down * (rg[0] - cg[0]),
                heel_moment_nm=up * (rb[1] - cg[1]) - down * (rg[1] - cg[1]),
            )
        )
    for load in config.external_loads:
        f = load.force_z_n
        out.append(
            Contribution(
                name=load.name,
                group="carga externa",
                mass_kg=0.0,
                volume_m3=0.0,
                net_buoyancy_kg=f / g,
                pitch_moment_nm=f * (load.point_m[0] - cg[0]),
                heel_moment_nm=f * (load.point_m[1] - cg[1]),
            )
        )
    return tuple(out)


def _hypothesis_notices(config: RovConfiguration, env: Environment) -> list[Notice]:
    notices: list[Notice] = []
    excluded = [c for c in config.components if not c.installed]
    if excluded:
        notices.append(
            Notice(
                "components_not_installed",
                Severity.INFO,
                f"{len(excluded)} componente(s) no instalado(s) excluido(s) del cálculo.",
            )
        )
    for c in config.components:
        if not c.installed:
            continue
        if c.displacement_type is DisplacementType.TRAPPED_AIR:
            notices.append(
                Notice(
                    "trapped_air",
                    Severity.WARNING,
                    "Hay aire atrapado: su volumen puede variar y desplazarse; "
                    "la actitud calculada es solo orientativa.",
                    c.name,
                )
            )
        if c.cb_m is None and c.displacement_type in (
            DisplacementType.WATERTIGHT,
            DisplacementType.FOAM,
        ):
            notices.append(
                Notice(
                    "cb_defaults_to_cg",
                    Severity.WARNING,
                    "No se ha indicado el centro de volumen; se usa el CG. En carcasas "
                    "y espumas suelen ser distintos.",
                    c.name,
                )
            )
    if config.external_loads:
        notices.append(
            Notice(
                "external_loads",
                Severity.INFO,
                "La flotabilidad neta y la actitud incluyen las cargas externas declaradas.",
            )
        )
    lo, hi = WATER_DENSITY_RANGE
    if not lo <= env.water_density_kg_m3 <= hi:
        notices.append(
            Notice(
                "unusual_water_density",
                Severity.WARNING,
                f"Densidad del agua {env.water_density_kg_m3:g} kg/m³ fuera del rango "
                f"habitual ({lo:g}-{hi:g} kg/m³). ¿Unidades correctas?",
            )
        )
    return notices
