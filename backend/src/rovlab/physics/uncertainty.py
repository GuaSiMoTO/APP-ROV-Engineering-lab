"""Propagación de incertidumbre por Monte Carlo y sensibilidad (spec §2.9).

Cada masa, volumen y posición tiene una σ: la del componente o, si no la trae, una por
defecto según la fuente del dato. Se muestrean N configuraciones (semilla fija, para que el
mismo cálculo dé siempre las mismas bandas) y se repite el cálculo hidrostático de forma
vectorizada. Los resultados se dan como valor nominal ± 2σ.

Hipótesis de muestreo:
- Las variables de componentes distintos son independientes.
- Las unidades de un mismo componente (`quantity` > 1) varían juntas: es conservador y
  modela el caso típico (misma pieza, mismo error de catálogo o de medida).
- Un desplazamiento de posición mueve juntos el CG y el CB del componente.
- La densidad del agua, la gravedad y las cargas externas se toman como exactas.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

import numpy as np
from numpy.typing import NDArray

from rovlab.physics.hydrostatics import COINCIDENT_CENTRES_M
from rovlab.physics.model import Component, Environment, InputError, RovConfiguration, Source

DEFAULT_SAMPLES = 10_000
DEFAULT_SEED = 20261221
Z_2SIGMA = 2.0

Float = NDArray[np.float64]


@dataclass(frozen=True, slots=True)
class DefaultSigmas:
    """σ por defecto según la fuente del dato: relativas para masa y volumen, absolutas
    (m) para la posición. `mass_floor_kg` evita σ nulas en piezas muy ligeras."""

    mass_rel: Mapping[Source, float] = field(
        default_factory=lambda: {
            Source.MEASURED: 0.005,
            Source.CAD: 0.03,
            Source.SOLIDWORKS: 0.03,
            Source.OPENSCAD: 0.03,
            Source.MANUFACTURER: 0.05,
            Source.ESTIMATED: 0.20,
        }
    )
    volume_rel: Mapping[Source, float] = field(
        default_factory=lambda: {
            Source.MEASURED: 0.02,
            Source.CAD: 0.01,
            Source.SOLIDWORKS: 0.01,
            Source.OPENSCAD: 0.02,
            Source.MANUFACTURER: 0.05,
            Source.ESTIMATED: 0.20,
        }
    )
    position_m: Mapping[Source | None, float] = field(
        default_factory=lambda: {
            Source.MEASURED: 0.005,
            Source.CAD: 0.002,
            Source.SOLIDWORKS: 0.002,
            Source.OPENSCAD: 0.005,
            Source.MANUFACTURER: 0.010,
            Source.ESTIMATED: 0.020,
            None: 0.010,
        }
    )
    mass_floor_kg: float = 0.001


DEFAULT_SIGMAS = DefaultSigmas()


class Variable(StrEnum):
    MASS = "mass"
    VOLUME = "volume"
    POSITION = "position"


@dataclass(frozen=True, slots=True)
class UsedSigma:
    """σ aplicadas a un componente (por unidad) y si salen de la tabla por defecto."""

    name: str
    mass_kg: float
    volume_m3: float
    position_m: float
    mass_default: bool
    volume_default: bool
    position_default: bool


@dataclass(frozen=True, slots=True)
class Band:
    """Valor nominal (cálculo determinista) y dispersión de las muestras."""

    nominal: float
    sigma: float
    p2_5: float
    p97_5: float

    @property
    def low(self) -> float:
        return self.nominal - Z_2SIGMA * self.sigma

    @property
    def high(self) -> float:
        return self.nominal + Z_2SIGMA * self.sigma

    def includes_zero(self) -> bool:
        return self.low <= 0.0 <= self.high


@dataclass(frozen=True, slots=True)
class Sensitivity:
    """Parte de la varianza de la flotabilidad neta y del cabeceo debida a una variable
    de un componente (fracciones de 0 a 1)."""

    component_index: int
    name: str
    variable: Variable
    net_buoyancy_share: float
    pitch_share: float


@dataclass(frozen=True, slots=True)
class UncertaintyResult:
    samples: int
    seed: int
    net_buoyancy_kg: Band
    cg_m: tuple[Band, Band, Band]
    cb_m: tuple[Band, Band, Band]
    bg_m: Band
    bow_up_deg: Band | None
    heel_starboard_deg: Band | None
    unstable_fraction: float
    """Fracción de muestras sin equilibrio estable (CB no por encima del CG)."""
    buoyancy_inconclusive: bool
    """La banda ±2σ de la flotabilidad neta incluye el cero: no se sabe si flota o se hunde."""
    pitch_sign_inconclusive: bool
    heel_sign_inconclusive: bool
    sensitivity: tuple[Sensitivity, ...]
    sigmas: tuple[UsedSigma, ...]


def used_sigmas(
    components: list[Component], defaults: DefaultSigmas = DEFAULT_SIGMAS
) -> list[UsedSigma]:
    out: list[UsedSigma] = []
    for c in components:
        mass_default = c.mass_sigma_kg is None
        volume_default = c.volume_sigma_m3 is None
        position_default = c.position_sigma_m is None
        mass_sigma = (
            max(defaults.mass_rel[c.mass_source] * c.mass_kg, defaults.mass_floor_kg)
            if c.mass_sigma_kg is None
            else c.mass_sigma_kg
        )
        volume_sigma = (
            defaults.volume_rel[c.volume_source] * c.volume_m3
            if c.volume_sigma_m3 is None
            else c.volume_sigma_m3
        )
        position_sigma = (
            defaults.position_m[c.position_source]
            if c.position_sigma_m is None
            else c.position_sigma_m
        )
        out.append(
            UsedSigma(
                name=c.name,
                mass_kg=mass_sigma,
                volume_m3=volume_sigma,
                position_m=position_sigma,
                mass_default=mass_default,
                volume_default=volume_default,
                position_default=position_default,
            )
        )
    return out


def _band(nominal: float, samples: Float) -> Band:
    finite = samples[np.isfinite(samples)]
    if finite.size < 2:
        return Band(nominal, math.nan, math.nan, math.nan)
    lo, hi = np.percentile(finite, [2.5, 97.5])
    return Band(nominal, float(np.std(finite, ddof=1)), float(lo), float(hi))


def _shares(target: Float, inputs: Float, groups: list[tuple[int, Variable]]) -> Float:
    """Fracción de la varianza de `target` atribuible a cada grupo de columnas de `inputs`.

    Regresión lineal sobre las perturbaciones (entradas independientes): la varianza
    explicada por la columna j es (β_j·σ_j)². Las fracciones de un mismo grupo se suman.
    """
    keep = np.isfinite(target)
    y = target[keep]
    x = inputs[keep]
    result = np.zeros(len(groups))
    if y.size < x.shape[1] + 2:
        return result
    var_y = float(np.var(y, ddof=1))
    if var_y <= 0:
        return result
    xc = x - x.mean(axis=0)
    # Ecuaciones normales (k×k, k = nº de columnas): mucho más rápidas que factorizar la
    # matriz N×k completa. lstsq sobre el sistema pequeño tolera columnas nulas.
    beta, *_ = np.linalg.lstsq(xc.T @ xc, xc.T @ (y - y.mean()), rcond=None)
    explained = (beta**2) * np.var(x, axis=0, ddof=1) / var_y
    # Cada grupo ocupa columnas consecutivas: masa (1), volumen (1), posición (3)
    col = 0
    for gi, (_, variable) in enumerate(groups):
        width = 3 if variable is Variable.POSITION else 1
        result[gi] = float(explained[col : col + width].sum())
        col += width
    return result


def propagate(
    config: RovConfiguration,
    environment: Environment,
    *,
    samples: int = DEFAULT_SAMPLES,
    seed: int = DEFAULT_SEED,
    defaults: DefaultSigmas = DEFAULT_SIGMAS,
) -> UncertaintyResult:
    """Monte Carlo del balance hidrostático. Devuelve bandas ±2σ y la sensibilidad."""
    from rovlab.physics.hydrostatics import compute

    if samples < 100:
        raise InputError("Hacen falta al menos 100 muestras")
    nominal = compute(config, environment)
    installed = [c for c in config.components if c.installed]
    sigmas = used_sigmas(installed, defaults)

    rho = environment.water_density_kg_m3
    g = environment.gravity_m_s2
    n = len(installed)
    rng = np.random.default_rng(seed)

    qty = np.array([c.quantity for c in installed], dtype=np.float64)
    mass0 = np.array([c.mass_kg for c in installed], dtype=np.float64)
    vol0 = np.array([c.volume_m3 for c in installed], dtype=np.float64)
    cg0 = np.array([c.cg_m for c in installed], dtype=np.float64)  # (n, 3)
    cb0 = np.array([c.effective_cb_m for c in installed], dtype=np.float64)
    s_mass = np.array([s.mass_kg for s in sigmas])
    s_vol = np.array([s.volume_m3 for s in sigmas])
    s_pos = np.array([s.position_m for s in sigmas])

    d_mass = rng.standard_normal((samples, n)) * s_mass
    d_vol = rng.standard_normal((samples, n)) * s_vol
    d_pos = rng.standard_normal((samples, n, 3)) * s_pos[None, :, None]

    mass = np.clip(mass0 + d_mass, 0.0, None) * qty  # (N, n)
    vol = np.clip(vol0 + d_vol, 0.0, None) * qty
    rg = cg0[None, :, :] + d_pos  # (N, n, 3)
    rb = cb0[None, :, :] + d_pos

    total_mass = mass.sum(axis=1)
    total_vol = vol.sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        cg = np.einsum("ij,ijk->ik", mass, rg) / total_mass[:, None]
        cb = np.einsum("ij,ijk->ik", vol, rb) / total_vol[:, None]

    buoyancy = rho * g * total_vol
    loads = config.external_loads
    f_ext = math.fsum(load.force_z_n for load in loads)
    net_kg = (buoyancy - total_mass * g + f_ext) / g

    upward = buoyancy + f_ext
    moment = buoyancy[:, None] * cb
    for load in loads:
        moment = moment + load.force_z_n * np.asarray(load.point_m, dtype=np.float64)[None, :]
    with np.errstate(invalid="ignore", divide="ignore"):
        p = moment / upward[:, None]
    offset = p - cg
    dx, dy, dz = offset[:, 0], offset[:, 1], offset[:, 2]
    stable = (upward > 0) & (dz > COINCIDENT_CENTRES_M)
    bow_up = np.where(stable, np.degrees(np.arctan2(dx, np.hypot(dy, dz))), np.nan)
    heel = np.where(stable, np.degrees(np.arctan2(dy, dz)), np.nan)
    bg: Float = np.sqrt(((cb - cg) ** 2).sum(axis=1))

    att = nominal.attitude
    bow_band = _band(att.bow_up_deg, bow_up) if att else None
    heel_band = _band(att.heel_starboard_deg, heel) if att else None
    net_band = _band(nominal.net_buoyancy_kg, net_kg)

    # Sensibilidad: perturbaciones por componente (masa, volumen, posición x/y/z)
    groups: list[tuple[int, Variable]] = []
    columns: list[Float] = []
    for i in range(n):
        groups.append((i, Variable.MASS))
        columns.append(d_mass[:, i : i + 1])
        groups.append((i, Variable.VOLUME))
        columns.append(d_vol[:, i : i + 1])
        groups.append((i, Variable.POSITION))
        columns.append(d_pos[:, i, :])
    inputs = np.concatenate(columns, axis=1)
    active = np.var(inputs, axis=0) > 0
    # Columnas constantes (σ = 0) no aportan; se anulan para no estorbar a la regresión
    inputs = np.where(active[None, :], inputs, 0.0)
    net_shares = _shares(net_kg, inputs, groups)
    pitch_shares = _shares(bow_up, inputs, groups)
    sensitivity = sorted(
        (
            Sensitivity(
                component_index=i,
                name=installed[i].name,
                variable=variable,
                net_buoyancy_share=float(net_shares[gi]),
                pitch_share=float(pitch_shares[gi]),
            )
            for gi, (i, variable) in enumerate(groups)
            if net_shares[gi] > 1e-4 or pitch_shares[gi] > 1e-4
        ),
        key=lambda s: -(s.net_buoyancy_share + s.pitch_share),
    )

    return UncertaintyResult(
        samples=samples,
        seed=seed,
        net_buoyancy_kg=net_band,
        cg_m=(
            _band(nominal.cg_m[0], cg[:, 0]),
            _band(nominal.cg_m[1], cg[:, 1]),
            _band(nominal.cg_m[2], cg[:, 2]),
        ),
        cb_m=(
            _band(nominal.cb_m[0], cb[:, 0]),
            _band(nominal.cb_m[1], cb[:, 1]),
            _band(nominal.cb_m[2], cb[:, 2]),
        ),
        bg_m=_band(nominal.bg_m, bg),
        bow_up_deg=bow_band,
        heel_starboard_deg=heel_band,
        unstable_fraction=float(1.0 - stable.mean()),
        buoyancy_inconclusive=net_band.includes_zero(),
        pitch_sign_inconclusive=bool(bow_band and bow_band.includes_zero()),
        heel_sign_inconclusive=bool(heel_band and heel_band.includes_zero()),
        sensitivity=tuple(sensitivity),
        sigmas=tuple(sigmas),
    )
