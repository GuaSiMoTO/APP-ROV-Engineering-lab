from __future__ import annotations

from dataclasses import replace

import pytest

from helpers import make_component
from rovlab.physics import Environment, InputError, RovConfiguration, Source, compute
from rovlab.physics.identification import (
    AddedItem,
    AirWeighing,
    AttitudeReading,
    AttitudeTest,
    IncliningReading,
    IncliningTest,
    Quantity,
    SubmergedWeighing,
    Support,
    SupportWeighing,
    apply_adjustments,
    cg_from_supports,
    identify,
)
from rovlab.physics.model import Component

ENV = Environment(1000.0)
G = ENV.gravity_m_s2


def _rov() -> RovConfiguration:
    """ROV de 3 piezas casi nivelado (+0,2 kg): casco y electrónica medidos, flotador estimado."""
    return RovConfiguration(
        (
            make_component("casco", mass_kg=8.0, volume_m3=0.0075, cg=(0.0, 0.0, -0.03),
                           cb=(0.018, 0.0, 0.05), position_source=Source.CAD),
            make_component("electrónica", mass_kg=3.0, volume_m3=0.0025, cg=(0.03, 0.0, -0.06),
                           position_source=Source.CAD),
            make_component("flotador popa", mass_kg=0.4, volume_m3=0.0016, cg=(-0.10, 0.0, 0.08),
                           mass_source=Source.ESTIMATED, volume_source=Source.ESTIMATED,
                           position_source=Source.ESTIMATED),
        )
    )  # fmt: skip


def _with(config: RovConfiguration, extra: list[Component]) -> RovConfiguration:
    return RovConfiguration((*config.components, *extra))


def _weight(item: AddedItem) -> Component:
    return make_component(item.name, mass_kg=item.mass_kg, volume_m3=item.volume_m3,
                          cg=item.position_m)  # fmt: skip


def _measure(truth: RovConfiguration, added: tuple[AddedItem, ...] = ()) -> list:  # type: ignore[type-arg]
    """Ensayos «perfectos» hechos sobre el ROV real (`truth`)."""
    r = compute(truth, ENV)
    att = compute(_with(truth, [_weight(a) for a in added]), ENV).attitude
    assert att is not None
    return [
        AirWeighing(r.total_mass_kg, 0.005),
        SubmergedWeighing(reading_kg=-r.net_buoyancy_kg, sigma_kg=0.005),
        AttitudeTest((AttitudeReading(att.bow_up_deg, att.heel_starboard_deg),) * 3, 0.2, added),
    ]


def test_perfect_model_has_no_discrepancies() -> None:
    config = _rov()
    result = identify(config, ENV, _measure(config))
    assert not any(c.significant for c in result.comparisons)
    assert all(abs(c.difference) < 1e-6 for c in result.comparisons)
    assert all(abs(a.score) < 1e-3 for a in result.adjustments)
    assert result.validation.within is True
    assert result.explained


def test_identification_finds_the_wrong_component() -> None:
    # El flotador de popa pesa en realidad 0,25 kg más (agua en la espuma): la popa cae
    model = _rov()
    truth_parts = list(model.components)
    truth_parts[2] = replace(truth_parts[2], mass_kg=0.65)
    truth = RovConfiguration(tuple(truth_parts))
    result = identify(model, ENV, _measure(truth))

    by_q = {c.observation.quantity: c for c in result.comparisons}
    assert by_q[Quantity.MASS].significant and by_q[Quantity.MASS].difference == pytest.approx(0.25)
    # El cabeceo cambia 2°, pero no es significativo: la posición del flotador (estimada,
    # ±20 mm) ya da unos ±3° de incertidumbre al modelo
    assert by_q[Quantity.PITCH].difference > 1.5 and not by_q[Quantity.PITCH].significant
    top = result.adjustments[0]
    assert (top.parameter.name, top.parameter.variable) == ("flotador popa", "mass")
    # La mayor parte de los 0,25 kg va al flotador; el resto se reparte entre las otras masas
    # según sus σ (es el máximo a posteriori, no una asignación exacta)
    assert 0.15 < top.shift < 0.27 and top.score > 2
    assert result.mass_shift.total == pytest.approx(0.25, abs=0.02)
    x = result.mass_shift.x
    assert x is not None and x < -0.05  # la masa que falta está hacia popa
    assert result.explained and result.chi2_after < result.chi2_before
    assert result.validation.within is False

    # Con las correcciones aplicadas, el motor predice lo medido
    corrected = compute(apply_adjustments(model, result.adjustments), ENV)
    measured = compute(truth, ENV)
    assert corrected.net_buoyancy_kg == pytest.approx(measured.net_buoyancy_kg, abs=0.01)
    assert corrected.attitude is not None and measured.attitude is not None
    assert corrected.attitude.bow_up_deg == pytest.approx(measured.attitude.bow_up_deg, abs=0.3)


