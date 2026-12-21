"""Propiedades que el motor debe cumplir para cualquier entrada (hypothesis)."""

from __future__ import annotations

import dataclasses
import random

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from helpers import make_component
from rovlab.physics import Component, Environment, RovConfiguration, compute
from rovlab.physics.ballast_solver import (
    LEAD_DENSITY,
    MountKind,
    MountPoint,
    Objective,
    SolverInput,
    apply_changes,
    check,
    solve,
)
from rovlab.physics.hydrostatics import COINCIDENT_CENTRES_M

FRESH = Environment(water_density_kg_m3=1000.0)

coord = st.floats(min_value=-1.0, max_value=1.0, allow_nan=False)
point = st.tuples(coord, coord, coord)


@st.composite
def components(draw: st.DrawFn) -> Component:
    return make_component(
        name=draw(st.text(min_size=1, max_size=8).filter(str.strip)),
        mass_kg=draw(st.floats(min_value=0.01, max_value=50.0)),
        volume_m3=draw(st.floats(min_value=1e-5, max_value=0.05)),
        cg=draw(point),
        cb=draw(st.one_of(st.none(), point)),
        quantity=draw(st.integers(min_value=1, max_value=4)),
    )


configs = st.lists(components(), min_size=1, max_size=12).map(
    lambda cs: RovConfiguration(tuple(cs))
)


def _shift(c: Component, t: tuple[float, float, float]) -> Component:
    def mv(p: tuple[float, float, float]) -> tuple[float, float, float]:
        return (p[0] + t[0], p[1] + t[1], p[2] + t[2])

    return dataclasses.replace(c, cg_m=mv(c.cg_m), cb_m=None if c.cb_m is None else mv(c.cb_m))


@settings(max_examples=200)
@given(configs, point)
def test_translation_moves_centres_and_keeps_attitude(
    config: RovConfiguration, t: tuple[float, float, float]
) -> None:
    moved = RovConfiguration(tuple(_shift(c, t) for c in config.components))
    a, b = compute(config, FRESH), compute(moved, FRESH)
    for i in range(3):
        assert b.cg_m[i] == pytest.approx(a.cg_m[i] + t[i], abs=1e-9)
        assert b.cb_m[i] == pytest.approx(a.cb_m[i] + t[i], abs=1e-9)
        assert b.cb_minus_cg_m[i] == pytest.approx(a.cb_minus_cg_m[i], abs=1e-9)
    assert b.net_buoyancy_kg == pytest.approx(a.net_buoyancy_kg)
    # La clasificación estable/inestable solo puede cambiar por redondeo si d está justo
    # en la tolerancia geométrica; fuera de ese filo debe coincidir.
    on_edge = any(
        abs(value - COINCIDENT_CENTRES_M) < 1e-9 for value in (a.bg_m, a.cb_minus_cg_m[2])
    )
    if not on_edge:
        assert (a.attitude is None) == (b.attitude is None)
    if a.attitude is not None and b.attitude is not None and a.bg_m > 1e-4:
        assert b.attitude.bow_up_rad == pytest.approx(a.attitude.bow_up_rad, abs=1e-6)
        assert b.attitude.heel_starboard_rad == pytest.approx(
            a.attitude.heel_starboard_rad, abs=1e-6
        )


@settings(max_examples=200)
@given(configs, st.integers(min_value=2, max_value=5))
def test_scaling_quantities_keeps_centres(config: RovConfiguration, k: int) -> None:
    scaled = RovConfiguration(
        tuple(dataclasses.replace(c, quantity=c.quantity * k) for c in config.components)
    )
    a, b = compute(config, FRESH), compute(scaled, FRESH)
    assert b.cg_m == pytest.approx(a.cg_m, abs=1e-9)
    assert b.cb_m == pytest.approx(a.cb_m, abs=1e-9)
    assert b.net_buoyancy_kg == pytest.approx(k * a.net_buoyancy_kg, rel=1e-9, abs=1e-9)


