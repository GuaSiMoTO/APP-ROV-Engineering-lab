from __future__ import annotations

import math

import numpy as np
import pytest

from helpers import make_component
from rovlab.physics import Environment, InputError, RovConfiguration, compute
from rovlab.physics.ballast_solver import (
    LEAD_DENSITY,
    Minimize,
    MountKind,
    MountPoint,
    Movable,
    Objective,
    SolverInput,
    _Model,
    apply_changes,
    solve,
)
from rovlab.physics.model import DisplacementType

ENV = Environment(1000.0)
METHODS = ["exhaustive", "optimization"]
LEAD_FACTOR = 1 - 1000.0 / LEAD_DENSITY  # flotabilidad que quita cada kg de plomo


def _hull(
    net_kg: float = 1.0, cb: tuple[float, float, float] = (0.0, 0.0, 0.05)
) -> RovConfiguration:
    """Casco con CG en el origen y la flotabilidad neta pedida (ρ = 1000)."""
    mass = 10.0
    return RovConfiguration(
        (make_component("casco", mass_kg=mass, volume_m3=(mass + net_kg) / 1000.0, cb=cb),)
    )


def _lead(name: str, x: float, z: float = -0.1, max_kg: float = 2.0, y: float = 0.0) -> MountPoint:
    return MountPoint(name, MountKind.BALLAST, (x, y, z), max_kg, 0.05, LEAD_DENSITY)


@pytest.mark.parametrize("method", METHODS)
def test_ref12_single_point_unique_solution(method: str) -> None:
    # REF-12: +1 kg de flotabilidad, plomo bajo el CG, objetivo [0, 0,05] kg
    # Solución analítica: m ∈ [0,95, 1] / LEAD_FACTOR = [1,042, 1,097] kg → con pasos de 50 g, 1,05
    inp = SolverInput((_lead("quilla", 0.0),), (), Objective(0.0, 0.05), method=method)
    r = solve(_hull(), ENV, inp)
    best = r.alternatives[0]
    assert best.meets
    (add,) = best.additions
    assert add.amount == pytest.approx(1.05)
    assert best.result.net_buoyancy_kg == pytest.approx(1 - 1.05 * LEAD_FACTOR)


@pytest.mark.parametrize("method", METHODS)
def test_two_points_balance_moment_and_buoyancy(method: str) -> None:
    # Plomo a proa y a popa simétricos: la solución analítica es repartirlo a partes iguales
    # (≈ 0,548 kg cada uno); se espera algo a menos de un incremento de eso.
    points = (_lead("proa", 0.2), _lead("popa", -0.2))
    inp = SolverInput(points, (), Objective(0.0, 0.1, pitch_tolerance_deg=2.0), method=method)
    r = solve(_hull(), ENV, inp)
    both = [a for a in r.alternatives if len(a.additions) == 2]
    assert both and both[0].meets
    amounts = sorted(a.amount for a in both[0].additions)
    analytic = 0.5 * 1.0 / LEAD_FACTOR
    assert all(abs(x - analytic) <= 0.05 + 1e-9 for x in amounts)


@pytest.mark.parametrize("method", METHODS)
def test_moving_a_component_fixes_pitch_without_adding_mass(method: str) -> None:
    # Batería de 2 kg desplazada 30 mm hacia popa: la proa sube. Moverla 30 mm a proa la nivela.
    config = RovConfiguration(
        (
            make_component("casco", mass_kg=8.0, volume_m3=0.0102, cb=(0.0, 0.0, 0.05)),
            make_component("batería", mass_kg=2.0, volume_m3=0.0, cg=(-0.03, 0.0, 0.0)),
        )
    )
    assert compute(config, ENV).attitude.bow_up_deg > 5  # type: ignore[union-attr]
    movable = Movable(1, (-0.05, 0.0, 0.0), (0.08, 0.0, 0.0), 0.01)
    inp = SolverInput((), (movable,), Objective(0.0, 0.5, pitch_tolerance_deg=0.5), method=method)
    r = solve(config, ENV, inp)
    best = r.alternatives[0]
    assert best.meets and best.added_mass_kg == 0
    (move,) = best.moves
    assert move.name == "batería"
    assert move.shift_m[0] == pytest.approx(0.03)
    assert abs(best.result.attitude.bow_up_deg) < 0.5  # type: ignore[union-attr]


def test_the_fast_model_matches_the_engine() -> None:
    config = RovConfiguration(
        (
            make_component("casco", mass_kg=8.0, volume_m3=0.0102, cb=(0.01, 0.005, 0.05)),
            make_component("batería", mass_kg=2.0, volume_m3=0.0005, cg=(-0.03, 0.01, -0.02),
                           cb=(-0.03, 0.01, -0.01)),
        )
    )  # fmt: skip
    points = (
        _lead("proa", 0.2, y=0.03),
        MountPoint("espuma", MountKind.FOAM, (-0.2, 0.0, 0.1), 0.002, 0.00025, 300.0),
    )
    inp = SolverInput(points, (Movable(1, (-0.05, -0.02, 0), (0.05, 0.02, 0), 0.01),))
    model = _Model(config, ENV, inp)
    rng = np.random.default_rng(1)
    for _ in range(20):
        x = np.array([v.lo + (v.hi - v.lo) * rng.random() for v in model.vars])
        ev = model.evaluate(x[None, :])
        from rovlab.physics.ballast_solver import _decode

        additions, moves = _decode(model, inp, config, x)
        exact = compute(apply_changes(config, additions, moves), ENV)
        assert ev.meq[0] == pytest.approx(exact.net_buoyancy_kg, abs=1e-9)
        assert ev.pitch[0] == pytest.approx(exact.attitude.bow_up_deg, abs=1e-7)  # type: ignore[union-attr]
        assert ev.roll[0] == pytest.approx(exact.attitude.heel_starboard_deg, abs=1e-7)  # type: ignore[union-attr]


