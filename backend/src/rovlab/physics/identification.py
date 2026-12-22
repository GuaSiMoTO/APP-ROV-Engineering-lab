"""Ensayos e identificación inversa (spec §2.8 y protocolos P1–P4 de §5.3).

Cada ensayo se convierte en **observaciones** (magnitud medida ± σ):

| Ensayo | Observaciones |
|---|---|
| P1 pesada en aire | masa |
| P1 pesada en apoyos | masa, CG x, CG y (los ejes en que los apoyos están separados) |
| P2 pesada sumergida | flotabilidad neta en el agua del ensayo (con el sumidero descontado) |
| P3 actitud en reposo | cabeceo y escora (con los pesos añadidos para el ensayo) |
| P4 inclinación | BG vertical, a partir de la pendiente tan(cabeceo) frente al desplazamiento |

**Comparación:** cada observación se compara con lo que predice el modelo para el mismo
estado (con los pesos añadidos). La σ del modelo sale de las σ de los componentes (las mismas
que en Monte Carlo) por propagación lineal; la diferencia es significativa si supera 2σ
combinadas.

**Identificación inversa:** se buscan las correcciones de masa, volumen y posición de cada
componente que explican las mediciones y que son más probables según su σ (máximo a
posteriori con prior gaussiano, Gauss-Newton). Con pocas mediciones el problema no tiene
solución única: el método reparte la corrección entre los datos más dudosos y que más
influyen, que es justo la lista de «qué revisar primero».

Al final están las fórmulas directas del incremento 0 (REF-09 y REF-10).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum

import numpy as np
from numpy.typing import NDArray

from rovlab.physics.model import Component, Environment, InputError, RovConfiguration, Vec3
from rovlab.physics.uncertainty import DEFAULT_SIGMAS, DefaultSigmas, used_sigmas

Float = NDArray[np.float64]

SAMPLES = 10_000
SEED = 20261222
SIGNIFICANT_Z = 2.0
"""Una diferencia es significativa si supera 2σ combinadas (≈ 95 %)."""
_INCLINE_PROBE_M = 0.01
_GN_ITERATIONS = 12


# --- entradas ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AddedItem:
    """Peso o flotador puesto solo para el ensayo (no forma parte de la configuración)."""

    name: str
    mass_kg: float
    volume_m3: float
    position_m: Vec3


@dataclass(frozen=True, slots=True)
class AirWeighing:
    """P1: el ROV completo en una báscula."""

    mass_kg: float
    sigma_kg: float


@dataclass(frozen=True, slots=True)
class Support:
    reading_kg: float
    x_m: float
    y_m: float


@dataclass(frozen=True, slots=True)
class SupportWeighing:
    """P1: el ROV sobre 2 o 3 básculas en posiciones conocidas."""

    supports: tuple[Support, ...]
    sigma_kg: float
    """σ de cada báscula."""
    position_sigma_m: float = 0.002


@dataclass(frozen=True, slots=True)
class SubmergedWeighing:
    """P2: colgado de una célula de carga, totalmente sumergido.

    `reading_kg` es lo que marca la célula (positivo si tira hacia abajo). Si el ROV flota,
    se cuelga con un sumidero de masa y volumen conocidos.
    """

    reading_kg: float
    sigma_kg: float
    sinker_mass_kg: float = 0.0
    sinker_volume_m3: float = 0.0
    sinker_sigma_kg: float = 0.0
    """σ de la flotabilidad del sumidero (masa y volumen)."""


@dataclass(frozen=True, slots=True)
class AttitudeReading:
    pitch_deg: float
    """+ proa arriba."""
    roll_deg: float
    """+ escora a estribor."""


@dataclass(frozen=True, slots=True)
class AttitudeTest:
    """P3: cabeceo y escora en reposo, sumergido. Se repite varias veces."""

    readings: tuple[AttitudeReading, ...]
    sigma_deg: float
    """σ del instrumento (sesgo): no baja al repetir."""
    added: tuple[AddedItem, ...] = ()


@dataclass(frozen=True, slots=True)
class IncliningReading:
    shift_m: float
    """Desplazamiento en X de la masa móvil respecto a su posición de referencia."""
    pitch_deg: float


@dataclass(frozen=True, slots=True)
class IncliningTest:
    """P4: se mueve una masa conocida en X y se mide cómo cambia el cabeceo."""

    mass_kg: float
    position_m: Vec3
    """Posición de referencia de la masa (desplazamiento 0)."""
    readings: tuple[IncliningReading, ...]
    sigma_deg: float
    """σ aleatoria de cada lectura (el sesgo del instrumento se cancela en la pendiente)."""
    volume_m3: float = 0.0
    shift_sigma_m: float = 0.002
    added: tuple[AddedItem, ...] = ()


Measurement = AirWeighing | SupportWeighing | SubmergedWeighing | AttitudeTest | IncliningTest


class Quantity(StrEnum):
    MASS = "mass"
    CG_X = "cg_x"
    CG_Y = "cg_y"
    NET_BUOYANCY = "net_buoyancy"
    PITCH = "pitch"
    ROLL = "roll"
    BG = "bg"
    VOLUME = "volume"  # derivada: masa (P1) + flotabilidad (P2)


@dataclass(frozen=True, slots=True)
class Observation:
    quantity: Quantity
    value: float
    sigma: float
    measurement: int
    """Índice del ensayo del que sale."""
    items: tuple[AddedItem, ...] = ()
    """Pesos añadidos en ese estado."""
    incline_mass: AddedItem | None = None
    """Para BG: la masa que se mueve (en su posición de referencia)."""
    incline_mass_ref_kg: float = 0.0
    """Para BG: masa total del modelo usada para pasar de pendiente a BG (constante)."""
    derived: bool = False
    """Se muestra, pero no entra en el ajuste (ya está contenida en otras)."""


# --- de ensayo a observaciones ----------------------------------------------------------------


def _rng() -> np.random.Generator:
    return np.random.default_rng(SEED)


def _check_sigma(name: str, *values: float) -> None:
    for v in values:
        if not (v >= 0 and math.isfinite(v)):
            raise InputError(f"{name}: las σ deben ser números positivos")


def observations(
    measurements: Sequence[Measurement], environment: Environment, model_mass_kg: float
) -> list[Observation]:
    """Observaciones de los ensayos. `model_mass_kg` solo se usa para la conversión de P4."""
    rho = environment.water_density_kg_m3
    out: list[Observation] = []
    for i, m in enumerate(measurements):
        if isinstance(m, AirWeighing):
            _check_sigma("Pesada en aire", m.sigma_kg)
            if m.mass_kg <= 0:
                raise InputError("Pesada en aire: la masa debe ser positiva")
            out.append(Observation(Quantity.MASS, m.mass_kg, max(m.sigma_kg, 1e-6), i))
        elif isinstance(m, SupportWeighing):
            out.extend(_support_observations(m, i))
        elif isinstance(m, SubmergedWeighing):
            _check_sigma("Pesada sumergida", m.sigma_kg, m.sinker_sigma_kg)
            value = m.sinker_mass_kg - rho * m.sinker_volume_m3 - m.reading_kg
            sigma = math.hypot(m.sigma_kg, m.sinker_sigma_kg)
            out.append(Observation(Quantity.NET_BUOYANCY, value, max(sigma, 1e-6), i))
        elif isinstance(m, AttitudeTest):
            out.extend(_attitude_observations(m, i))
        else:
            out.append(_incline_observation(m, i, model_mass_kg))
    # Volumen derivado si hay masa y flotabilidad medidas
    masses = [o for o in out if o.quantity is Quantity.MASS]
    buoys = [o for o in out if o.quantity is Quantity.NET_BUOYANCY]
    if masses and buoys:
        mass, buoy = masses[0], buoys[0]
        out.append(
            Observation(
                Quantity.VOLUME,
                (mass.value + buoy.value) / rho,
                math.hypot(mass.sigma, buoy.sigma) / rho,
                buoy.measurement,
                derived=True,
            )
        )
    return out


def _support_observations(m: SupportWeighing, i: int) -> list[Observation]:
    _check_sigma("Pesada en apoyos", m.sigma_kg, m.position_sigma_m)
    if len(m.supports) < 2:
        raise InputError("Pesada en apoyos: hacen falta al menos dos apoyos")
    readings = np.array([s.reading_kg for s in m.supports])
    if readings.sum() <= 0 or np.any(readings < 0):
        raise InputError("Pesada en apoyos: las lecturas deben ser positivas")
    xs = np.array([s.x_m for s in m.supports])
    ys = np.array([s.y_m for s in m.supports])
    rng = _rng()
    n = len(m.supports)
    f = readings + rng.normal(0.0, m.sigma_kg, (SAMPLES, n))
    x = xs + rng.normal(0.0, m.position_sigma_m, (SAMPLES, n))
    y = ys + rng.normal(0.0, m.position_sigma_m, (SAMPLES, n))
    total = f.sum(axis=1)
    total_nominal = float(readings.sum())
    out = [Observation(Quantity.MASS, total_nominal, max(_std(total), 1e-6), i)]
    if float(np.ptp(xs)) > 0.02:
        cg_x = (f * x).sum(axis=1) / total
        value = float(readings @ xs) / total_nominal
        out.append(Observation(Quantity.CG_X, value, max(_std(cg_x), 1e-6), i))
    if float(np.ptp(ys)) > 0.02:
        cg_y = (f * y).sum(axis=1) / total
        value = float(readings @ ys) / total_nominal
        out.append(Observation(Quantity.CG_Y, value, max(_std(cg_y), 1e-6), i))
    return out


def _attitude_observations(m: AttitudeTest, i: int) -> list[Observation]:
    _check_sigma("Actitud en reposo", m.sigma_deg)
    if not m.readings:
        raise InputError("Actitud en reposo: falta al menos una lectura")
    out: list[Observation] = []
    for quantity, values in (
        (Quantity.PITCH, [r.pitch_deg for r in m.readings]),
        (Quantity.ROLL, [r.roll_deg for r in m.readings]),
    ):
        arr = np.array(values, dtype=np.float64)
        n = arr.size
        spread = float(arr.std(ddof=1)) if n > 1 else 0.0
        sigma = math.sqrt(m.sigma_deg**2 + spread**2 / n)
        out.append(Observation(quantity, float(arr.mean()), max(sigma, 1e-3), i, m.added))
    return out


def _incline_observation(m: IncliningTest, i: int, model_mass_kg: float) -> Observation:
    _check_sigma("Inclinación", m.sigma_deg, m.shift_sigma_m)
    if m.mass_kg <= 0:
        raise InputError("Inclinación: la masa que se mueve debe ser positiva")
    shifts = np.array([r.shift_m for r in m.readings], dtype=np.float64)
    if shifts.size < 2 or float(np.ptp(shifts)) < 0.005:
        raise InputError("Inclinación: hacen falta lecturas con la masa en al menos dos posiciones")
    pitches = np.array([r.pitch_deg for r in m.readings], dtype=np.float64)
    rng = _rng()
    n = shifts.size
    t = np.tan(np.radians(pitches + rng.normal(0.0, m.sigma_deg, (SAMPLES, n))))
    s = shifts + rng.normal(0.0, m.shift_sigma_m, (SAMPLES, n))
    slope = _slope(s, t)
    nominal_slope = float(_slope(shifts[None, :], np.tan(np.radians(pitches))[None, :])[0])
    if nominal_slope >= 0:
        raise InputError(
            "Inclinación: al mover la masa hacia proa el cabeceo debería bajar. "
            "Revisa el signo de los desplazamientos o de las lecturas."
        )
    total_mass = model_mass_kg + m.mass_kg + math.fsum(a.mass_kg for a in m.added)
    bg = -m.mass_kg / (total_mass * slope)
    item = AddedItem("masa del ensayo de inclinación", m.mass_kg, m.volume_m3, m.position_m)
    return Observation(
        Quantity.BG,
        -m.mass_kg / (total_mass * nominal_slope),
        max(_std(bg[np.isfinite(bg) & (bg > 0)]), 1e-6),
        i,
        m.added,
        incline_mass=item,
        incline_mass_ref_kg=total_mass,
    )


def _slope(x: Float, y: Float) -> Float:
    """Pendiente por mínimos cuadrados de cada fila."""
    xm = x - x.mean(axis=1, keepdims=True)
    ym = y - y.mean(axis=1, keepdims=True)
    return (xm * ym).sum(axis=1) / (xm * xm).sum(axis=1)


def _std(values: Float) -> float:
    return float(values.std(ddof=1)) if values.size > 1 else 0.0


# --- modelo vectorizado ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Parameter:
    component: int
    """Índice en `config.components`."""
    name: str
    variable: str
    """mass (kg totales), volume (m³ totales), x, y, z (desplazamiento en m)."""
    nominal: float
    sigma: float


_State = tuple[Float, Float, Float, Float]


class _Model:
    """Predicciones de las observaciones para muchos juegos de parámetros a la vez."""

    def __init__(self, config: RovConfiguration, env: Environment, defaults: DefaultSigmas) -> None:
        self.index = [i for i, c in enumerate(config.components) if c.installed]
        comps: list[Component] = [config.components[i] for i in self.index]
        if not comps:
            raise InputError("No hay componentes instalados en la configuración")
        sigmas = used_sigmas(comps, defaults)
        q = np.array([c.quantity for c in comps], dtype=np.float64)
        self.n = len(comps)
        self.cg = np.array([c.cg_m for c in comps], dtype=np.float64)
        self.cb = np.array([c.effective_cb_m for c in comps], dtype=np.float64)
        m0 = q * np.array([c.mass_kg for c in comps])
        v0 = q * np.array([c.volume_m3 for c in comps])
        sm = q * np.array([s.mass_kg for s in sigmas])
        sv = q * np.array([s.volume_m3 for s in sigmas])
        sp = np.array([s.position_m for s in sigmas], dtype=np.float64)
        self.theta0: Float = np.concatenate([m0, v0, np.zeros(3 * self.n)])
        self.sigma: Float = np.concatenate([sm, sv, sp, sp, sp])
        self.params: list[Parameter] = []
        for k, variable in enumerate(["mass", "volume", "x", "y", "z"]):
            for j, c in enumerate(comps):
                self.params.append(
                    Parameter(
                        self.index[j],
                        c.name,
                        variable,
                        float(self.theta0[k * self.n + j]),
                        float(self.sigma[k * self.n + j]),
                    )
                )
        self.rho = env.water_density_kg_m3
        self.g = env.gravity_m_s2
        loads = config.external_loads
        self.f_ext = math.fsum(load.force_z_n for load in loads)
        self.sf = np.zeros(3)
        for load in loads:
            self.sf += load.force_z_n * np.asarray(load.point_m)

    def sums(self, theta: Float) -> _State:
        """(M, V, Σm·r, ΣV·r) de cada fila de `theta` (N, 5n)."""
        n = self.n
        m = theta[:, :n]
        v = theta[:, n : 2 * n]
        t = np.stack([theta[:, 2 * n : 3 * n], theta[:, 3 * n : 4 * n], theta[:, 4 * n :]], axis=2)
        sg = np.einsum("ij,ijk->ik", m, self.cg[None, :, :] + t)
        sb = np.einsum("ij,ijk->ik", v, self.cb[None, :, :] + t)
        return m.sum(axis=1), v.sum(axis=1), sg, sb

    @staticmethod
    def _state(sums: _State, items: Sequence[AddedItem]) -> _State:
        mass, vol, sg, sb = sums
        for it in items:
            r = np.asarray(it.position_m, dtype=np.float64)
            mass = mass + it.mass_kg
            vol = vol + it.volume_m3
            sg = sg + it.mass_kg * r
            sb = sb + it.volume_m3 * r
        return mass, vol, sg, sb

    def _offset(self, state: _State) -> Float:
        mass, vol, sg, sb = state
        cg = sg / mass[:, None]
        up = self.rho * self.g * vol + self.f_ext
        p = (self.rho * self.g * sb + self.sf) / up[:, None]
        return p - cg

    def predict(self, theta: Float, obs: Observation) -> Float:
        sums = self.sums(theta)
        q = obs.quantity
        if q is Quantity.MASS:
            return sums[0]
        if q in (Quantity.CG_X, Quantity.CG_Y):
            axis = 0 if q is Quantity.CG_X else 1
            return sums[2][:, axis] / sums[0]
        if q is Quantity.NET_BUOYANCY:
            return self.rho * sums[1] - sums[0] + self.f_ext / self.g
        if q is Quantity.VOLUME:
            return sums[1]
        if q in (Quantity.PITCH, Quantity.ROLL):
            d = self._offset(self._state(sums, obs.items))
            dx, dy, dz = d[:, 0], d[:, 1], d[:, 2]
            if q is Quantity.PITCH:
                return np.degrees(np.arctan2(dx, np.hypot(dy, dz)))
            return np.degrees(np.arctan2(dy, dz))
        # BG por inclinación: la misma conversión pendiente → BG que en el ensayo
        if obs.incline_mass is None:
            raise InputError("Observación de BG sin masa de inclinación")
        base = obs.incline_mass
        moved = AddedItem(
            base.name,
            base.mass_kg,
            base.volume_m3,
            (base.position_m[0] + _INCLINE_PROBE_M, base.position_m[1], base.position_m[2]),
        )
        tans: list[Float] = []
        for item in (base, moved):
            d = self._offset(self._state(sums, (*obs.items, item)))
            tans.append(d[:, 0] / np.hypot(d[:, 1], d[:, 2]))
        slope = (tans[1] - tans[0]) / _INCLINE_PROBE_M
        return -base.mass_kg / (obs.incline_mass_ref_kg * slope)


# --- comparación e identificación -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Comparison:
    observation: Observation
    model: float
    model_sigma: float
    difference: float
    """Medido − modelo."""
    z: float
    significant: bool
    adjusted_model: float
    """Predicción con las correcciones de la identificación."""


@dataclass(frozen=True, slots=True)
class Adjustment:
    parameter: Parameter
    shift: float
    posterior_sigma: float

    @property
    def score(self) -> float:
        """Corrección en unidades de su σ (lo improbable que era)."""
        return self.shift / self.parameter.sigma if self.parameter.sigma > 0 else 0.0


@dataclass(frozen=True, slots=True)
class Shift:
    """Corrección agregada: cambio total y su momento en X."""

    total: float
    moment_x: float
    """Σ δ(valor·x). Con `total` ≈ 0 es un traslado puro hacia proa (+) o popa (−)."""
    base: float
    """Total del modelo sin corregir (masa o volumen), para saber si el cambio es pequeño."""

    @property
    def centre_shift_x(self) -> float:
        """Cuánto se mueve en X el centro (CG o CB) por la corrección."""
        new_total = self.base + self.total
        return self.moment_x / new_total if new_total > 0 else 0.0

    @property
    def x(self) -> float | None:
        """Posición X equivalente de la corrección (None si el total es casi cero)."""
        if abs(self.total) < 1e-9:
            return None
        return self.moment_x / self.total


@dataclass(frozen=True, slots=True)
class Validation:
    """Criterio de spec §5.4 para este ensayo (None si no se midió esa magnitud)."""

    net_buoyancy_ok: bool | None
    pitch_ok: bool | None

    @property
    def within(self) -> bool | None:
        flags = [f for f in (self.net_buoyancy_ok, self.pitch_ok) if f is not None]
        if not flags:
            return None
        return all(flags)


@dataclass(frozen=True, slots=True)
class Identification:
    comparisons: tuple[Comparison, ...]
    adjustments: tuple[Adjustment, ...]
    """Todas, ordenadas por |corrección/σ| de mayor a menor."""
    mass_shift: Shift
    volume_shift: Shift
    chi2_before: float
    chi2_after: float
    explained: bool
    """Con las correcciones, todas las observaciones quedan dentro de 2σ."""
    validation: Validation
    observations_used: int
    parameters: tuple[Parameter, ...] = field(default=())


def identify(
    config: RovConfiguration,
    environment: Environment,
    measurements: Sequence[Measurement],
    *,
    defaults: DefaultSigmas = DEFAULT_SIGMAS,
    tolerance_net_buoyancy_kg: float = 0.2,
    tolerance_pitch_deg: float = 1.0,
) -> Identification:
    """Compara los ensayos con el modelo y busca las correcciones más probables."""
    if not measurements:
        raise InputError("No hay mediciones en el ensayo")
    model = _Model(config, environment, defaults)
    theta0 = model.theta0[None, :]
    model_mass = float(model.sums(theta0)[0][0])
    obs = observations(measurements, environment, model_mass)
    fit = [o for o in obs if not o.derived]

    nominal = np.array([float(model.predict(theta0, o)[0]) for o in obs])
    if not np.all(np.isfinite(nominal)):
        raise InputError("El modelo no tiene equilibrio estable: no se puede comparar")
    jac0 = _jacobian(model, model.theta0, obs)  # ∂h/∂u (u = desviación en σ)
    model_sigma = np.sqrt((jac0**2).sum(axis=1))

    u = _gauss_newton(model, fit) if fit else np.zeros(model.theta0.size)
    theta = model.theta0 + model.sigma * u
    adjusted = np.array([float(model.predict(theta[None, :], o)[0]) for o in obs])

    y = np.array([o.value for o in obs])
    sy = np.array([o.sigma for o in obs])
    used = np.array([not o.derived for o in obs], dtype=bool)
    chi2_before = float(np.sum((((y - nominal) / np.hypot(sy, model_sigma))[used]) ** 2))
    chi2_after = float(np.sum((((y - adjusted) / sy)[used]) ** 2))

    comparisons: list[Comparison] = []
    for k, o in enumerate(obs):
        combined = math.hypot(o.sigma, float(model_sigma[k]))
        diff = o.value - float(nominal[k])
        z = diff / combined if combined > 0 else 0.0
        comparisons.append(
            Comparison(
                observation=o,
                model=float(nominal[k]),
                model_sigma=float(model_sigma[k]),
                difference=diff,
                z=z,
                significant=abs(z) > SIGNIFICANT_Z,
                adjusted_model=float(adjusted[k]),
            )
        )

    posterior = _posterior_variance(model, theta, fit)
    adjustments = [
        Adjustment(
            p,
            float(model.sigma[j] * u[j]),
            float(model.sigma[j] * math.sqrt(max(float(posterior[j]), 0.0))),
        )
        for j, p in enumerate(model.params)
        if p.sigma > 0
    ]
    adjustments.sort(key=lambda a: -abs(a.score))

    n = model.n
    dm = model.sigma[:n] * u[:n]
    dv = model.sigma[n : 2 * n] * u[n : 2 * n]
    tx = model.sigma[2 * n : 3 * n] * u[2 * n : 3 * n]
    m0 = model.theta0[:n]
    v0 = model.theta0[n : 2 * n]
    gx = model.cg[:, 0]
    bx = model.cb[:, 0]
    mass_shift = Shift(
        float(dm.sum()), float(((m0 + dm) * (gx + tx) - m0 * gx).sum()), float(m0.sum())
    )
    volume_shift = Shift(
        float(dv.sum()), float(((v0 + dv) * (bx + tx) - v0 * bx).sum()), float(v0.sum())
    )

    validation = Validation(
        _within(comparisons, Quantity.NET_BUOYANCY, tolerance_net_buoyancy_kg),
        _within(comparisons, Quantity.PITCH, tolerance_pitch_deg),
    )
    explained = all(
        abs(c.observation.value - c.adjusted_model) <= SIGNIFICANT_Z * c.observation.sigma
        for c in comparisons
        if not c.observation.derived
    )
    return Identification(
        comparisons=tuple(comparisons),
        adjustments=tuple(adjustments),
        mass_shift=mass_shift,
        volume_shift=volume_shift,
        chi2_before=chi2_before,
        chi2_after=chi2_after,
        explained=explained,
        validation=validation,
        observations_used=len(fit),
        parameters=tuple(model.params),
    )


def _within(comparisons: Sequence[Comparison], q: Quantity, tolerance: float) -> bool | None:
    found = [c for c in comparisons if c.observation.quantity is q]
    if not found:
        return None
    return all(abs(c.difference) < tolerance for c in found)


def _jacobian(model: _Model, theta: Float, obs: Sequence[Observation]) -> Float:
    """∂h/∂u: cuánto cambia cada predicción por cada σ de cada parámetro (diferencias)."""
    k = theta.size
    eps = 1e-4
    rows = np.repeat(theta[None, :], k + 1, axis=0)
    rows[1:] += np.diag(model.sigma * eps)
    out = np.zeros((len(obs), k))
    for i, o in enumerate(obs):
        h = model.predict(rows, o)
        out[i] = (h[1:] - h[0]) / eps
    return out


def _gauss_newton(model: _Model, obs: Sequence[Observation]) -> Float:
    """Máximo a posteriori en el espacio normalizado u: min |u|² + Σ ((h(u) − y)/σ)².

    Hay muchos más parámetros que observaciones, así que se resuelve en la forma dual:
    u = Jᵀ (J Jᵀ + I)⁻¹ (r + J u).
    """
    y = np.array([o.value for o in obs])
    sy = np.array([o.sigma for o in obs])
    u = np.zeros(model.theta0.size)
    for _ in range(_GN_ITERATIONS):
        theta = model.theta0 + model.sigma * u
        h = np.array([float(model.predict(theta[None, :], o)[0]) for o in obs])
        j = _jacobian(model, theta, obs) / sy[:, None]
        r = (y - h) / sy
        new = j.T @ np.linalg.solve(j @ j.T + np.eye(len(obs)), r + j @ u)
        if not np.all(np.isfinite(new)):
            break
        step = float(np.max(np.abs(new - u)))
        u = new
        if step < 1e-7:
            break
    return u


def _posterior_variance(model: _Model, theta: Float, obs: Sequence[Observation]) -> Float:
    """Varianza a posteriori de cada u (1 = la medición no aporta; 0 = queda fijado)."""
    size = model.theta0.size
    if not obs:
        return np.ones(size)
    sy = np.array([o.sigma for o in obs])
    j = _jacobian(model, theta, obs) / sy[:, None]
    solved = np.linalg.solve(j @ j.T + np.eye(len(obs)), j)
    return np.ones(size) - np.einsum("ij,ij->j", j, solved)


def apply_adjustments(
    config: RovConfiguration, adjustments: Sequence[Adjustment]
) -> RovConfiguration:
    """Configuración nueva con las correcciones aplicadas (la de origen no cambia)."""
    comps = list(config.components)
    for a in adjustments:
        p = a.parameter
        c = comps[p.component]
        if p.variable == "mass":
            comps[p.component] = replace(c, mass_kg=max((p.nominal + a.shift) / c.quantity, 0.0))
        elif p.variable == "volume":
            comps[p.component] = replace(c, volume_m3=max((p.nominal + a.shift) / c.quantity, 0.0))
        else:
            axis = "xyz".index(p.variable)
            cg = list(c.cg_m)
            cg[axis] += a.shift
            cb: Vec3 | None = None
            if c.cb_m is not None:
                cbl = list(c.cb_m)
                cbl[axis] += a.shift
                cb = (cbl[0], cbl[1], cbl[2])
            comps[p.component] = replace(c, cg_m=(cg[0], cg[1], cg[2]), cb_m=cb)
    return RovConfiguration(tuple(comps), config.external_loads, config.name)


# --- fórmulas directas (incremento 0; REF-09 y REF-10) ----------------------------------------


def volume_from_apparent_mass(
    mass_kg: float, apparent_mass_in_water_kg: float, water_density_kg_m3: float
) -> float:
    """Volumen desplazado a partir de la pesada en aire y sumergida: V = (m − m_ap) / ρ.

    `apparent_mass_in_water_kg` es lo que marca la báscula con la pieza totalmente
    sumergida; es negativa si la pieza flota (hay que tirar de ella hacia abajo).
    """
    for name, value in (
        ("masa", mass_kg),
        ("masa aparente", apparent_mass_in_water_kg),
        ("densidad", water_density_kg_m3),
    ):
        if not math.isfinite(value):
            raise InputError(f"{name} debe ser un número finito")
    if water_density_kg_m3 <= 0:
        raise InputError("La densidad del agua de la medición debe ser positiva")
    if mass_kg < 0:
        raise InputError("La masa no puede ser negativa")
    volume = (mass_kg - apparent_mass_in_water_kg) / water_density_kg_m3
    if volume < 0:
        raise InputError(
            "La masa aparente en agua no puede ser mayor que la masa en aire "
            f"({apparent_mass_in_water_kg} > {mass_kg} kg)"
        )
    return volume


def cg_from_supports(
    readings: Sequence[float], points_xy_m: Sequence[tuple[float, float]]
) -> tuple[float, float]:
    """CG horizontal (x, y) a partir de pesar el ROV apoyado en varias básculas.

    `readings` son las lecturas de cada báscula (kg o N, da igual: se cancelan) y
    `points_xy_m` la posición de cada apoyo en el marco del ROV. Con dos apoyos
    alineados en X solo la coordenada X es significativa.
    """
    if len(readings) != len(points_xy_m):
        raise InputError("Debe haber una posición por cada lectura de báscula")
    if len(readings) < 2:
        raise InputError("Se necesitan al menos dos apoyos")
    if any(r < 0 or not math.isfinite(r) for r in readings):
        raise InputError("Las lecturas de báscula deben ser finitas y no negativas")
    total = math.fsum(readings)
    if total <= 0:
        raise InputError("La suma de las lecturas debe ser positiva")
    x = math.fsum(r * p[0] for r, p in zip(readings, points_xy_m, strict=True)) / total
    y = math.fsum(r * p[1] for r, p in zip(readings, points_xy_m, strict=True)) / total
    return (x, y)
