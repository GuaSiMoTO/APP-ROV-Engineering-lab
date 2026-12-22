"""Formas de los componentes para la flotación en superficie (incremento 5).

Una forma son celdas cúbicas con la fracción de su volumen que ocupa la pieza. Se obtienen:

- **Material** (volumen = geometría): a partir de la malla cerrada y bien orientada de las
  piezas, con el número de vueltas (*winding number*) a lo largo de columnas verticales,
  calculado en una rejilla fina (celda / 2) y agrupado después. Las columnas en las que la
  malla no cierra (la suma de cruces no es cero) se descartan.
- **Envolvente**: agrupando el sólido de voxels de la envolvente ya calculado.

Las unidades de entrada son las de la malla (mm en los STEP); la forma resultante queda en
el marco del ROV, en metros.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from rovlab.cad.frames import AxesMap
from rovlab.cad.voxel import MAX_VOXELS, VoxelError, VoxelSolid
from rovlab.physics.model import Vec3
from rovlab.physics.surface import Shape

MM = 1e-3
# Desplazamiento irracional de las columnas para no caer justo en aristas o vértices.
_JITTER = (np.sqrt(2) - 1) * 1e-3


def _block_fraction(fine: NDArray[np.bool_], factor: int) -> NDArray[np.float64]:
    """Fracción ocupada de cada bloque de factor³ voxels."""
    pad = [(0, (-n) % factor) for n in fine.shape]
    grid = np.pad(fine, pad)
    nx, ny, nz = (n // factor for n in grid.shape)
    blocks = grid.reshape(nx, factor, ny, factor, nz, factor)
    return blocks.sum(axis=(1, 3, 5), dtype=np.int32) / factor**3


def solid_occupancy(
    triangles: NDArray[np.float64], cell: float, sub: int = 2
) -> tuple[NDArray[np.float64], NDArray[np.float64], int]:
    """Fracción de cada celda dentro de la malla cerrada. Devuelve (origen, fracciones,
    columnas descartadas porque la malla no cierra)."""
    tris = np.asarray(triangles, dtype=float)
    if len(tris) == 0:
        raise VoxelError("No hay triángulos")
    fine = cell / sub
    lo = tris.reshape(-1, 3).min(axis=0) - fine
    hi = tris.reshape(-1, 3).max(axis=0) + fine
    shape = np.ceil((hi - lo) / cell).astype(int) * sub
    if int(np.prod(shape)) > MAX_VOXELS:
        raise VoxelError(
            f"La rejilla de la forma sería demasiado grande; usa una celda mayor que {cell:g}"
        )
    nx, ny, nz = (int(v) for v in shape)

    a, b, c = tris[:, 0], tris[:, 1], tris[:, 2]
    area2 = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    keep = np.abs(area2) > 1e-12 * fine * fine
    a, b, c, area2 = a[keep], b[keep], c[keep], area2[keep]
    off = _JITTER * fine
    # Columnas (centros desplazados) que caen en la caja de cada triángulo.
    x0, y0 = lo[0] + off, lo[1] + 2 * off
    xmin = np.minimum(np.minimum(a[:, 0], b[:, 0]), c[:, 0])
    xmax = np.maximum(np.maximum(a[:, 0], b[:, 0]), c[:, 0])
    ymin = np.minimum(np.minimum(a[:, 1], b[:, 1]), c[:, 1])
    ymax = np.maximum(np.maximum(a[:, 1], b[:, 1]), c[:, 1])
    i0 = np.ceil((xmin - x0) / fine - 0.5).astype(np.int64)
    i1 = np.floor((xmax - x0) / fine - 0.5).astype(np.int64)
    j0 = np.ceil((ymin - y0) / fine - 0.5).astype(np.int64)
    j1 = np.floor((ymax - y0) / fine - 0.5).astype(np.int64)
    ni = np.maximum(i1 - i0 + 1, 0)
    nj = np.maximum(j1 - j0 + 1, 0)
    count = ni * nj
    has = count > 0
    a, b, c, area2 = a[has], b[has], c[has], area2[has]
    i0, j0, ni, nj, count = i0[has], j0[has], ni[has], nj[has], count[has]

    delta = np.zeros(nx * ny * (nz + 1), dtype=np.int32)
    chunk = 2_000_000
    starts = np.concatenate(([0], np.cumsum(count)))
    t_begin = 0
    while t_begin < len(count):
        t_end = int(np.searchsorted(starts, starts[t_begin] + chunk, side="right"))
        t_end = max(t_end - 1, t_begin + 1)
        sel = slice(t_begin, t_end)
        cnt = count[sel]
        tri = np.repeat(np.arange(t_begin, t_end), cnt)
        local = np.arange(int(cnt.sum())) - np.repeat(starts[t_begin:t_end] - starts[t_begin], cnt)
        ii = i0[tri] + local // nj[tri]
        jj = j0[tri] + local % nj[tri]
        px = x0 + (ii + 0.5) * fine
        py = y0 + (jj + 0.5) * fine
        ta, tb, tc, d = a[tri], b[tri], c[tri], area2[tri]
        # Coordenadas baricéntricas del punto en la proyección del triángulo.
        wa = ((tb[:, 0] - px) * (tc[:, 1] - py) - (tb[:, 1] - py) * (tc[:, 0] - px)) / d
        wb = ((tc[:, 0] - px) * (ta[:, 1] - py) - (tc[:, 1] - py) * (ta[:, 0] - px)) / d
        wc = 1.0 - wa - wb
        inside = (wa >= 0) & (wb >= 0) & (wc >= 0)
        z = wa * ta[:, 2] + wb * tb[:, 2] + wc * tc[:, 2]
        # Cara mirando hacia abajo (proyección en sentido horario): al subir se entra (+1).
        sign = np.where(d < 0, 1, -1)
        k = np.clip(np.ceil((z - lo[2]) / fine - 0.5).astype(np.int64), 0, nz)
        flat = (ii * ny + jj) * (nz + 1) + k
        ok = inside & (ii >= 0) & (ii < nx) & (jj >= 0) & (jj < ny)
        delta += np.bincount(flat[ok], weights=sign[ok], minlength=delta.size).astype(np.int32)
        t_begin = t_end

    winding = np.cumsum(delta.reshape(nx, ny, nz + 1), axis=2)
    broken = winding[:, :, -1] != 0
    occupied = winding[:, :, :nz] != 0
    occupied[broken] = False
    return lo, _block_fraction(occupied, sub), int(broken.sum())


def envelope_occupancy(
    solid: VoxelSolid, cell: float
) -> tuple[NDArray[np.float64], float, NDArray[np.float64]]:
    """Agrupa el sólido de una envolvente en celdas de lado ≈ `cell` (múltiplo del voxel).
    Devuelve (origen, lado de la celda, fracciones)."""
    factor = max(1, round(cell / solid.voxel))
    return solid.origin.astype(float), factor * solid.voxel, _block_fraction(solid.filled, factor)


def occupancy_to_shape(
    origin: NDArray[np.float64],
    cell: float,
    fraction: NDArray[np.float64],
    axes: AxesMap,
    origin_cad_m: Vec3 = (0.0, 0.0, 0.0),
    unit_m: float = MM,
) -> Shape:
    """Celdas ocupadas (coordenadas del CAD en `unit_m`) → forma en el marco del ROV (m)."""
    idx = np.argwhere(fraction > 0)
    if len(idx) == 0:
        raise VoxelError("La forma no tiene ninguna celda ocupada")
    centres = (origin + (idx + 0.5) * cell) * unit_m - np.asarray(origin_cad_m)
    points = np.empty_like(centres)
    for row, (col, sign) in enumerate(axes.rows):
        points[:, row] = sign * centres[:, col]
    weights = fraction[idx[:, 0], idx[:, 1], idx[:, 2]] * (cell * unit_m) ** 3
    return Shape(points_m=points, weights_m3=weights, cell_m=cell * unit_m)
