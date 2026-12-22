"""Densidad del agua con TEOS-10 (spec §2.10), con la librería oficial GSW-Python.

Se parte de lo que se mide: salinidad práctica (conductímetro, PSU; 0 en agua dulce),
temperatura in situ y profundidad. Con la latitud y la longitud se pasa a salinidad absoluta
y presión; sin ellas se usa una posición atlántica típica (la diferencia es de centésimas de
kg/m³).
"""

from __future__ import annotations

import importlib
import math
from dataclasses import dataclass
from typing import Any

from rovlab.physics.model import InputError

DEFAULT_LATITUDE = 40.0
DEFAULT_LONGITUDE = -10.0


@dataclass(frozen=True, slots=True)
class WaterDensity:
    density_kg_m3: float
    absolute_salinity_g_kg: float
    conservative_temperature_c: float
    pressure_dbar: float
    method: str


def seawater_density(
    practical_salinity: float,
    temperature_c: float,
    depth_m: float = 0.0,
    latitude_deg: float = DEFAULT_LATITUDE,
    longitude_deg: float = DEFAULT_LONGITUDE,
) -> WaterDensity:
    """Densidad in situ (TEOS-10) a partir de salinidad práctica, temperatura y profundidad."""
    gsw: Any = importlib.import_module("gsw")  # sin tipos: se carga solo si se usa

    for name, value in (
        ("salinidad", practical_salinity),
        ("temperatura", temperature_c),
        ("profundidad", depth_m),
        ("latitud", latitude_deg),
        ("longitud", longitude_deg),
    ):
        if not math.isfinite(value):
            raise InputError(f"La {name} debe ser un número")
    if not 0 <= practical_salinity <= 42:
        raise InputError("La salinidad práctica debe estar entre 0 y 42")
    if not -2 <= temperature_c <= 40:
        raise InputError("La temperatura debe estar entre −2 y 40 °C")
    if not 0 <= depth_m <= 11_000:
        raise InputError("La profundidad debe estar entre 0 y 11 000 m")
    if not -90 <= latitude_deg <= 90:
        raise InputError("La latitud debe estar entre −90 y 90°")
    pressure = float(gsw.p_from_z(-depth_m, latitude_deg))
    sa = float(gsw.SA_from_SP(practical_salinity, pressure, longitude_deg, latitude_deg))
    if not math.isfinite(sa):  # fuera de la base de datos de salinidad (p. ej. en tierra)
        sa = float(gsw.SR_from_SP(practical_salinity))
    ct = float(gsw.CT_from_t(sa, temperature_c, pressure))
    rho = float(gsw.rho(sa, ct, pressure))
    return WaterDensity(
        density_kg_m3=rho,
        absolute_salinity_g_kg=sa,
        conservative_temperature_c=ct,
        pressure_dbar=pressure,
        method=f"TEOS-10 (GSW-Python {gsw.__version__})",
    )
