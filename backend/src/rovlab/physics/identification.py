"""Magnitudes obtenidas de ensayos (docs/especificacion/02-modelo-fisico.md §2.8).

El incremento 0 incluye las dos más básicas; la identificación completa
(modelo frente a medido, BG por inclinación) llega en el incremento 3.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from rovlab.physics.model import InputError


def volume_from_apparent_mass(
    mass_kg: float, apparent_mass_in_water_kg: float, water_density_kg_m3: float
) -> float:
    """Volumen desplazado a partir de la pesada en aire y sumergida: V = (m − m_ap) / ρ.

    `apparent_mass_in_water_kg` es lo que marca la báscula con la pieza totalmente
    sumergida; es negativa si la pieza flota (hay que tirar de ella hacia abajo).
    """
    for name, value in (
        ("masa", mass_kg),
        ("masa aparente", apparent_mass_in_water_kg),
        ("densidad", water_density_kg_m3),
    ):
        if not math.isfinite(value):
            raise InputError(f"{name} debe ser un número finito")
    if water_density_kg_m3 <= 0:
        raise InputError("La densidad del agua de la medición debe ser positiva")
    if mass_kg < 0:
        raise InputError("La masa no puede ser negativa")
    volume = (mass_kg - apparent_mass_in_water_kg) / water_density_kg_m3
    if volume < 0:
        raise InputError(
            "La masa aparente en agua no puede ser mayor que la masa en aire "
            f"({apparent_mass_in_water_kg} > {mass_kg} kg)"
        )
    return volume


def cg_from_supports(
    readings: Sequence[float], points_xy_m: Sequence[tuple[float, float]]
) -> tuple[float, float]:
    """CG horizontal (x, y) a partir de pesar el ROV apoyado en varias básculas.

    `readings` son las lecturas de cada báscula (kg o N, da igual: se cancelan) y
    `points_xy_m` la posición de cada apoyo en el marco del ROV. Con dos apoyos
    alineados en X solo la coordenada X es significativa.
    """
    if len(readings) != len(points_xy_m):
        raise InputError("Debe haber una posición por cada lectura de báscula")
    if len(readings) < 2:
        raise InputError("Se necesitan al menos dos apoyos")
    if any(r < 0 or not math.isfinite(r) for r in readings):
        raise InputError("Las lecturas de báscula deben ser finitas y no negativas")
    total = math.fsum(readings)
    if total <= 0:
        raise InputError("La suma de las lecturas debe ser positiva")
    x = math.fsum(r * p[0] for r, p in zip(readings, points_xy_m, strict=True)) / total
    y = math.fsum(r * p[1] for r, p in zip(readings, points_xy_m, strict=True)) / total
    return (x, y)
