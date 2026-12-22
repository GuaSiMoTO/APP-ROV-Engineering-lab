"""Mallas para el visor 3D (incremento 7) a partir de las formas por celdas (ADR 0007).

Las celdas se agrupan a una resolución de visualización (8 mm por defecto) y se dibujan las
caras que separan una celda ocupada de una vacía. Sale un aspecto «de bloques» pero fiel a la
forma, sin depender del STEP. Los componentes sin forma se dibujan como el cubo equivalente
que usa la flotación en superficie.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from rovlab.physics.model import Vec3
from rovlab.physics.surface import Shape

FloatArray = NDArray[np.float32]
IndexArray = NDArray[np.uint32]

DEFAULT_RESOLUTION_M = 0.008
OCCUPANCY_THRESHOLD = 0.25
"""Fracción mínima de una celda de visualización para dibujarla (las paredes finas se ven)."""
MAX_GRID_CELLS = 30_000_000
MAX_FACES = 2_000_000


@dataclass(frozen=True, slots=True)
class Mesh:
    """Triángulos indexados, con los vértices compartidos y sin normales: el visor calcula
    normales planas (glTF lo exige cuando faltan), que es el aspecto que se busca."""

    positions: FloatArray  # (n, 3) m
    indices: IndexArray  # (3m,)

    @property
    def triangle_count(self) -> int:
        return len(self.indices) // 3

    def translated(self, offset: Vec3) -> Mesh:
        shift = np.asarray(offset, dtype=np.float32)
        return Mesh(self.positions + shift, self.indices)

    def area_m2(self) -> float:
        tri = self.positions[self.indices.reshape(-1, 3)].astype(np.float64)
        cross = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        return float(0.5 * np.linalg.norm(cross, axis=1).sum())


def _faces(occupied: NDArray[np.bool_], origin: NDArray[np.float64], cell: float) -> Mesh:
    """Caras exteriores de una rejilla de ocupación; `origin` es la esquina de la celda 0."""
    padded = np.pad(occupied, 1)
    core = padded[1:-1, 1:-1, 1:-1]
    corners_all: list[NDArray[np.int64]] = []
    for axis in range(3):
        u, v = (axis + 1) % 3, (axis + 2) % 3
        for sign in (1, -1):
            sl: list[slice] = [slice(1, -1)] * 3
            sl[axis] = slice(2, None) if sign > 0 else slice(0, -2)
            mask = core & ~padded[tuple(sl)]
            ijk = np.argwhere(mask)
            if len(ijk) == 0:
                continue
            # Esquinas de la cara en orden antihorario visto desde fuera (normal = e_u × e_v).
            square = [(0, 0), (1, 0), (1, 1), (0, 1)]
            if sign < 0:
                square = square[::-1]
            corners = np.zeros((4, 3), dtype=np.int64)
            for k, (a, b) in enumerate(square):
                corners[k, axis] = 1 if sign > 0 else 0
                corners[k, u] = a
                corners[k, v] = b
            corners_all.append((ijk[:, None, :] + corners[None, :, :]).reshape(-1, 3))
    if not corners_all:
        return Mesh(np.zeros((0, 3), dtype=np.float32), np.zeros(0, dtype=np.uint32))
    grid_corners = np.concatenate(corners_all)
    n_faces = len(grid_corners) // 4
    if n_faces > MAX_FACES:
        raise ValueError(f"Demasiadas caras para el visor ({n_faces})")
    # Vértices compartidos: las esquinas son puntos enteros de la rejilla.
    unique, inverse = np.unique(grid_corners, axis=0, return_inverse=True)
    quads = inverse.reshape(-1, 4).astype(np.uint32)
    tris = quads[:, [0, 1, 2, 0, 2, 3]].reshape(-1)
    positions = (unique * cell + origin).astype(np.float32)
    return Mesh(positions, tris)


def shape_mesh(shape: Shape, resolution_m: float = DEFAULT_RESOLUTION_M) -> Mesh:
    """Malla de la forma tal como está en el fichero (sin trasladar a su CB)."""
    cell = shape.cell_m
    factor = max(1, round(resolution_m / cell))
    pmin = shape.points_m.min(axis=0)
    idx = np.rint((shape.points_m - pmin) / cell).astype(np.int64)
    span = idx.max(axis=0) + 1
    while int(np.prod(-(-span // factor))) > MAX_GRID_CELLS:
        factor += 1
    coarse = idx // factor
    dims = coarse.max(axis=0) + 1
    flat = np.ravel_multi_index(coarse.T, tuple(int(d) for d in dims))
    filled = np.bincount(flat, weights=shape.weights_m3, minlength=int(np.prod(dims)))
    fraction = filled.reshape(tuple(int(d) for d in dims)) / (cell * factor) ** 3
    occupied = fraction >= OCCUPANCY_THRESHOLD
    if not occupied.any():
        occupied = fraction > 0
    origin = pmin.astype(np.float64) - cell / 2
    return _faces(occupied, origin, cell * factor)


def cube_mesh(center: Vec3, volume_m3: float) -> Mesh:
    """Cubo del volumen dado centrado en `center` (componentes sin forma)."""
    side = volume_m3 ** (1 / 3)
    origin = np.asarray(center, dtype=np.float64) - side / 2
    return _faces(np.ones((1, 1, 1), dtype=bool), origin, side)