@settings(max_examples=200)
@given(configs, st.floats(min_value=0.01, max_value=10.0))
def test_adding_neutral_component_at_centres_changes_nothing(
    config: RovConfiguration, volume_l: float
) -> None:
    base = compute(config, FRESH)
    v = volume_l / 1000
    neutral = make_component(
        "neutro",
        mass_kg=FRESH.water_density_kg_m3 * v,
        volume_m3=v,
        cg=base.cg_m,
        cb=base.cb_m,
    )
    after = compute(RovConfiguration((*config.components, neutral)), FRESH)
    assert after.net_buoyancy_kg == pytest.approx(base.net_buoyancy_kg, abs=1e-9)
    assert after.cb_minus_cg_m == pytest.approx(base.cb_minus_cg_m, abs=1e-9)


@settings(max_examples=100)
@given(configs, st.randoms())
def test_component_order_does_not_matter(config: RovConfiguration, rnd: random.Random) -> None:
    shuffled = list(config.components)
    rnd.shuffle(shuffled)
    a = compute(config, FRESH)
    b = compute(RovConfiguration(tuple(shuffled)), FRESH)
    assert a.input_hash == b.input_hash
    assert b.cg_m == pytest.approx(a.cg_m, abs=1e-12)
    assert b.net_buoyancy_kg == pytest.approx(a.net_buoyancy_kg, abs=1e-12)


# --- solver de lastre (spec §5.1) -----------------------------------------------------------


@st.composite
def solver_cases(draw: st.DrawFn) -> tuple[RovConfiguration, SolverInput]:
    """Casco estable (CB sobre el CG) con algo de flotabilidad, y palancas al azar."""
    hull = make_component(
        "casco",
        mass_kg=10.0,
        volume_m3=draw(st.floats(min_value=0.0095, max_value=0.0115)),
        cg=(0.0, 0.0, 0.0),
        cb=(
            draw(st.floats(min_value=-0.01, max_value=0.01)),
            draw(st.floats(min_value=-0.005, max_value=0.005)),
            draw(st.floats(min_value=0.02, max_value=0.08)),
        ),
    )
    small = st.floats(min_value=-0.2, max_value=0.2)
    n = draw(st.integers(min_value=1, max_value=3))
    points = tuple(
        MountPoint(
            f"p{i}",
            draw(st.sampled_from(list(MountKind))),
            (draw(small), draw(small), draw(small)),
            draw(st.sampled_from([0.5, 1.0])),
            draw(st.sampled_from([0.05, 0.1])),
            LEAD_DENSITY,
        )
        for i in range(n)
    )
    # Espuma: cantidades en m³ (máximo 2 L en pasos de 0,25 L) y densidad de espuma
    points = tuple(
        p
        if p.kind is MountKind.BALLAST
        else dataclasses.replace(p, max_amount=0.002, step=0.00025, density_kg_m3=300.0)
        for p in points
    )
    objective = Objective(
        draw(st.floats(min_value=-0.5, max_value=0.5)),
        draw(st.floats(min_value=0.6, max_value=1.5)),
        pitch_tolerance_deg=draw(st.floats(min_value=0.5, max_value=5)),
        roll_tolerance_deg=draw(st.floats(min_value=0.5, max_value=5)),
    )
    return RovConfiguration((hull,)), SolverInput(points, (), objective, alternatives=5)


@settings(max_examples=40, deadline=None)
@given(solver_cases())
def test_solver_alternatives_are_what_the_engine_says(
    case: tuple[RovConfiguration, SolverInput],
) -> None:
    config, inp = case
    result = solve(config, FRESH, inp)
    for alt in result.alternatives:
        applied = compute(apply_changes(config, alt.additions, alt.moves), FRESH)
        # Lo que se muestra es exactamente lo que da el motor con los cambios aplicados…
        assert applied.input_hash == alt.result.input_hash
        # …y «cumple» significa que cumple las restricciones declaradas
        assert alt.meets == (check(applied, inp.objective) == [])
        for add in alt.additions:
            steps = add.amount / add.point.step
            assert abs(steps - round(steps)) < 1e-6  # múltiplo del incremento
            assert 0 < add.amount <= add.point.max_amount + 1e-9
    # Las que cumplen van primero
    flags = [a.meets for a in result.alternatives]
    assert flags == sorted(flags, reverse=True)
