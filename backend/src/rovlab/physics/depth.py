"""Cálculo a la profundidad de trabajo: compresión de espumas y carcasas (spec §2.12).

Cada componente puede tener una curva de compresión: puntos (profundidad en m, volumen a esa
profundidad / volumen en superficie). Si la curva no empieza en 0 m se supone (0 m, 1). Entre
puntos se interpola linealmente. Más allá del último punto se extrapola con la pendiente del
último tramo (o se mantiene el último valor si solo hay uno) y se avisa: el fabricante no ha
dado datos a esa profundidad.

La compresión se supone uniforme: el volumen cambia y el centro de volumen no se mueve.
La σ del volumen se escala igual que el volumen.
"""

from __future__ import annotations

import dataclasses
import itertools
import math

from rovlab.physics.model import (
    MAX_DEPTH_M,
    Component,
    DisplacementType,
    InputError,
    RovConfiguration,
)
from rovlab.physics.notices import Notice, Severity


def volume_ratio(curve: tuple[tuple[float, float], ...], depth_m: float) -> tuple[float, bool]:
    """Fracción de volumen a `depth_m` y si se ha extrapolado."""
    points = list(curve)
    if points[0][0] > 0:
        points.insert(0, (0.0, 1.0))
    if depth_m <= points[0][0]:
        return points[0][1], False
    for (d0, r0), (d1, r1) in itertools.pairwise(points):
        if depth_m <= d1:
            return r0 + (r1 - r0) * (depth_m - d0) / (d1 - d0), False
    if len(points) == 1:
        return points[0][1], True
    (d0, r0), (d1, r1) = points[-2], points[-1]
    return r1 + (r1 - r0) / (d1 - d0) * (depth_m - d1), True


def at_depth(
    config: RovConfiguration, depth_m: float
) -> tuple[RovConfiguration, tuple[Notice, ...]]:
    """La configuración con los volúmenes a `depth_m` y los avisos correspondientes."""
    if not math.isfinite(depth_m) or not 0 <= depth_m <= MAX_DEPTH_M:
        raise InputError("La profundidad de trabajo debe estar entre 0 y 11 000 m")
    if depth_m == 0:
        return config, ()
    notices: list[Notice] = []
    components: list[Component] = []
    changed = 0
    before = after = 0.0
    no_curve: list[str] = []
    for c in config.components:
        if c.compression is None:
            if c.installed and c.displacement_type is DisplacementType.FOAM and c.volume_m3 > 0:
                no_curve.append(c.name)
            components.append(c)
            continue
        ratio, extrapolated = volume_ratio(c.compression, depth_m)
        if ratio <= 0:
            raise InputError(
                f"Componente '{c.name}': la curva de compresión extrapolada da un volumen "
                f"nulo o negativo a {depth_m:g} m"
            )
        if extrapolated:
            last = max(d for d, _ in c.compression)
            notices.append(
                Notice(
                    "compression_extrapolated",
                    Severity.WARNING,
                    f"Su curva de compresión llega hasta {last:g} m: a {depth_m:g} m se "
                    "extrapola. Pide al fabricante datos a esa profundidad.",
                    c.name,
                )
            )
        sigma = None if c.volume_sigma_m3 is None else c.volume_sigma_m3 * ratio
        components.append(
            dataclasses.replace(c, volume_m3=c.volume_m3 * ratio, volume_sigma_m3=sigma)
        )
        if c.installed:
            changed += 1
            before += c.quantity * c.volume_m3
            after += c.quantity * c.volume_m3 * ratio
    if changed:
        notices.insert(
            0,
            Notice(
                "at_depth",
                Severity.INFO,
                f"Calculado a {depth_m:g} m de profundidad: {changed} componente(s) con curva "
                f"de compresión pasan de {_litres(before)} L a {_litres(after)} L.",
            ),
        )
    else:
        notices.insert(
            0,
            Notice(
                "at_depth",
                Severity.INFO,
                f"Calculado a {depth_m:g} m de profundidad, pero ningún componente tiene curva "
                "de compresión: el resultado es el mismo que en superficie.",
            ),
        )
    if no_curve:
        shown = ", ".join(no_curve[:5]) + (" ..." if len(no_curve) > 5 else "")
        notices.append(
            Notice(
                "foam_without_curve",
                Severity.WARNING,
                f"{len(no_curve)} espuma(s) sin curva de compresión: se usa su volumen en "
                f"superficie ({shown}).",
            )
        )
    return dataclasses.replace(config, components=tuple(components)), tuple(notices)


def _litres(volume_m3: float) -> str:
    return f"{volume_m3 * 1000:.3f}".replace(".", ",")