def test_apply_changes_builds_new_components_and_keeps_the_source() -> None:
    config = _hull()
    # Sobre la vertical del CG, para no crear cabeceo
    foam = MountPoint("popa", MountKind.FOAM, (0.0, 0.0, 0.1), 0.002, 0.00025, 300.0)
    r = solve(config, ENV, SolverInput((foam,), (), Objective(1.2, 1.4)))
    best = r.alternatives[0]
    assert best.meets
    (add,) = best.additions
    # 1000·V − 300·V = 0,2..0,4 kg → V entre 0,286 y 0,571 L → 0,5 L
    assert add.volume_m3 == pytest.approx(0.0005)
    assert add.mass_kg == pytest.approx(0.15)
    assert best.result.net_buoyancy_kg == pytest.approx(1.0 + 0.0005 * 700)
    modified = apply_changes(config, best.additions, best.moves)
    new = modified.components[-1]
    assert new.name == "Espuma popa" and new.displacement_type is DisplacementType.FOAM
    assert len(config.components) == 1  # el origen no cambia


def test_infeasible_targets_return_the_closest_with_reasons() -> None:
    inp = SolverInput((_lead("quilla", 0.0, max_kg=0.2),), (), Objective(-0.05, 0.05))
    r = solve(_hull(), ENV, inp)
    assert r.alternatives and not r.alternatives[0].meets
    assert any("flotabilidad" in v for v in r.alternatives[0].violations)
    assert r.alternatives[0].additions[0].amount == pytest.approx(0.2)  # lo más cerca posible


def test_base_that_already_meets_is_reported() -> None:
    inp = SolverInput((_lead("quilla", 0.0),), (), Objective(0.5, 1.5))
    assert solve(_hull(), ENV, inp).base_meets


def test_minimize_changes_prefers_fewer_levers() -> None:
    # Escora a babor: se corrige con plomo a estribor (1 cambio) o con dos plomos repartidos
    config = _hull(cb=(0.0, -0.004, 0.05))
    points = (
        _lead("estribor", 0.0, y=-0.15),
        _lead("estribor proa", 0.1, y=-0.15),
        _lead("quilla", 0.0),
    )
    obj = Objective(0.0, 1.0, roll_tolerance_deg=0.5, minimize=Minimize.CHANGES)
    r = solve(config, ENV, SolverInput(points, (), obj))
    assert r.alternatives[0].meets and r.alternatives[0].changes == 1
    meeting = [a.changes for a in r.alternatives if a.meets]
    assert meeting == sorted(meeting)
    # Las que no cumplen van siempre detrás
    flags = [a.meets for a in r.alternatives]
    assert flags == sorted(flags, reverse=True)


def test_alternatives_use_different_levers() -> None:
    points = (_lead("a", 0.0), _lead("b", 0.0, z=-0.12), _lead("c", 0.0, z=-0.08))
    r = solve(_hull(), ENV, SolverInput(points, (), Objective(0.0, 0.1), alternatives=10))
    keys = [frozenset(a.point.name for a in alt.additions) for alt in r.alternatives]
    assert len(keys) == len(set(keys))


@pytest.mark.parametrize(
    "build",
    [
        lambda: MountPoint("x", MountKind.BALLAST, (0, 0, 0), 0.01, 0.05, LEAD_DENSITY),
        lambda: MountPoint(" ", MountKind.BALLAST, (0, 0, 0), 1, 0.05, LEAD_DENSITY),
        lambda: Movable(0, (0.01, 0, 0), (0.05, 0, 0), 0.01),
        lambda: Objective(0.5, 0.1),
        lambda: Objective(0, 1, pitch_tolerance_deg=0),
    ],
)
def test_invalid_inputs(build) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(InputError):
        build()


def test_needs_levers_and_installed_movables() -> None:
    with pytest.raises(InputError):
        solve(_hull(), ENV, SolverInput())
    config = RovConfiguration(
        (*_hull().components, make_component("suelto", mass_kg=1, installed=False))
    )
    with pytest.raises(InputError, match="no está instalado"):
        solve(config, ENV, SolverInput((), (Movable(1, (0, 0, 0), (0.05, 0, 0), 0.01),)))


def test_lead_factor_is_what_the_engine_says() -> None:
    m = 1.0
    plain = compute(_hull(), ENV).net_buoyancy_kg
    point = _lead("q", 0.0)
    config = apply_changes(_hull(), [_addition(point, m)], [])
    assert plain - compute(config, ENV).net_buoyancy_kg == pytest.approx(m * LEAD_FACTOR)
    assert math.isclose(LEAD_FACTOR, 0.9118, abs_tol=1e-4)


def _addition(point: MountPoint, amount: float):  # type: ignore[no-untyped-def]
    from rovlab.physics.ballast_solver import Addition

    mass, vol = point.mass_volume(amount)
    return Addition(point, amount, mass, vol)
