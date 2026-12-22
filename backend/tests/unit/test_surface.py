"""Flotación en superficie: casos con solución analítica (cajas)."""

from __future__ import annotations

import math

import numpy as np
import pytest
from tests.helpers import make_component

from rovlab.physics import Environment, InputError, RovConfiguration
from rovlab.physics.surface import Shape, shape_from_bytes, shape_to_bytes, surface_equilibrium

WATER = Environment(water_density_kg_m3=1000.0, gravity_m_s2=9.81)
L, B, D = 0.6, 0.3, 0.2  # caja de 0,6 × 0,3 × 0,2 m centrada en el origen
CELL = 0.01


def box_shape(
    length: float = L, beam: float = B, depth: float = D, cell: float = CELL, centre=(0, 0, 0)
) -> Shape:
    xs = np.arange(-length / 2 + cell / 2, length / 2, cell)
    ys = np.arange(-beam / 2 + cell / 2, beam / 2, cell)
    zs = np.arange(-depth / 2 + cell / 2, depth / 2, cell)
    grid = np.stack(np.meshgrid(xs, ys, zs, indexing="ij"), axis=-1).reshape(-1, 3)
    return Shape(
        points_m=grid + np.array(centre, dtype=float),
        weights_m3=np.full(len(grid), cell**3),
        cell_m=cell,
    )


def box_config(draft: float, cg=(0.0, 0.0, 0.0)) -> RovConfiguration:
    mass = 1000.0 * L * B * draft
    return RovConfiguration(
        (make_component("caja", mass_kg=mass, volume_m3=L * B * D, cg=cg, cb=(0.0, 0.0, 0.0)),)
    )


def test_upright_box_matches_analytic_draft_and_metacentric_heights() -> None:
    draft = 0.08
    r = surface_equilibrium(box_config(draft), WATER, [box_shape()])
    assert r.floats and r.stable
    assert r.attitude is not None
    assert abs(r.attitude.bow_up_deg) < 1e-6 and abs(r.attitude.heel_starboard_deg) < 1e-6
    assert r.draft_m == pytest.approx(draft, abs=1e-9)
    assert r.freeboard_m == pytest.approx(D - draft, abs=1e-9)
    assert r.waterplane_area_m2 == pytest.approx(L * B, rel=1e-9)
    assert r.emerged_volume_fraction == pytest.approx(1 - draft / D, abs=1e-9)
    bg = D / 2 - draft / 2  # G en el centro de la caja, B a mitad del calado

    # La rejilla integra y² con la regla del punto medio: I = b³/12 · (1 − (celda/b)²).
    def bm(b: float) -> float:
        return b**2 / 12 * (1 - (CELL / b) ** 2) / draft

    assert r.gm_transverse_m == pytest.approx(bm(B) - bg, rel=1e-9)
    assert r.gm_longitudinal_m == pytest.approx(bm(L) - bg, rel=1e-9)
    assert r.cg_depth_m == pytest.approx(-(D / 2 - draft), abs=1e-9)  # G 2 cm sobre el agua
    assert r.shaped_volume_fraction == 1.0


def test_aft_centre_of_gravity_trims_by_the_stern() -> None:
    draft, shift = 0.08, 0.01
    r = surface_equilibrium(box_config(draft, cg=(-shift, 0.0, 0.0)), WATER, [box_shape()])
    assert r.floats and r.stable and r.attitude is not None
    gm_l = L**2 / (12 * draft) - (D / 2 - draft / 2)
    # Pequeños ángulos: tan θ ≈ Δx / GM_L, con la proa hacia arriba si el CG va a popa.
    assert r.attitude.bow_up_rad == pytest.approx(math.atan(shift / gm_l), rel=0.03)
    assert abs(r.attitude.heel_starboard_deg) < 1e-6


def test_port_centre_of_gravity_heels_to_port() -> None:
    r = surface_equilibrium(box_config(0.08, cg=(0.0, 0.005, 0.0)), WATER, [box_shape()])
    assert r.attitude is not None and r.attitude.heel_starboard_deg < -1


