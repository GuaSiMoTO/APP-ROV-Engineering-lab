"""Plan de medidas (incremento 12)."""

from __future__ import annotations

import itertools

import pytest

from helpers import make_component
from rovlab.physics import DisplacementType, Environment, RovConfiguration, Source
from rovlab.physics.measurement_plan import as_measured, measurement_plan
from rovlab.physics.uncertainty import Variable, propagate

FRESH = Environment(water_density_kg_m3=998.2)


def _config() -> RovConfiguration:
    return RovConfiguration(
        components=(
            # Pieza grande estimada en la proa: lo primero que hay que pesar.
            make_component("proa", mass_kg=4.0, volume_m3=0.0035, cg=(0.15, 0, -0.05),
                           mass_source=Source.ESTIMATED, volume_source=Source.CAD),
            make_component("popa", mass_kg=2.0, volume_m3=0.0016, cg=(-0.3, 0, -0.06),
                           mass_source=Source.ESTIMATED, volume_source=Source.CAD),
            # Ya medida: no entra en el plan.
            make_component("bateria", mass_kg=2.5, volume_m3=0.0012, cg=(0.07, 0, -0.1),
                           kind=DisplacementType.WATERTIGHT),
            make_component("flotador", mass_kg=0.6, volume_m3=0.0022, cg=(0, 0, 0.12),
                           kind=DisplacementType.FOAM, mass_source=Source.MANUFACTURER,
                           volume_source=Source.CAD),
        )
    )  # fmt: skip


def test_plan_orders_unmeasured_data_and_uncertainty_goes_down() -> None:
    config = _config()
    plan = measurement_plan(config, FRESH)
    assert plan.steps, plan
    first = plan.steps[0]
    assert (first.name, first.variable) == ("proa", Variable.MASS)
    assert first.sigma_before == pytest.approx(0.8)  # 20 % de 4 kg (estimado)
    assert first.sigma_after == pytest.approx(0.02)  # 0,5 % (medido)
    names = {(s.name, s.variable) for s in plan.steps}
    assert ("bateria", Variable.MASS) not in names  # ya medida
    # El volumen del CAD (1 %) es más preciso que medirlo (2 %): no se propone.
    assert all(s.variable is not Variable.VOLUME for s in plan.steps)
    sigmas = [plan.net_buoyancy_kg.sigma] + [s.net_sigma_after_kg for s in plan.steps]
    assert all(b <= a * 1.02 for a, b in itertools.pairwise(sigmas))
    assert sigmas[-1] < 0.2 * sigmas[0]
    assert plan.estimated_mass_fraction == pytest.approx(6.0 / 9.1)
    assert plan.measured_mass_fraction == pytest.approx(2.5 / 9.1)


def test_last_step_matches_measuring_everything_in_the_plan() -> None:
    config = _config()
    plan = measurement_plan(config, FRESH, samples=3000)
    components = list(config.components)
    for s in plan.steps:
        components[s.component_index] = as_measured(components[s.component_index], s.variable)
    measured = propagate(RovConfiguration(components=tuple(components)), FRESH, samples=3000)
    assert plan.steps[-1].net_sigma_after_kg == pytest.approx(measured.net_buoyancy_kg.sigma)


def test_as_measured_clears_the_old_sigma() -> None:
    c = make_component(mass_source=Source.ESTIMATED, mass_sigma_kg=0.3, position_sigma_m=0.02)
    m = as_measured(c, Variable.MASS)
    assert m.mass_source is Source.MEASURED and m.mass_sigma_kg is None
    p = as_measured(c, Variable.POSITION)
    assert p.position_source is Source.MEASURED and p.position_sigma_m is None
    assert p.mass_source is Source.ESTIMATED
