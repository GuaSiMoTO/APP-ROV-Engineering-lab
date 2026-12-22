"""Mallas para el visor 3D.

- **Malla del CAD** (incremento 9): los triángulos de las caras del STEP, simplificados
  juntando los vértices cercanos dentro de cada cara (`cad_mesh`), con normales suavizadas
  por cara: las superficies curvas se ven lisas y las aristas vivas, como en el CAD. Se guarda
  con `mesh_to_bytes` junto a las formas.
- **Malla de celdas** (incremento 7, si no hay malla del CAD): las celdas de la forma
  (ADR 0007) agrupadas a la resolución de visualización (8 mm por defecto), dibujando las caras
  que separan una celda ocupada de una vacía. Aspecto «de bloques» pero fiel a la forma.
- Los componentes sin forma se dibujan como el cubo equivalente que usa la flotación en
  superficie.
"""

from __future__ import annotations

import json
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


MESH_MAGIC = b"ROVMALLA1\n"
MAX_MESH_VERTICES = 20_000_000
MAX_MESH_TRIANGLES = 20_000_000
DEFAULT_CAD_GRID_M = 0.001


@dataclass(frozen=True, slots=True)
class Mesh:
    """Triángulos indexados con los vértices compartidos. Sin normales, el visor calcula
    normales planas (glTF lo exige cuando faltan): es el aspecto de las mallas de celdas. Las
    del CAD llevan normales por vértice."""

    positions: FloatArray  # (n, 3) m
    indices: IndexArray  # (3m,)
    normals: FloatArray | None = None  # (n, 3), unitarias

    @property
    def triangle_count(self) -> int:
        return len(self.indices) // 3

    def translated(self, offset: Vec3) -> Mesh:
        shift = np.asarray(offset, dtype=np.float32)
        return Mesh(self.positions + shift, self.indices, self.normals)

    def centroid_m(self) -> Vec3:
        """Centro de la caja que la contiene."""
        if len(self.positions) == 0:
            return (0.0, 0.0, 0.0)
        lo, hi = self.positions.min(axis=0), self.positions.max(axis=0)
        c = (lo.astype(np.float64) + hi) / 2
        return (float(c[0]), float(c[1]), float(c[2]))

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


def vertex_normals(positions: NDArray[np.floating], indices: IndexArray) -> FloatArray:
    """Normales por vértice: media de las de sus triángulos, ponderada por el área."""
    tri = positions[indices.reshape(-1, 3)].astype(np.float64)
    face = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])  # longitud = 2 · área
    acc = np.zeros((len(positions), 3))
    for k in range(3):
        np.add.at(acc, indices.reshape(-1, 3)[:, k], face)
    length = np.linalg.norm(acc, axis=1, keepdims=True)
    acc = np.divide(acc, length, out=np.zeros_like(acc), where=length > 0)
    return acc.astype(np.float32)


def cad_mesh(
    triangles: NDArray[np.floating],
    face_ids: NDArray[np.integer],
    grid_m: float = DEFAULT_CAD_GRID_M,
) -> Mesh:
    """Malla del CAD simplificada: junta los vértices que caen en la misma celda de `grid_m`
    dentro de cada cara (nunca entre caras, para no redondear las aristas), quita los
    triángulos que degeneran y calcula normales suavizadas por cara."""
    tris = np.asarray(triangles, dtype=np.float64).reshape(-1, 3, 3)
    if len(tris) == 0:
        return Mesh(np.zeros((0, 3), dtype=np.float32), np.zeros(0, dtype=np.uint32))
    if len(tris) > MAX_MESH_TRIANGLES:
        raise ValueError(f"Demasiados triángulos para el visor ({len(tris)})")
    faces = np.repeat(np.asarray(face_ids, dtype=np.int64), 3)
    corners = tris.reshape(-1, 3)
    quantized = np.rint(corners / grid_m).astype(np.int64)
    keys = np.column_stack([faces, quantized])
    unique, inverse_flat = np.unique(keys, axis=0, return_inverse=True)
    inverse_flat = inverse_flat.reshape(-1)
    inverse = inverse_flat.reshape(-1, 3)
    ok = (inverse[:, 0] != inverse[:, 1]) & (inverse[:, 1] != inverse[:, 2])
    ok &= inverse[:, 0] != inverse[:, 2]
    used = inverse[ok]
    # Cada vértice se queda en la media de los puntos que ha juntado (no en el centro de la
    # celda), para no deformar la pieza.
    sums = np.zeros((len(unique), 3))
    np.add.at(sums, inverse_flat, corners)
    counts = np.bincount(inverse_flat, minlength=len(unique))[:, None]
    positions = sums / np.maximum(counts, 1)
    # Solo los vértices que siguen en algún triángulo.
    keep = np.unique(used)
    remap = np.full(len(unique), -1, dtype=np.int64)
    remap[keep] = np.arange(len(keep))
    indices = remap[used].astype(np.uint32).reshape(-1)
    pos = positions[keep]
    return Mesh(pos.astype(np.float32), indices, vertex_normals(pos, indices))


def mesh_to_bytes(mesh: Mesh) -> bytes:
    """Serialización estable de una malla con normales (mismos datos → mismos bytes)."""
    normals = mesh.normals
    if normals is None:
        normals = vertex_normals(mesh.positions, mesh.indices)
    header = json.dumps(
        {"vertices": len(mesh.positions), "triangles": mesh.triangle_count}, sort_keys=True
    ).encode()
    return b"".join(
        (
            MESH_MAGIC,
            header,
            b"\n",
            np.ascontiguousarray(mesh.positions, dtype="<f4").tobytes(),
            np.ascontiguousarray(normals, dtype="<f4").tobytes(),
            np.ascontiguousarray(mesh.indices, dtype="<u4").tobytes(),
        )
    )


def mesh_from_bytes(data: bytes) -> Mesh:
    if not data.startswith(MESH_MAGIC):
        raise ValueError("No es un fichero de malla de ROV Engineering Lab")
    end = data.find(b"\n", len(MESH_MAGIC))
    if end < 0 or end - len(MESH_MAGIC) > 1000:
        raise ValueError("Cabecera de malla no válida")
    try:
        header = json.loads(data[len(MESH_MAGIC) : end])
        nv, nt = int(header["vertices"]), int(header["triangles"])
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError("Cabecera de malla no válida") from exc
    if not (0 <= nv <= MAX_MESH_VERTICES and 0 <= nt <= MAX_MESH_TRIANGLES):
        raise ValueError("Malla demasiado grande")
    body = data[end + 1 :]
    if len(body) != nv * 24 + nt * 12:
        raise ValueError("Malla no válida: tamaño de los datos incorrecto")
    positions = np.frombuffer(body, dtype="<f4", count=3 * nv).reshape(nv, 3).copy()
    normals = np.frombuffer(body, dtype="<f4", count=3 * nv, offset=12 * nv).reshape(nv, 3).copy()
    indices = np.frombuffer(body, dtype="<u4", count=3 * nt, offset=24 * nv).copy()
    if nt and int(indices.max()) >= nv:
        raise ValueError("Malla no válida: índices fuera de rango")
    return Mesh(positions, indices, normals)


def cube_mesh(center: Vec3, volume_m3: float) -> Mesh:
    """Cubo del volumen dado centrado en `center` (componentes sin forma)."""
    side = volume_m3 ** (1 / 3)
    origin = np.asarray(center, dtype=np.float64) - side / 2
    return _faces(np.ones((1, 1, 1), dtype=bool), origin, side)
