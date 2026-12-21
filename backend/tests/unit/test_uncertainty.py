from __future__ import annotations

import math

import pytest

from helpers import make_component
from rovlab.physics import Environment, ExternalLoad, InputError, RovConfiguration, Source
from rovlab.physics.uncertainty import DEFAULT_SIGMAS, Variable, propagate, used_sigmas

ENV = Environment(1000.0)


def _config(*components, loads=()):  # type: ignore[no-untyped-def]
    return RovConfiguration(tuple(components), tuple(loads))


def _rov(**kw):  # type: ignore[no-untyped-def]
    """Un casco que flota y un lastre bajo: equilibrio estable con proa algo arriba."""
    return _config(
        make_component(
            "casco", mass_kg=8.0, volume_m3=0.010, cg=(0.0, 0.0, 0.0), cb=(0.02, 0.0, 0.05), **kw
        ),
        make_component("lastre", mass_kg=1.5, volume_m3=0.0002, cg=(0.0, 0.0, -0.10), **kw),
    )


def test_zero_sigmas_reproduce_the_nominal_result() -> None:
    zero = {"mass_sigma_kg": 0.0, "volume_sigma_m3": 0.0, "position_sigma_m": 0.0}
    r = propagate(_rov(**zero), ENV, samples=500)
    assert r.net_buoyancy_kg.sigma == pytest.approx(0.0, abs=1e-12)
    assert r.net_buoyancy_kg.p2_5 == pytest.approx(r.net_buoyancy_kg.nominal)
    assert r.bow_up_deg is not None and r.bow_up_deg.sigma == pytest.approx(0.0, abs=1e-9)
    assert not r.buoyancy_inconclusive
    assert r.sensitivity == ()


def test_net_buoyancy_sigma_matches_the_analytic_value() -> None:
    # m_eq = ρ·ΣqV − Σqm es lineal: σ² = Σ q²(σm² + ρ²σV²)
    a = make_component(
        "a", mass_kg=2.0, volume_m3=0.003, quantity=2, mass_sigma_kg=0.05, volume_sigma_m3=1e-4
    )
    b = make_component("b", mass_kg=1.0, volume_m3=0.0, mass_sigma_kg=0.02, cg=(0, 0, -0.1))
    r = propagate(_config(a, b), ENV, samples=20_000)
    expected = math.sqrt(4 * (0.05**2 + (1000 * 1e-4) ** 2) + 0.02**2)
    assert r.net_buoyancy_kg.sigma == pytest.approx(expected, rel=0.03)


def test_same_seed_same_bands() -> None:
    first = propagate(_rov(), ENV, samples=2000)
    second = propagate(_rov(), ENV, samples=2000)
    assert first == second
    other = propagate(_rov(), ENV, samples=2000, seed=1)
    assert other.net_buoyancy_kg.sigma != first.net_buoyancy_kg.sigma


def test_default_sigmas_follow_the_source() -> None:
    measured = make_component("m", mass_kg=2.0, volume_m3=0.001, mass_source=Source.MEASURED)
    estimated = make_component("e", mass_kg=2.0, volume_m3=0.001, mass_source=Source.ESTIMATED)
    tiny = make_component("t", mass_kg=0.01, volume_m3=0.0, mass_source=Source.MEASURED)
    own = make_component("o", mass_kg=2.0, volume_m3=0.001, mass_sigma_kg=0.3)
    s = used_sigmas([measured, estimated, tiny, own])
    assert s[0].mass_kg == pytest.approx(2.0 * DEFAULT_SIGMAS.mass_rel[Source.MEASURED])
    assert s[1].mass_kg == pytest.approx(0.4)
    assert s[2].mass_kg == DEFAULT_SIGMAS.mass_floor_kg
    assert s[3].mass_kg == 0.3 and not s[3].mass_default and s[0].mass_default


def test_inconclusive_when_the_band_crosses_zero() -> None:
    almost_neutral = _config(
        make_component("casco", mass_kg=9.99, volume_m3=0.010, cb=(0, 0, 0.05),
                       mass_source=Source.ESTIMATED),
    )  # fmt: skip
    r = propagate(almost_neutral, ENV, samples=2000)
    assert abs(r.net_buoyancy_kg.nominal) < 0.02
    assert r.buoyancy_inconclusive
    clearly_floats = propagate(_rov(mass_source=Source.MEASURED), ENV, samples=2000)
    assert not clearly_floats.buoyancy_inconclusive


def test_sensitivity_points_at_the_uncertain_component() -> None:
    config = _config(
        make_component("casco", mass_kg=8.0, volume_m3=0.010, cb=(0.0, 0.0, 0.05),
                       mass_sigma_kg=0.0, volume_sigma_m3=0.0, position_sigma_m=0.0),
        make_component("popa", mass_kg=1.0, volume_m3=0.0, cg=(-0.3, 0, -0.05),
                       mass_sigma_kg=0.2, volume_sigma_m3=0.0, position_sigma_m=0.0),
    )  # fmt: skip
    r = propagate(config, ENV, samples=4000)
    top = r.sensitivity[0]
    assert (top.name, top.variable) == ("popa", Variable.MASS)
    assert top.net_buoyancy_share == pytest.approx(1.0, abs=0.02)
    assert top.pitch_share == pytest.approx(1.0, abs=0.05)


def test_external_loads_are_exact() -> None:
    load = ExternalLoad("tether", force_z_n=-2.0, point_m=(-0.2, 0.0, 0.0))
    base = propagate(_rov(), ENV, samples=2000)
    loaded = propagate(_config(*_rov().components, loads=[load]), ENV, samples=2000)
    shift = -2.0 / ENV.gravity_m_s2
    assert loaded.net_buoyancy_kg.nominal == pytest.approx(base.net_buoyancy_kg.nominal + shift)
    assert loaded.net_buoyancy_kg.sigma == pytest.approx(base.net_buoyancy_kg.sigma, rel=1e-9)


def test_unstable_samples_are_counted() -> None:
    # CB apenas 1 mm por encima del CG con posiciones inciertas: parte de las muestras vuelca
    config = _config(
        make_component("casco", mass_kg=9.0, volume_m3=0.010, cb=(0, 0, 0.001),
                       position_sigma_m=0.0),
        make_component("bloque", mass_kg=0.5, volume_m3=0.0, cg=(0, 0, 0.0),
                       position_sigma_m=0.02),
    )  # fmt: skip
    r = propagate(config, ENV, samples=2000)
    assert 0.05 < r.unstable_fraction < 0.95


def test_needs_enough_samples() -> None:
    with pytest.raises(InputError):
        propagate(_rov(), ENV, samples=10)
