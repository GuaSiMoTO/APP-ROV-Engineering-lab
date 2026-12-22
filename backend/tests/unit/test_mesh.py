"""Mallas y glTF del visor 3D (incremento 7)."""

from __future__ import annotations

import struct

import numpy as np
import pytest

from rovlab.cad.gltf import CHUNK_BIN, MeshNode, glb_bytes, read_glb
from rovlab.cad.mesh import Mesh, cube_mesh, shape_mesh
from rovlab.physics.surface import Shape


def box(size: tuple[float, float, float], cell: float, fraction: float = 1.0) -> Shape:
    axes = [np.arange(-s / 2 + cell / 2, s / 2 - cell / 4, cell) for s in size]
    grid = np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, 3)
    return Shape(grid + 0.5, np.full(len(grid), fraction * cell**3), cell)


def _signed_volume(positions: np.ndarray, indices: np.ndarray) -> float:
    tri = positions[indices.reshape(-1, 3)].astype(np.float64)
    return float(np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() / 6)


def test_box_mesh_is_closed_outward_and_exact() -> None:
    a, b, c = 0.2, 0.096, 0.064  # múltiplos de la celda de visualización (8 mm)
    mesh = shape_mesh(box((a, b, c), 0.004), resolution_m=0.008)
    assert mesh.area_m2() == pytest.approx(2 * (a * b + a * c + b * c), rel=1e-5)
    # Volumen con signo positivo: todas las caras miran hacia fuera.
    assert _signed_volume(mesh.positions, mesh.indices) == pytest.approx(a * b * c, rel=1e-5)
    lo, hi = mesh.positions.min(axis=0), mesh.positions.max(axis=0)
    assert lo == pytest.approx([0.5 - a / 2, 0.5 - b / 2, 0.5 - c / 2], abs=1e-6)
    assert hi == pytest.approx([0.5 + a / 2, 0.5 + b / 2, 0.5 + c / 2], abs=1e-6)
    # Si no es múltiplo, los bloques del borde se dibujan enteros (crece media celda o menos).
    coarse = shape_mesh(box((a, 0.1, c), 0.004), resolution_m=0.008)
    assert coarse.positions[:, 1].max() - coarse.positions[:, 1].min() == pytest.approx(0.104)
    # Vértices compartidos: una caja cerrada cumple V − A + C = 2.
    faces = mesh.triangle_count // 2
    edges = faces * 4 // 2
    assert len(mesh.positions) - edges + faces == 2


def test_thin_parts_are_kept_and_hollow_parts_stay_hollow() -> None:
    thin = shape_mesh(box((0.1, 0.1, 0.004), 0.004), resolution_m=0.008)
    assert thin.triangle_count > 0  # una placa de 4 mm con celdas de 8 mm se sigue viendo
    outer = box((0.1, 0.1, 0.1), 0.005)
    inner = np.all(np.abs(outer.points_m - 0.5) < 0.03, axis=1)
    hollow = Shape(outer.points_m[~inner], outer.weights_m3[~inner], outer.cell_m)
    mesh = shape_mesh(hollow, resolution_m=0.005)
    assert _signed_volume(mesh.positions, mesh.indices) == pytest.approx(hollow.volume_m3, rel=1e-5)


def test_cube_mesh_has_the_volume() -> None:
    mesh = cube_mesh((0.1, -0.2, 0.3), 0.008)
    assert _signed_volume(mesh.positions, mesh.indices) == pytest.approx(0.008)
    assert mesh.positions.mean(axis=0) == pytest.approx([0.1, -0.2, 0.3])


