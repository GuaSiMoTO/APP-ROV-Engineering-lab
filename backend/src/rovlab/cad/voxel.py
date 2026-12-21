"""Volumen envolvente por voxelización de una malla de triángulos.

Una carcasa estanca empuja por todo el volumen que encierra su superficie exterior. En CAD
real ese interior casi nunca está geométricamente cerrado (holguras de juntas, bridas,
pasacables), así que una unión booleana exacta no sirve. Aquí se hace:

1. Superficie -> voxels ocupados (triángulos subdivididos hasta lado <= voxel).
2. Cierre morfológico: dilatar para tapar holguras menores que `closing`.
3. Rellenar cavidades (todo lo no conectado con el exterior).
4. Erosionar lo mismo que se dilató, para recuperar el contorno exterior.

Error esperado: del orden de medio voxel por la superficie (≈ área × voxel / 2).
Unidades: las de la malla (mm en los STEP).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy import ndimage

MAX_VOXELS = 400_000_000


class VoxelError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class VoxelSolid:
    origin: NDArray[np.float64]  # esquina mínima de la rejilla
    voxel: float
    filled: NDArray[np.bool_]

    @property
    def volume(self) -> float:
        return float(self.filled.sum()) * self.voxel**3

    @property
    def centroid(self) -> tuple[float, float, float]:
        coords = np.argwhere(self.filled)
        c = self.origin + (coords.mean(axis=0) + 0.5) * self.voxel
        return (float(c[0]), float(c[1]), float(c[2]))

    def contains(self, point: tuple[float, float, float]) -> bool:
        idx = np.floor((np.asarray(point, dtype=float) - self.origin) / self.voxel).astype(int)
        if np.any(idx < 0) or np.any(idx >= np.array(self.filled.shape)):
            return False
        return bool(self.filled[idx[0], idx[1], idx[2]])

    def surface_fraction_inside(self, triangles: NDArray[np.float64]) -> float:
        """Fracción del área de una malla que cae dentro del sólido (0 a 1).

        Se muestrea con los centros de los triángulos, subdivididos a lado <= 4 voxels y
        ponderados por su área.
        """
        if not len(triangles):
            return 0.0
        tris = subdivide(triangles, 4 * self.voxel)
        area = 0.5 * np.linalg.norm(
            np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]), axis=1
        )
        total = float(area.sum())
        if total <= 0:
            return 0.0
        idx = np.floor((tris.mean(axis=1) - self.origin) / self.voxel).astype(int)
        valid = np.all((idx >= 0) & (idx < np.array(self.filled.shape)), axis=1)
        inside = np.zeros(len(tris), dtype=bool)
        v = idx[valid]
        inside[valid] = self.filled[v[:, 0], v[:, 1], v[:, 2]]
        return float(area[inside].sum()) / total


def subdivide(triangles: NDArray[np.float64], max_edge: float) -> NDArray[np.float64]:
    """Parte cada triángulo por la mitad de su lado más largo hasta que todos midan <= max_edge."""
    done: list[NDArray[np.float64]] = []
    tris = triangles
    while len(tris):
        edges = np.stack(
            [
                np.linalg.norm(tris[:, 1] - tris[:, 0], axis=1),
                np.linalg.norm(tris[:, 2] - tris[:, 1], axis=1),
                np.linalg.norm(tris[:, 0] - tris[:, 2], axis=1),
            ],
            axis=1,
        )
        small = edges.max(axis=1) <= max_edge
        done.append(tris[small])
        tris, edges = tris[~small], edges[~small]
        if not len(tris):
            break
        k = edges.argmax(axis=1)
        order = (np.arange(3)[None, :] + k[:, None]) % 3  # el lado largo pasa a ser v0-v1
        t = np.take_along_axis(tris, order[:, :, None], axis=1)
        mid = (t[:, 0] + t[:, 1]) / 2
        tris = np.concatenate(
            [np.stack([t[:, 0], mid, t[:, 2]], axis=1), np.stack([mid, t[:, 1], t[:, 2]], axis=1)]
        )
    return np.concatenate(done) if done else triangles[:0]


def envelope_from_triangles(
    triangles: NDArray[np.float64], voxel: float, closing: float
) -> VoxelSolid:
    """Sólido envolvente (cavidades rellenas) de una malla de triángulos (n, 3, 3)."""
    if voxel <= 0 or closing < 0:
        raise VoxelError("El voxel debe ser positivo y el cierre no negativo")
    if len(triangles) == 0:
        raise VoxelError("No hay triángulos que voxelizar")
    points = subdivide(np.asarray(triangles, dtype=float), voxel).reshape(-1, 3)

    radius = max(1, int(np.ceil(closing / 2 / voxel)))
    pad = radius + 2
    origin = points.min(axis=0) - pad * voxel
    shape = np.ceil((points.max(axis=0) + pad * voxel - origin) / voxel).astype(int) + 1
    n_voxels = int(np.prod(shape))
    if n_voxels > MAX_VOXELS:
        raise VoxelError(
            f"La rejilla tendría {n_voxels / 1e6:.0f} M voxels; usa un voxel mayor "
            f"(ahora {voxel:g})"
        )
    surface = np.zeros(shape, dtype=bool)
    idx = np.floor((points - origin) / voxel).astype(int)
    surface[idx[:, 0], idx[:, 1], idx[:, 2]] = True

    structure = ndimage.generate_binary_structure(3, 1)
    closed = ndimage.binary_dilation(surface, structure, iterations=radius)
    filled = ndimage.binary_fill_holes(closed)
    filled = ndimage.binary_erosion(filled, structure, iterations=radius, border_value=0)
    filled |= surface
    return VoxelSolid(origin=origin, voxel=voxel, filled=filled)
