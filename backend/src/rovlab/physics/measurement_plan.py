"""Plan de medidas (incremento 12): qué medir, en qué orden y cuánto baja la incertidumbre.

Parte de la sensibilidad del Monte Carlo: cada dato (masa, volumen o posición de un componente)
explica una parte de la varianza de la flotabilidad neta y del cabeceo. El plan ordena los
datos que aún no están medidos por lo que explican y, para cada paso, vuelve a calcular el
Monte Carlo como si ese dato y los anteriores ya estuvieran medidos (σ por defecto de
`medido`). Así la incertidumbre que queda tras cada paso es la de verdad, no una aproximación
lineal: el cabeceo no es lineal con las masas cuando el ROV está cerca de la vertical.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from rovlab.physics.hydrostatics import Environment
from rovlab.physics.model import Component, RovConfiguration, Source
from rovlab.physics.uncertainty import (
    DEFAULT_SEED,
    DEFAULT_SIGMAS,
    Band,
    DefaultSigmas,
    UsedSigma,
    Variable,
    propagate,
    used_sigmas,
)

PLAN_SAMPLES = 4000
"""Muestras de cada Monte Carlo del plan: con el 10inchRov, unos 0,07 s cada uno."""


@dataclass(frozen=True, slots=True)
class PlanStep:
    """Un dato que medir. `component_index` es el índice en `config.components` (todos)."""

    component_index: int
    name: str
    variable: Variable
    net_buoyancy_share: float
    pitch_share: float
    sigma_before: float
    """σ del dato ahora, en kg, m³ o m (por unidad)."""
    sigma_after: float
    """σ del dato si se mide (la de `medido` por defecto)."""
    net_sigma_after_kg: float
    """σ de la flotabilidad neta después de medir este dato y los anteriores del plan."""
    pitch_sigma_after_deg: float | None


@dataclass(frozen=True, slots=True)
class MeasurementPlan:
    samples: int
    net_buoyancy_kg: Band
    bow_up_deg: Band | None
    heel_starboard_deg: Band | None
    steps: tuple[PlanStep, ...]
    estimated_mass_fraction: float
    """Parte de la masa instalada cuya fuente es `estimado`."""
    measured_mass_fraction: float
    """Parte de la masa instalada cuya fuente es `medido`."""


def as_measured(c: Component, variable: Variable) -> Component:
    """El componente con ese dato marcado como medido y la σ por defecto de `medido`."""
    if variable is Variable.MASS:
        return replace(c, mass_source=Source.MEASURED, mass_sigma_kg=None)
    if variable is Variable.VOLUME:
        return replace(c, volume_source=Source.MEASURED, volume_sigma_m3=None)
    return replace(c, position_source=Source.MEASURED, position_sigma_m=None)


def _source(c: Component, variable: Variable) -> Source | None:
    if variable is Variable.MASS:
        return c.mass_source
    if variable is Variable.VOLUME:
        return c.volume_source
    return c.position_source


def _sigma(s: UsedSigma, variable: Variable) -> float:
    if variable is Variable.MASS:
        return s.mass_kg
    if variable is Variable.VOLUME:
        return s.volume_m3
    return s.position_m


def _mass_fraction(config: RovConfiguration, source: Source) -> float:
    installed = [c for c in config.components if c.installed]
    total = sum(c.mass_kg * c.quantity for c in installed)
    if total <= 0:
        return 0.0
    return sum(c.mass_kg * c.quantity for c in installed if c.mass_source is source) / total


def measurement_plan(
    config: RovConfiguration,
    environment: Environment,
    *,
    samples: int = PLAN_SAMPLES,
    seed: int = DEFAULT_SEED,
    max_steps: int = 12,
    min_share: float = 0.005,
    defaults: DefaultSigmas = DEFAULT_SIGMAS,
) -> MeasurementPlan:
    """Plan ordenado por la parte de la varianza que explica cada dato todavía sin medir.

    Se omiten los datos que ya son `medido`, los que explican menos de `min_share` tanto de la
    flotabilidad como del cabeceo, y aquellos en los que medir no reduce la σ (por ejemplo, el
    volumen leído del CAD, que es más preciso que medirlo por inmersión).
    """
    base = propagate(config, environment, samples=samples, seed=seed, defaults=defaults)
    installed = [i for i, c in enumerate(config.components) if c.installed]

    candidates: list[tuple[int, Variable, float, float, float, float]] = []
    for s in base.sensitivity:
        if max(s.net_buoyancy_share, s.pitch_share) < min_share:
            continue
        index = installed[s.component_index]
        c = config.components[index]
        if _source(c, s.variable) is Source.MEASURED:
            continue
        before = _sigma(used_sigmas([c], defaults)[0], s.variable)
        after = _sigma(used_sigmas([as_measured(c, s.variable)], defaults)[0], s.variable)
        if after >= 0.95 * before:
            continue
        candidates.append((index, s.variable, s.net_buoyancy_share, s.pitch_share, before, after))

    steps: list[PlanStep] = []
    current = config
    for index, variable, net_share, pitch_share, before, after in candidates[:max_steps]:
        components = list(current.components)
        components[index] = as_measured(components[index], variable)
        current = replace(current, components=tuple(components))
        u = propagate(current, environment, samples=samples, seed=seed, defaults=defaults)
        steps.append(
            PlanStep(
                component_index=index,
                name=config.components[index].name,
                variable=variable,
                net_buoyancy_share=net_share,
                pitch_share=pitch_share,
                sigma_before=before,
                sigma_after=after,
                net_sigma_after_kg=u.net_buoyancy_kg.sigma,
                pitch_sigma_after_deg=None if u.bow_up_deg is None else u.bow_up_deg.sigma,
            )
        )

    return MeasurementPlan(
        samples=samples,
        net_buoyancy_kg=base.net_buoyancy_kg,
        bow_up_deg=base.bow_up_deg,
        heel_starboard_deg=base.heel_starboard_deg,
        steps=tuple(steps),
        estimated_mass_fraction=_mass_fraction(config, Source.ESTIMATED),
        measured_mass_fraction=_mass_fraction(config, Source.MEASURED),
    )
