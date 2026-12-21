"""Partes del importador CAD que no necesitan OpenCascade: nombres, JSON, ejes, voxels."""

from __future__ import annotations

import math

import numpy as np
import pytest

from rovlab.cad.frames import AxesError, parse_axes, to_rov
from rovlab.cad.model import (
    CadComponent,
    CadModel,
    CadPart,
    clean_name,
    model_from_dict,
    model_to_dict,
    unique_ids,
)
from rovlab.cad.voxel import envelope_from_triangles, subdivide


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("BR-101052-300_RevB^POD_PMMA_Assem", "BR-101052-300_RevB"),
        ("Trasera_V3_^10inchRov_Predeterminado", "Trasera_V3"),
        ("DelanteraMedia_10inchROV_Predeterminado", "DelanteraMedia"),
        ("Bateria _Simu^10inchRov_Predeterminado", "Bateria _Simu"),
        ("10inchRov", "10inchRov"),
    ],
)
def test_clean_name(raw: str, expected: str) -> None:
    assert clean_name(raw, "10inchRov") == expected


def test_unique_ids_only_numbers_repeated_names() -> None:
    assert unique_ids(["A", "B", "A", "C", "A"]) == ["A #1", "B", "A #2", "C", "A #3"]


def test_model_json_roundtrip() -> None:
    model = CadModel(
        source_name="x.step",
        sha256="abc",
        root_name="R",
        components=(
            CadComponent("A", "A", (CadPart("A", 1e-3, (0.1, 0.2, 0.3)),)),
            CadComponent(
                "B", "B", (CadPart("B/p1", 1e-4, (0, 0, 0)), CadPart("B/p2", 3e-4, (0, 0, 0.4)))
            ),
        ),
        warnings=("w",),
    )
    assert model_from_dict(model_to_dict(model)) == model
    b = model.component("B")
    assert b.is_assembly and not model.component("A").is_assembly
    assert b.centroid_m == pytest.approx((0.0, 0.0, 0.3))


class TestAxes:
    def test_solidworks_z_forward_y_up(self) -> None:
        axes = parse_axes("z,x,y")
        # Punto 100 mm a proa (Z_sw), 20 mm en X_sw, 5 mm arriba (Y_sw)
        assert axes.apply((0.02, 0.005, 0.1)) == (0.1, 0.02, 0.005)

    def test_signs_and_origin(self) -> None:
        axes = parse_axes("-z,-x,y")
        assert to_rov((1.0, 2.0, 3.0), axes, (1.0, 1.0, 1.0)) == (-2.0, -0.0, 1.0)

    @pytest.mark.parametrize("spec", ["z,x,-y", "x,z,y", "y,x,z"])
    def test_reflections_are_rejected(self, spec: str) -> None:
        with pytest.raises(AxesError, match="refleja"):
            parse_axes(spec)

    @pytest.mark.parametrize("spec", ["z,x", "z,z,y", "z,x,w"])
    def test_invalid_specs(self, spec: str) -> None:
        with pytest.raises(AxesError):
            parse_axes(spec)


# --- voxels --------------------------------------------------------------------------


def box_triangles(lo: tuple[float, float, float], hi: tuple[float, float, float]) -> np.ndarray:
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    v = np.array(
        [
            [x0, y0, z0],
            [x1, y0, z0],
            [x1, y1, z0],
            [x0, y1, z0],
            [x0, y0, z1],
            [x1, y0, z1],
            [x1, y1, z1],
            [x0, y1, z1],
        ]
    )
    faces = [
        (0, 1, 2), (0, 2, 3), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
        (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7),
    ]  # fmt: skip
    return v[np.array(faces)]


def test_subdivide_limits_edge_length_and_keeps_area() -> None:
    tri = np.array([[[0.0, 0.0, 0.0], [50.0, 0.0, 0.0], [0.0, 2.0, 0.0]]])
    out = subdivide(tri, 1.0)
    edges = np.linalg.norm(out[:, [1, 2, 0]] - out, axis=2)
    assert edges.max() <= 1.0 + 1e-12
    area = 0.5 * np.linalg.norm(np.cross(out[:, 1] - out[:, 0], out[:, 2] - out[:, 0]), axis=1)
    assert area.sum() == pytest.approx(50.0)


def test_hollow_box_envelope_fills_the_cavity() -> None:
    # Caja de 40 mm con pared de 2 mm: material ≈ 40³ − 36³, envolvente = 40³.
    outer = box_triangles((0, 0, 0), (40, 40, 40))
    inner = box_triangles((2, 2, 2), (38, 38, 38))
    solid = envelope_from_triangles(np.concatenate([outer, inner]), voxel=1.0, closing=2.0)
    assert solid.volume == pytest.approx(40**3, rel=0.08)
    assert solid.centroid == pytest.approx((20, 20, 20), abs=0.6)
    assert solid.contains((20.0, 20.0, 20.0))
    assert not solid.contains((60.0, 20.0, 20.0))


def test_small_gaps_are_closed_but_open_ends_are_not() -> None:
    # Tubo cuadrado de 40×40×100 sin tapas: no encierra nada.
    walls = [
        box_triangles((0, 0, 0), (2, 40, 100)),
        box_triangles((38, 0, 0), (40, 40, 100)),
        box_triangles((0, 0, 0), (40, 2, 100)),
        box_triangles((0, 38, 0), (40, 40, 100)),
    ]
    open_tube = envelope_from_triangles(np.concatenate(walls), voxel=1.0, closing=2.0)
    assert open_tube.volume < 0.5 * 40 * 40 * 100
    # Con tapas separadas 1 mm del tubo: el cierre de 3 mm las une y rellena el interior.
    caps = [box_triangles((0, 0, -3), (40, 40, -1)), box_triangles((0, 0, 101), (40, 40, 103))]
    closed = envelope_from_triangles(np.concatenate([*walls, *caps]), voxel=1.0, closing=3.0)
    assert closed.volume == pytest.approx(40 * 40 * 106, rel=0.08)
    assert closed.contains((20.0, 20.0, 50.0))


def test_volume_converges_with_voxel_size() -> None:
    tris = box_triangles((0, 0, 0), (30, 30, 30))
    coarse = envelope_from_triangles(tris, voxel=2.0, closing=2.0).volume
    fine = envelope_from_triangles(tris, voxel=0.5, closing=1.0).volume
    assert abs(fine - 30**3) < abs(coarse - 30**3) or math.isclose(fine, 30**3, rel_tol=0.02)


def test_surface_fraction_distinguishes_inside_from_surrounding() -> None:
    shell = [box_triangles((0, 0, 0), (40, 40, 40)), box_triangles((2, 2, 2), (38, 38, 38))]
    hull = envelope_from_triangles(np.concatenate(shell), voxel=1.0, closing=2.0)
    inner = box_triangles((10, 10, 10), (30, 30, 30))
    assert hull.surface_fraction_inside(inner) == pytest.approx(1.0)
    # Marco que rodea la caja: su centroide (20, 20, 20) está dentro; su superficie, no.
    frame = np.concatenate(
        [
            box_triangles((-10, -10, 15), (50, -2, 25)),
            box_triangles((-10, 42, 15), (50, 50, 25)),
            box_triangles((-10, -2, 15), (-2, 42, 25)),
            box_triangles((42, -2, 15), (50, 42, 25)),
        ]
    )
    assert hull.contains((20.0, 20.0, 20.0))
    assert hull.surface_fraction_inside(frame) == pytest.approx(0.0)
