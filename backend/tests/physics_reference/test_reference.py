"""Casos de referencia REF-xx (docs/especificacion/05-validacion.md §5.1).

Cada valor esperado está calculado a mano en el comentario del test.
"""

from __future__ import annotations

import math
from typing import Any

import pytest

from helpers import make_component
from rovlab.domain.quality import check_data_quality
from rovlab.importers.csv_import import import_csv_text
from rovlab.physics import (
    DisplacementType,
    Environment,
    RovConfiguration,
    cg_from_supports,
    compute,
    volume_from_apparent_mass,
)

SEA = Environment(water_density_kg_m3=1025.0)
FRESH = Environment(water_density_kg_m3=1000.0)


def _single(**kwargs: Any) -> RovConfiguration:
    return RovConfiguration((make_component(**kwargs),))


def test_ref01_positive_buoyancy_worked_example() -> None:
    # B = 1025·9,80665·0,050 = 502,590 N ; W = 45·9,80665 = 441,299 N
    # F_net = 61,291 N ; m_eq = 1025·0,050 − 45 = 6,25 kg
    r = compute(_single(mass_kg=45.0, volume_m3=0.050), SEA)
    assert r.buoyancy_n == pytest.approx(502.590812, abs=1e-5)
    assert r.weight_n == pytest.approx(441.29925, abs=1e-5)
    assert r.net_force_n == pytest.approx(61.291562, abs=1e-5)
    assert r.net_buoyancy_kg == pytest.approx(6.25, abs=1e-12)


def test_ref02_negative_buoyancy() -> None:
    r = compute(_single(mass_kg=60.0, volume_m3=0.050), SEA)
    assert r.net_force_n < 0
    assert r.net_buoyancy_kg == pytest.approx(1025 * 0.05 - 60)


def test_ref03_exactly_neutral() -> None:
    r = compute(_single(mass_kg=51.25, volume_m3=0.050), SEA)
    assert r.net_force_n == pytest.approx(0.0, abs=1e-9)


def test_ref04_two_equal_masses_symmetric_in_x() -> None:
    config = RovConfiguration(
        (
            make_component("proa", mass_kg=2.0, cg=(0.3, 0.0, 0.0)),
            make_component("popa", mass_kg=2.0, cg=(-0.3, 0.0, 0.0)),
        )
    )
    r = compute(config, FRESH)
    assert r.cg_m == pytest.approx((0.0, 0.0, 0.0), abs=1e-15)


def test_ref05_watertight_housing_cg_differs_from_cb() -> None:
    # Carcasa con las baterías abajo: CG 40 mm por debajo del centro de la envolvente.
    config = _single(
        kind=DisplacementType.WATERTIGHT,
        mass_kg=5.0,
        volume_m3=0.006,
        cg=(0.0, 0.0, -0.040),
        cb=(0.0, 0.0, 0.0),
    )
    r = compute(config, FRESH)
    assert r.cb_m == pytest.approx((0.0, 0.0, 0.0))
    assert r.cg_m == pytest.approx((0.0, 0.0, -0.040))
    assert r.bg_m == pytest.approx(0.040)


def test_ref06_bow_up_when_cb_forward_of_cg() -> None:
    # d = (0,01; 0; 0,05) m -> proa arriba atan(0,2) = 11,3099°
    r = compute(_single(cg=(0.0, 0.0, 0.0), cb=(0.01, 0.0, 0.05)), FRESH)
    assert r.attitude is not None
    assert r.attitude.bow_up_deg == pytest.approx(math.degrees(math.atan(0.2)))
    assert r.attitude.bow_up_deg == pytest.approx(11.3099, abs=1e-4)
    assert r.attitude.heel_starboard_deg == pytest.approx(0.0)


def test_ref07_heel_to_starboard_when_cb_to_port() -> None:
    # CB 10 mm a babor (Y+) -> el costado de babor sube -> escora a estribor 11,31°
    r = compute(_single(cg=(0.0, 0.0, 0.0), cb=(0.0, 0.01, 0.05)), FRESH)
    assert r.attitude is not None
    assert r.attitude.heel_starboard_deg == pytest.approx(11.3099, abs=1e-4)
    assert r.attitude.bow_up_deg == pytest.approx(0.0)


@pytest.mark.parametrize("cb_z", [0.0, -0.02])
def test_ref08_unstable_when_cb_not_above_cg(cb_z: float) -> None:
    r = compute(_single(cg=(0.0, 0.0, 0.0), cb=(0.01, 0.0, cb_z)), FRESH)
    assert r.attitude is None
    assert r.righting_stiffness_nm_per_rad is None
    assert "unstable" in {n.code for n in r.notices}


def test_ref09_volume_from_apparent_mass() -> None:
    # (2 − 0,5) / 1000 = 0,0015 m³ = 1,5 L
    assert volume_from_apparent_mass(2.0, 0.5, 1000.0) == pytest.approx(0.0015)
    # Pieza que flota: la báscula marca negativo al tirar de ella hacia abajo.
    assert volume_from_apparent_mass(2.0, -1.0, 1000.0) == pytest.approx(0.003)


def test_ref10_cg_from_two_supports() -> None:
    # 60 % en x = 0,4 y 40 % en x = −0,2 -> CG_x = 0,24 − 0,08 = 0,16 m
    x, _ = cg_from_supports([60.0, 40.0], [(0.4, 0.0), (-0.2, 0.0)])
    assert x == pytest.approx(0.16)


def test_ref13_flooded_counts_only_material_volume() -> None:
    # Bastidor inundado de aluminio: 2,7 kg / 2700 kg/m³ = 1 L de material.
    # La cavidad inundada (que no se declara) no debe sumar empuje.
    text = (
        "nombre;tipo;masa [kg];fuente_masa;densidad_material [kg/m3];"
        "cg_x [mm];cg_y [mm];cg_z [mm]\n"
        "Bastidor;inundado;2,7;medido;2700;0;0;0\n"
    )
    imported = import_csv_text(text)
    assert imported.config is not None
    (frame,) = imported.config.components
    assert frame.displacement_type is DisplacementType.FLOODED
    assert frame.volume_m3 == pytest.approx(0.001)
    r = compute(imported.config, FRESH)
    assert r.net_buoyancy_kg == pytest.approx(1.0 - 2.7)


def test_ref14_volume_entered_in_wrong_unit_is_flagged() -> None:
    # 1 L escrito en mm³ (1 000 000) en una columna declarada en m³.
    text = (
        "nombre;tipo;masa [kg];fuente_masa;volumen [m3];fuente_volumen;"
        "cg_x [mm];cg_y [mm];cg_z [mm]\n"
        "Carcasa;estanco;1,2;medido;1000000;solidworks;0;0;0\n"
    )
    imported = import_csv_text(text)
    assert imported.config is not None
    codes = {n.code for n in check_data_quality(imported.config)}
    assert "suspicious_volume" in codes
    assert "suspicious_density" in codes