def test_high_centre_of_gravity_capsizes_upright_and_finds_heeled_equilibrium() -> None:
    # Caja estrecha con el CG muy alto: derecha es inestable (GM_T < 0).
    draft = 0.08
    cfg = box_config(draft, cg=(0.0, 0.0, 0.09))
    assert B**2 / (12 * draft) - (0.09 + D / 2 - draft / 2) < 0
    r = surface_equilibrium(cfg, WATER, [box_shape()])
    assert r.floats and r.stable and r.attitude is not None
    assert abs(r.attitude.heel_starboard_deg) > 20
    assert r.gm_transverse_m is not None and r.gm_transverse_m > 0
    codes = {n.code for n in r.notices}
    assert {"surface_large_angle", "upright_unstable"} <= codes


def test_heavier_than_water_sinks() -> None:
    cfg = RovConfiguration((make_component("caja", mass_kg=40.0, volume_m3=L * B * D),))
    r = surface_equilibrium(cfg, WATER, [box_shape()])
    assert not r.floats
    assert r.notices[0].code == "sinks"
    assert r.reserve_buoyancy_kg == pytest.approx(1000 * L * B * D - 40.0)


def test_shape_is_scaled_and_moved_to_the_component_volume_and_centre() -> None:
    # La misma caja guardada desplazada y con la mitad de volumen: el resultado no cambia
    # (se escala al volumen y se centra en el CB del componente), pero se avisa.
    small = box_shape(centre=(0.3, 0.1, 0.0))
    small = Shape(small.points_m, small.weights_m3 / 2, small.cell_m)
    a = surface_equilibrium(box_config(0.08), WATER, [box_shape()])
    b = surface_equilibrium(box_config(0.08), WATER, [small])
    assert b.draft_m == pytest.approx(a.draft_m, abs=1e-9)
    assert b.gm_transverse_m == pytest.approx(a.gm_transverse_m, rel=1e-9)
    assert any(n.code == "shape_volume_mismatch" for n in b.notices)


def test_shapeless_components_are_cubes_and_are_reported() -> None:
    cfg = RovConfiguration(
        (
            make_component("caja", mass_kg=14.0, volume_m3=L * B * D, cb=(0.0, 0.0, 0.0)),
            make_component("boya", mass_kg=0.1, volume_m3=0.001, cg=(0.2, 0.0, 0.12)),
        )
    )
    r = surface_equilibrium(cfg, WATER, [box_shape(), None])
    assert r.floats and r.stable
    assert r.shaped_volume_fraction == pytest.approx(0.036 / 0.037)
    assert [c.has_shape for c in r.components] == [True, False]
    assert any(n.code == "shapeless_components" for n in r.notices)
    # La boya está por encima del agua: fuera del todo.
    assert r.components[1].emerged_fraction == pytest.approx(1.0)


def test_external_load_counts_like_weight() -> None:
    from rovlab.physics import ExternalLoad

    base = box_config(0.06)
    with_load = RovConfiguration(
        base.components, (ExternalLoad("sumidero", -1000 * 9.81 * L * B * 0.02, (0, 0, 0)),)
    )
    r = surface_equilibrium(with_load, WATER, [box_shape()])
    assert r.draft_m == pytest.approx(0.08, abs=1e-9)


def test_shape_bytes_roundtrip_and_validation() -> None:
    shape = box_shape(cell=0.05)
    data = shape_to_bytes(shape)
    assert shape_to_bytes(shape_from_bytes(data)) == data
    back = shape_from_bytes(data)
    assert back.volume_m3 == pytest.approx(shape.volume_m3, rel=1e-6)
    with pytest.raises(InputError):
        shape_from_bytes(b"otra cosa")
    with pytest.raises(InputError):
        shape_from_bytes(data[:-4])


def test_heeled_equilibrium_matches_wall_sided_formula() -> None:
    # Costados rectos y sin que la cubierta entre en el agua ni el fondo salga:
    # GZ = sen φ (GM + BM tan²φ / 2) = 0  ⇒  tan φ = √(−2 GM / BM).
    draft, zg = 0.1, 0.03
    bm = B**2 / 12 * (1 - (CELL / B) ** 2) / draft
    gm = bm - (zg + D / 2 - draft / 2)
    assert gm < 0
    expected = math.degrees(math.atan(math.sqrt(-2 * gm / bm)))
    r = surface_equilibrium(box_config(draft, cg=(0.0, 0.0, zg)), WATER, [box_shape()])
    assert r.stable and r.attitude is not None
    assert abs(r.attitude.heel_starboard_deg) == pytest.approx(expected, rel=0.02)
    assert abs(r.attitude.bow_up_deg) < 1e-3
