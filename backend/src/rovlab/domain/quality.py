"""Avisos de calidad de datos (docs/especificacion/03-datos.md §3.6).

No cambian el resultado: señalan entradas sospechosas para que una persona las revise.
"""

from __future__ import annotations

import math
from collections import Counter

from rovlab.physics import Component, DisplacementType, Notice, RovConfiguration, Severity, Source

# Fracción máxima de masa/volumen con fuente "estimado" antes de avisar.
ESTIMATED_FRACTION_LIMIT = 0.10
# Umbrales de valores sospechosos de un error de unidades.
MAX_COMPONENT_VOLUME_M3 = 1.0
MIN_COMPONENT_MASS_KG = 1e-3
MAX_POSITION_M = 10.0
IMPLIED_DENSITY_RANGE_KG_M3 = (10.0, 22_000.0)


def check_data_quality(config: RovConfiguration) -> list[Notice]:
    installed = [c for c in config.components if c.installed]
    notices: list[Notice] = []
    notices.extend(_estimated_fraction(installed))
    notices.extend(_all_positions_zero(installed))
    for c in installed:
        notices.extend(_suspicious_units(c))
    notices.extend(_duplicates(installed))
    return notices


def _estimated_fraction(components: list[Component]) -> list[Notice]:
    out: list[Notice] = []
    total_m = math.fsum(c.quantity * c.mass_kg for c in components)
    total_v = math.fsum(c.quantity * c.volume_m3 for c in components)
    est_m = math.fsum(
        c.quantity * c.mass_kg for c in components if c.mass_source is Source.ESTIMATED
    )
    est_v = math.fsum(
        c.quantity * c.volume_m3 for c in components if c.volume_source is Source.ESTIMATED
    )
    for label, est, total in (("la masa", est_m, total_m), ("el volumen", est_v, total_v)):
        if total > 0 and est / total > ESTIMATED_FRACTION_LIMIT:
            out.append(
                Notice(
                    f"estimated_{'mass' if label == 'la masa' else 'volume'}_fraction",
                    Severity.WARNING,
                    f"El {est / total:.0%} de {label} total procede de estimaciones "
                    f"(límite {ESTIMATED_FRACTION_LIMIT:.0%}). El resultado es preliminar.",
                )
            )
    return out


def _all_positions_zero(components: list[Component]) -> list[Notice]:
    if len(components) > 1 and all(
        c.cg_m == (0.0, 0.0, 0.0) and c.effective_cb_m == (0.0, 0.0, 0.0) for c in components
    ):
        return [
            Notice(
                "all_positions_zero",
                Severity.WARNING,
                "Todas las posiciones son cero: el CG, el CB y la actitud no son significativos.",
            )
        ]
    return []


def _suspicious_units(c: Component) -> list[Notice]:
    out: list[Notice] = []
    if c.volume_m3 > MAX_COMPONENT_VOLUME_M3:
        out.append(
            Notice(
                "suspicious_volume",
                Severity.WARNING,
                f"Volumen de {c.volume_m3:g} m³ en una sola pieza: ¿se ha introducido en "
                "otra unidad (L, cm³, mm³)?",
                c.name,
            )
        )
    if 0 < c.mass_kg < MIN_COMPONENT_MASS_KG:
        out.append(
            Notice(
                "suspicious_mass",
                Severity.WARNING,
                f"Masa de {c.mass_kg * 1000:g} g: ¿se ha introducido en otra unidad?",
                c.name,
            )
        )
    if max(abs(v) for v in (*c.cg_m, *c.effective_cb_m)) > MAX_POSITION_M:
        out.append(
            Notice(
                "suspicious_position",
                Severity.WARNING,
                f"Posición a más de {MAX_POSITION_M:g} m del origen: ¿milímetros "
                "introducidos como metros?",
                c.name,
            )
        )
    if (
        c.volume_m3 > 0
        and c.mass_kg > 0
        and c.displacement_type is not (DisplacementType.TRAPPED_AIR)
    ):
        density = c.mass_kg / c.volume_m3
        lo, hi = IMPLIED_DENSITY_RANGE_KG_M3
        if not lo <= density <= hi:
            out.append(
                Notice(
                    "suspicious_density",
                    Severity.WARNING,
                    f"Densidad aparente m/V = {density:.4g} kg/m³, fuera de "
                    f"{lo:g}-{hi:g}: revisa las unidades de masa y volumen.",
                    c.name,
                )
            )
    return out


def _duplicates(components: list[Component]) -> list[Notice]:
    counts: Counter[tuple[str, tuple[float, float, float]]] = Counter()
    display_name: dict[tuple[str, tuple[float, float, float]], str] = {}
    for c in components:
        key = (c.name.strip().lower(), c.cg_m)
        counts[key] += 1
        display_name.setdefault(key, c.name)
    return [
        Notice(
            "duplicate_component",
            Severity.WARNING,
            f"Aparece {n} veces con el mismo nombre y posición: ¿duplicado? "
            "(si son varias unidades, usa la columna cantidad).",
            display_name[key],
        )
        for key, n in counts.items()
        if n > 1
    ]
