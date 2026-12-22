"""Compresión con la profundidad y densidad del agua (incremento 6)."""

from __future__ import annotations

import dataclasses
import json

import pytest

from helpers import make_component
from rovlab.physics import (
    Component,
    DisplacementType,
    Environment,
    InputError,
    RovConfiguration,
    compute,
)
from rovlab.physics.depth import at_depth, volume_ratio
from rovlab.physics.hashing import _canonical  # pyright: ignore[reportPrivateUsage]
from rovlab.physics.water import seawater_density

WATER = Environment(water_density_kg_m3=1025.0)
CURVE = ((1000.0, 0.99), (3000.0, 0.96))


def foam(curve: tuple[tuple[float, float], ...] = CURVE, name: str = "espuma") -> Component:
    c = make_component(name, mass_kg=0.6, volume_m3=0.002, kind=DisplacementType.FOAM)
    return dataclasses.replace(c, compression=curve)


def test_volume_ratio_interpolates_and_flags_extrapolation() -> None:
    assert volume_ratio(CURVE, 0) == (1.0, False)  # (0, 1) implícito
    assert volume_ratio(CURVE, 500)[0] == pytest.approx(0.995)
    assert volume_ratio(CURVE, 2000)[0] == pytest.approx(0.975)
    ratio, extrapolated = volume_ratio(CURVE, 4000)
    assert extrapolated and ratio == pytest.approx(0.945)
    assert volume_ratio(((0.0, 1.0),), 100) == (1.0, True)


def test_at_depth_reduces_volume_and_buoyancy() -> None:
    hull = make_component("casco", mass_kg=10.0, volume_m3=0.012, cb=(0, 0, 0.01))
    cfg = RovConfiguration((hull, foam()))
    deep, notices = at_depth(cfg, 2000.0)
    assert deep.components[1].volume_m3 == pytest.approx(0.002 * 0.975)
    assert deep.components[0] == hull
    lost = compute(cfg, WATER).net_buoyancy_kg - compute(deep, WATER).net_buoyancy_kg
    assert lost == pytest.approx(1025.0 * 0.002 * 0.025)
    assert notices[0].code == "at_depth"
    assert at_depth(cfg, 0.0) == (cfg, ())


def test_extrapolation_and_foam_without_curve_are_warned() -> None:
    bare = make_component("sin curva", mass_kg=0.3, volume_m3=0.001, kind=DisplacementType.FOAM)
    cfg = RovConfiguration((foam(), bare))
    _, notices = at_depth(cfg, 5000.0)
    codes = {n.code for n in notices}
    assert {"compression_extrapolated", "foam_without_curve"} <= codes
    with pytest.raises(InputError):
        at_depth(cfg, -1.0)


def test_invalid_curves_are_rejected() -> None:
    for curve in (((100.0, 0.9), (50.0, 0.8)), ((100.0, 0.2),), ()):
        with pytest.raises(InputError):
            foam(curve)


def test_components_without_curve_keep_their_hash() -> None:
    c = make_component("pieza")
    assert "compression" not in json.loads(_canonical(c))
    assert "compression" in json.loads(_canonical(foam()))


def test_teos10_density() -> None:
    sea = seawater_density(35.0, 15.0, 0.0)
    assert sea.density_kg_m3 == pytest.approx(1025.97, abs=0.05)
    assert sea.method.startswith("TEOS-10")
    fresh = seawater_density(0.0, 20.0, 0.0)
    assert fresh.density_kg_m3 == pytest.approx(998.2, abs=0.05)
    deep = seawater_density(35.0, 4.0, 1000.0)
    assert deep.pressure_dbar == pytest.approx(1008, abs=3)
    assert deep.density_kg_m3 - seawater_density(35.0, 4.0, 0.0).density_kg_m3 == pytest.approx(
        4.6, abs=0.3
    )
    with pytest.raises(InputError):
        seawater_density(50.0, 15.0)
