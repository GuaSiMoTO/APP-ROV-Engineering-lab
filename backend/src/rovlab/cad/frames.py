"""Cambio de ejes CAD -> marco del ROV (FLU: X proa, Y babor, Z arriba; ADR 0003).

Se expresa como "qué eje del CAD es cada eje del ROV", p. ej. `z,x,y` significa:
X_rov = +Z_cad, Y_rov = +X_cad, Z_rov = +Y_cad. Se admiten signos: `-z,-x,y`.
Solo se aceptan rotaciones: un cambio que refleje el modelo (determinante −1)
intercambiaría babor y estribor y se rechaza.
"""

from __future__ import annotations

from dataclasses import dataclass

from rovlab.physics import Vec3

_AXIS_INDEX = {"x": 0, "y": 1, "z": 2}


class AxesError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class AxesMap:
    """Para cada eje del ROV: (índice del eje CAD, signo)."""

    rows: tuple[tuple[int, int], tuple[int, int], tuple[int, int]]
    spec: str

    def apply(self, v: Vec3) -> Vec3:
        (i0, s0), (i1, s1), (i2, s2) = self.rows
        return (s0 * v[i0], s1 * v[i1], s2 * v[i2])


def _determinant(rows: tuple[tuple[int, int], ...]) -> int:
    m = [[0, 0, 0] for _ in range(3)]
    for r, (col, sign) in enumerate(rows):
        m[r][col] = sign
    return (
        m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
        - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
        + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0])
    )


def parse_axes(spec: str) -> AxesMap:
    tokens = [t.strip().lower() for t in spec.split(",")]
    if len(tokens) != 3:
        raise AxesError(f"'{spec}': indica tres ejes separados por comas, p. ej. 'z,x,y'")
    rows: list[tuple[int, int]] = []
    for token in tokens:
        sign = -1 if token.startswith("-") else 1
        axis = token.lstrip("+-")
        if axis not in _AXIS_INDEX:
            raise AxesError(f"'{token}' no es un eje (x, y, z con signo opcional)")
        rows.append((_AXIS_INDEX[axis], sign))
    if len({col for col, _ in rows}) != 3:
        raise AxesError(f"'{spec}': cada eje del CAD debe usarse una sola vez")
    r0, r1, r2 = rows
    if _determinant((r0, r1, r2)) != 1:
        raise AxesError(
            f"'{spec}' refleja el modelo (intercambia babor y estribor). "
            "Cambia el signo de un eje, p. ej. el de Y."
        )
    return AxesMap(rows=(r0, r1, r2), spec=spec)


def to_rov(point_cad: Vec3, axes: AxesMap, origin_cad: Vec3 = (0.0, 0.0, 0.0)) -> Vec3:
    rel = (
        point_cad[0] - origin_cad[0],
        point_cad[1] - origin_cad[1],
        point_cad[2] - origin_cad[2],
    )
    return axes.apply(rel)