def test_glb_is_valid_and_names_the_components() -> None:
    a = cube_mesh((0, 0, 0), 0.001)
    b = shape_mesh(box((0.05, 0.05, 0.05), 0.005), 0.005)
    data = glb_bytes(
        [
            MeshNode("A", a, extras={"component_id": 7}),
            MeshNode("B", b, (1, 0, 0, 0.5), {"component_id": 8}),
            MeshNode("vacío", Mesh(a.positions[:0], a.indices[:0])),
        ],
        extras={"rov": "R1"},
    )
    assert data[:4] == b"glTF"
    assert struct.unpack_from("<I", data, 8)[0] == len(data)
    doc, binary = read_glb(data)
    assert doc["asset"]["version"] == "2.0"
    root = doc["nodes"][0]
    assert root["name"] == "ROV" and root["children"] == [1, 2]  # el vacío se omite
    assert [n["extras"]["component_id"] for n in doc["nodes"][1:]] == [7, 8]
    assert doc["materials"][1]["alphaMode"] == "BLEND"
    assert doc["scenes"][0]["extras"] == {"rov": "R1"}
    assert len(binary) == doc["buffers"][0]["byteLength"]
    for view in doc["bufferViews"]:
        assert view["byteOffset"] % 4 == 0
        assert view["byteOffset"] + view["byteLength"] <= len(binary)
    pos = doc["accessors"][doc["meshes"][0]["primitives"][0]["attributes"]["POSITION"]]
    assert pos["count"] == len(a.positions)
    assert pos["min"] == pytest.approx(a.positions.min(axis=0).tolist())
    assert CHUNK_BIN == 0x004E4942


# --- malla del CAD (incremento 9) -------------------------------------------------------------


def _cad_box(side: float, n: int) -> tuple[np.ndarray, np.ndarray]:
    """Caja triangulada como la daría OpenCascade: cada cara del CAD con su propia rejilla
    n×n de vértices (repetidos entre caras), normales hacia fuera."""
    tris: list[np.ndarray] = []
    faces: list[int] = []
    t = np.linspace(-side / 2, side / 2, n + 1)
    face = 0
    for axis in range(3):
        u, v = (axis + 1) % 3, (axis + 2) % 3
        for sign in (1, -1):
            for i in range(n):
                for j in range(n):
                    quad = []
                    for a, b in ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)):
                        p = np.zeros(3)
                        p[axis] = sign * side / 2
                        p[u], p[v] = t[a], t[b]
                        quad.append(p)
                    q = quad if sign > 0 else quad[::-1]
                    tris += [np.array([q[0], q[1], q[2]]), np.array([q[0], q[2], q[3]])]
                    faces += [face, face]
            face += 1
    return np.array(tris), np.array(faces)


def test_cad_mesh_keeps_sharp_edges_and_simplifies_inside_each_face() -> None:
    from rovlab.cad.mesh import cad_mesh, mesh_from_bytes, mesh_to_bytes

    tris, faces = _cad_box(0.1, 10)  # 1200 triángulos, rejilla de 1 cm
    fine = cad_mesh(tris, faces, grid_m=0.001)
    assert fine.triangle_count == 1200
    # Los vértices se comparten dentro de cada cara pero no entre caras: 6 · 11².
    assert len(fine.positions) == 6 * 11 * 11
    assert fine.area_m2() == pytest.approx(0.06, rel=1e-6)
    assert _signed_volume(fine.positions, fine.indices) == pytest.approx(1e-3, rel=1e-6)
    # Normales de cara plana, sin redondear las aristas: cada una es un eje.
    assert fine.normals is not None
    assert np.allclose(np.abs(fine.normals).max(axis=1), 1.0, atol=1e-6)

    coarse = cad_mesh(tris, faces, grid_m=0.03)  # junta vértices: menos triángulos
    assert 0 < coarse.triangle_count < fine.triangle_count
    lo, hi = coarse.positions.min(axis=0), coarse.positions.max(axis=0)
    assert np.allclose(lo, -0.05, atol=1e-6) and np.allclose(hi, 0.05, atol=1e-6)

    back = mesh_from_bytes(mesh_to_bytes(fine))
    assert np.array_equal(back.positions, fine.positions)
    assert np.array_equal(back.indices, fine.indices)
    assert back.normals is not None and np.allclose(back.normals, fine.normals)
    with pytest.raises(ValueError):
        mesh_from_bytes(mesh_to_bytes(fine)[:-4])


def test_glb_carries_normals_of_cad_meshes() -> None:
    from rovlab.cad.mesh import cad_mesh

    tris, faces = _cad_box(0.1, 2)
    doc, binary = read_glb(glb_bytes([MeshNode("caja", cad_mesh(tris, faces))]))
    attributes = doc["meshes"][0]["primitives"][0]["attributes"]
    assert set(attributes) == {"POSITION", "NORMAL"}
    assert doc["accessors"][attributes["NORMAL"]]["count"] == 6 * 3 * 3
    assert len(binary) == doc["buffers"][0]["byteLength"]
