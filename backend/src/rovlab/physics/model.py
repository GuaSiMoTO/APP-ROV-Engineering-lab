"""Entradas del motor hidrostático.

Todo en SI: kg, m, m³, N, kg/m³. Marco del ROV FLU (ADR 0003):
X hacia proa, Y hacia babor, Z hacia arriba.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

Vec3 = tuple[float, float, float]

STANDARD_GRAVITY = 9.80665


class InputError(ValueError):
    """Entrada físicamente imposible o incompleta."""


class DisplacementType(StrEnum):
    """Cómo desplaza agua un componente (ver docs/especificacion/03-datos.md §3.3)."""

    SOLID = "solid"
    WATERTIGHT = "watertight"
    FLOODED = "flooded"
    FOAM = "foam"
    BALLAST = "ballast"
    CABLE = "cable"
    TRAPPED_AIR = "trapped_air"


class Source(StrEnum):
    """Procedencia de un dato."""

    MEASURED = "measured"
    CAD = "cad"  # geometría leída de un STEP/CAD (volumen y centroides)
    SOLIDWORKS = "solidworks"
    OPENSCAD = "openscad"
    MANUFACTURER = "manufacturer"
    ESTIMATED = "estimated"


def _require_finite(name: str, value: float) -> None:
    if not math.isfinite(value):
        raise InputError(f"{name} debe ser un número finito (recibido {value!r})")


def _require_non_negative(name: str, value: float) -> None:
    _require_finite(name, value)
    if value < 0:
        raise InputError(f"{name} no puede ser negativo (recibido {value})")


def _require_vec3(name: str, value: Vec3) -> None:
    if len(value) != 3:
        raise InputError(f"{name} debe tener 3 coordenadas")
    for axis, coord in zip("xyz", value, strict=True):
        _require_finite(f"{name}.{axis}", coord)


@dataclass(frozen=True, slots=True)
class Component:
    """Componente instalado en el ROV.

    `cg_m` es el centro de masa y `cb_m` el centro del volumen desplazado, ambos en el
    marco del ROV. Si `cb_m` es None se usa `cg_m`. `quantity` multiplica masa y volumen
    en la misma posición.
    """

    name: str
    mass_kg: float
    volume_m3: float
    cg_m: Vec3
    displacement_type: DisplacementType
    mass_source: Source
    volume_source: Source
    cb_m: Vec3 | None = None
    quantity: int = 1
    installed: bool = True
    group: str = ""
    category: str = ""
    position_source: Source | None = None
    # Desviaciones típicas (1σ). Se usarán en el incremento 1 (Monte Carlo).
    mass_sigma_kg: float | None = None
    volume_sigma_m3: float | None = None
    position_sigma_m: float | None = None

    def __post_init__(self) -> None:
        label = f"Componente '{self.name}'"
        if not self.name.strip():
            raise InputError("Todo componente necesita un nombre")
        _require_non_negative(f"{label}: masa", self.mass_kg)
        _require_non_negative(f"{label}: volumen", self.volume_m3)
        _require_vec3(f"{label}: CG", self.cg_m)
        if self.cb_m is not None:
            _require_vec3(f"{label}: CB", self.cb_m)
        if self.quantity < 1:
            raise InputError(f"{label}: la cantidad debe ser al menos 1")
        for sigma_name, sigma in (
            ("σ masa", self.mass_sigma_kg),
            ("σ volumen", self.volume_sigma_m3),
            ("σ posición", self.position_sigma_m),
        ):
            if sigma is not None:
                _require_non_negative(f"{label}: {sigma_name}", sigma)

    @property
    def effective_cb_m(self) -> Vec3:
        return self.cb_m if self.cb_m is not None else self.cg_m


@dataclass(frozen=True, slots=True)
class ExternalLoad:
    """Fuerza vertical puntual (tether, sumidero, cabo...). Positiva hacia arriba."""

    name: str
    force_z_n: float
    point_m: Vec3
    source: Source | None = None

    def __post_init__(self) -> None:
        _require_finite(f"Carga '{self.name}': fuerza", self.force_z_n)
        _require_vec3(f"Carga '{self.name}': punto", self.point_m)


@dataclass(frozen=True, slots=True)
class Environment:
    water_density_kg_m3: float
    gravity_m_s2: float = STANDARD_GRAVITY
    name: str = ""

    def __post_init__(self) -> None:
        _require_finite("Densidad del agua", self.water_density_kg_m3)
        _require_finite("Gravedad", self.gravity_m_s2)
        if self.water_density_kg_m3 <= 0:
            raise InputError("La densidad del agua debe ser positiva")
        if self.gravity_m_s2 <= 0:
            raise InputError("La gravedad debe ser positiva")


@dataclass(frozen=True, slots=True)
class RovConfiguration:
    components: tuple[Component, ...]
    external_loads: tuple[ExternalLoad, ...] = ()
    name: str = ""