def test_added_weights_are_part_of_the_attitude_state() -> None:
    config = _rov()
    added = (AddedItem("plomo proa", 0.3, 0.3 / 11340, (0.25, 0.0, -0.05)),)
    result = identify(config, ENV, _measure(config, added))
    pitch = next(c for c in result.comparisons if c.observation.quantity is Quantity.PITCH)
    assert abs(pitch.difference) < 1e-6
    assert abs(pitch.model - compute(config, ENV).attitude.bow_up_deg) > 1  # type: ignore[union-attr]


def test_ref11_inclining_gives_the_vertical_bg() -> None:
    # REF-11: se mueve una masa conocida δm en X y se mide el cabeceo
    config = _rov()
    mass = AddedItem("masa", 0.5, 0.0, (0.0, 0.0, 0.05))
    readings = []
    for shift in (-0.10, 0.0, 0.10):
        moved = replace(mass, position_m=(shift, 0.0, 0.05))
        att = compute(_with(config, [_weight(moved)]), ENV).attitude
        assert att is not None
        readings.append(IncliningReading(shift, att.bow_up_deg))
    test = IncliningTest(0.5, mass.position_m, tuple(readings), sigma_deg=0.1)
    result = identify(config, ENV, [test])
    (bg,) = result.comparisons
    expected = compute(_with(config, [_weight(mass)]), ENV).effective_offset_m
    assert expected is not None
    # tan θ es lineal en el desplazamiento: la pendiente da el BG vertical exacto
    assert bg.observation.value == pytest.approx(expected[2], rel=1e-6)
    assert bg.model == pytest.approx(expected[2], rel=1e-6)
    assert bg.observation.sigma > 0


def test_supports_give_mass_and_horizontal_cg() -> None:
    supports = (Support(6.0, 0.3, 0.0), Support(4.0, -0.2, 0.1), Support(1.4, -0.2, -0.1))
    result = identify(_rov(), ENV, [SupportWeighing(supports, sigma_kg=0.01)])
    by_q = {c.observation.quantity: c.observation for c in result.comparisons}
    x, y = cg_from_supports([s.reading_kg for s in supports], [(s.x_m, s.y_m) for s in supports])
    assert by_q[Quantity.MASS].value == pytest.approx(11.4)
    assert by_q[Quantity.CG_X].value == pytest.approx(x)
    assert by_q[Quantity.CG_Y].value == pytest.approx(y)
    assert 0 < by_q[Quantity.CG_X].sigma < 0.01


def test_submerged_weighing_with_sinker_and_derived_volume() -> None:
    # Flota 0,2 kg: con un sumidero de 1 kg de plomo, la célula marca 1 − 1000·V_s − 0,2
    sinker_v = 1.0 / 11340
    reading = 1.0 - 1000 * sinker_v - 0.2
    measurements = [
        AirWeighing(11.4, 0.01),
        SubmergedWeighing(reading, 0.005, sinker_mass_kg=1.0, sinker_volume_m3=sinker_v),
    ]
    result = identify(_rov(), ENV, measurements)
    by_q = {c.observation.quantity: c.observation for c in result.comparisons}
    assert by_q[Quantity.NET_BUOYANCY].value == pytest.approx(0.2)
    assert by_q[Quantity.VOLUME].derived
    assert by_q[Quantity.VOLUME].value == pytest.approx((11.4 + 0.2) / 1000)


def test_tolerance_flags() -> None:
    config = _rov()
    r = compute(config, ENV)
    off = [SubmergedWeighing(reading_kg=-(r.net_buoyancy_kg + 0.15), sigma_kg=0.005)]
    assert identify(config, ENV, off).validation.within is True
    assert identify(config, ENV, off, tolerance_net_buoyancy_kg=0.1).validation.within is False
    assert identify(config, ENV, [AirWeighing(11.4, 0.01)]).validation.within is None


@pytest.mark.parametrize(
    "measurement",
    [
        AttitudeTest((), 0.2),
        IncliningTest(0.5, (0, 0, 0), (IncliningReading(0.0, 1.0),), 0.1),
        IncliningTest(
            0.5, (0, 0, 0), (IncliningReading(-0.1, 0.0), IncliningReading(0.1, 2.0)), 0.1
        ),
        SupportWeighing((Support(5.0, 0.0, 0.0),), 0.01),
        AirWeighing(-1.0, 0.01),
    ],
)
def test_invalid_measurements(measurement: object) -> None:
    with pytest.raises(InputError):
        identify(_rov(), ENV, [measurement])  # type: ignore[list-item]
