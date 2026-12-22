"""Solver de lastre, espuma y recolocaciones (spec §2.7).

Propone cambios para llevar el ROV a un objetivo: flotabilidad neta en un rango, cabeceo y
escora dentro de tolerancia y BG mínimo. Las "palancas" son:

- **puntos de montaje**: sitios donde se puede añadir lastre (cantidad en kg) o espuma
  (cantidad en m³), con un máximo y un incremento discreto (plomos de 50 g, bloques de 0,25 L);
- **componentes movibles**: piezas que se pueden desplazar dentro de un rango por eje.

El resultado es lineal en las palancas a nivel de sumas (masa, volumen y sus momentos), así
que miles de combinaciones se evalúan vectorizadas. Método:

1. Si la rejilla discreta completa es pequeña, se evalúa entera (exacto).
2. Si no, para cada subconjunto de hasta `max_levers` palancas se resuelve el problema
   continuo con SLSQP y se redondea a los incrementos probando los vecinos.

Se conserva la mejor solución de cada conjunto de palancas (alternativas distintas, no
variaciones de la misma) y las N mejores se verifican con el motor (`compute`). Nunca se
modifica la configuración de origen: `apply_changes` devuelve una nueva.
"""

from __future__ import annotations

import itertools
import math
import warnings
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any

import numpy as np
from numpy.typing import NDArray

from rovlab.physics.hydrostatics import COINCIDENT_CENTRES_M, HydrostaticResult, compute
from rovlab.physics.model import (
    Component,
    DisplacementType,
    Environment,
    InputError,
    RovConfiguration,
    Source,
    Vec3,
)

Float = NDArray[np.float64]

LEAD_DENSITY = 11_340.0
EXHAUSTIVE_LIMIT = 300_000
"""Máximo de combinaciones discretas (con hasta `max_levers` palancas) para enumerarlas."""
_CHUNK = 50_000
_EPS = 1e-9


class MountKind(StrEnum):
    BALLAST = "ballast"  # cantidad en kg
    FOAM = "foam"  # cantidad en m³


class Minimize(StrEnum):
    MASS = "mass"  # la menor masa añadida
    CHANGES = "changes"  # el menor número de cambios
    COMBINED = "combined"  # un cambio equivale a 0,5 kg añadidos


@dataclass(frozen=True, slots=True)
class MountPoint:
    name: str
    kind: MountKind
    position_m: Vec3
    max_amount: float
    """kg de lastre o m³ de espuma."""
    step: float
    density_kg_m3: float

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise InputError("Cada punto de montaje necesita un nombre")
        if self.step <= 0 or self.max_amount < self.step:
            raise InputError(f"Punto «{self.name}»: el máximo debe ser al menos un incremento")
        if self.density_kg_m3 <= 0:
            raise InputError(f"Punto «{self.name}»: la densidad debe ser positiva")

    def mass_volume(self, amount: float) -> tuple[float, float]:
        if self.kind is MountKind.BALLAST:
            return amount, amount / self.density_kg_m3
        return amount * self.density_kg_m3, amount


@dataclass(frozen=True, slots=True)
class Movable:
    component_index: int
    """Índice en `config.components` (debe estar instalado)."""
    min_shift_m: Vec3
    max_shift_m: Vec3
    step_m: float

    def __post_init__(self) -> None:
        if self.step_m <= 0:
            raise InputError("El incremento de un movimiento debe ser positivo")
        for lo, hi in zip(self.min_shift_m, self.max_shift_m, strict=True):
            if lo > 0 or hi < 0:
                raise InputError("El rango de movimiento debe incluir el cero (posición actual)")

    def axes(self) -> list[int]:
        return [
            a for a in range(3) if self.max_shift_m[a] - self.min_shift_m[a] >= self.step_m - _EPS
        ]


@dataclass(frozen=True, slots=True)
class Objective:
    net_buoyancy_min_kg: float
    net_buoyancy_max_kg: float
    pitch_tolerance_deg: float = 1.0
    roll_tolerance_deg: float = 1.0
    bg_min_m: float = 0.0
    minimize: Minimize = Minimize.COMBINED

    def __post_init__(self) -> None:
        if self.net_buoyancy_min_kg > self.net_buoyancy_max_kg:
            raise InputError("El rango de flotabilidad está invertido")
        if not (0 < self.pitch_tolerance_deg < 45 and 0 < self.roll_tolerance_deg < 45):
            raise InputError("Las tolerancias de cabeceo y escora deben estar entre 0° y 45°")
        if self.bg_min_m < 0:
            raise InputError("El BG mínimo no puede ser negativo")


@dataclass(frozen=True, slots=True)
class SolverInput:
    points: tuple[MountPoint, ...] = ()
    movables: tuple[Movable, ...] = ()
    objective: Objective = field(default_factory=lambda: Objective(0.0, 0.5))
    alternatives: int = 5
    max_levers: int = 3
    method: str = "auto"
    """auto, exhaustive u optimization (las dos últimas, para pruebas)."""


@dataclass(frozen=True, slots=True)
class Addition:
    point: MountPoint
    amount: float
    mass_kg: float
    volume_m3: float


@dataclass(frozen=True, slots=True)
class Move:
    movable: Movable
    name: str
    shift_m: Vec3


@dataclass(frozen=True, slots=True)
class Alternative:
    additions: tuple[Addition, ...]
    moves: tuple[Move, ...]
    result: HydrostaticResult
    meets: bool
    violations: tuple[str, ...]
    added_mass_kg: float
    changes: int
    score: float


@dataclass(frozen=True, slots=True)
class SolverResult:
    base: HydrostaticResult
    alternatives: tuple[Alternative, ...]
    method: str
    evaluated: int
    base_meets: bool


# --- variables y evaluación vectorizada -----------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Var:
    lever: int  # índice de palanca (puntos primero, luego movibles)
    step: float
    lo: float
    hi: float
    a_mass: float  # derivadas de las sumas respecto a la variable
    a_vol: float
    a_sg: Vec3
    a_sb: Vec3
    axis: int = -1  # eje del movimiento (-1 en los puntos de montaje)

    def grid(self) -> Float:
        lo = math.ceil(self.lo / self.step - _EPS)
        hi = math.floor(self.hi / self.step + _EPS)
        return np.arange(lo, hi + 1, dtype=np.float64) * self.step


@dataclass(frozen=True, slots=True)
class _Eval:
    """Resultados de N combinaciones a la vez (arrays de longitud N)."""

    meq: Float
    pitch: Float
    roll: Float
    dx: Float
    dy: Float
    dz: Float
    stable: NDArray[np.bool_]


class _Model:
    """Sumas de la configuración base y derivadas lineales de cada variable."""

    def __init__(self, config: RovConfiguration, env: Environment, inp: SolverInput) -> None:
        installed = [c for c in config.components if c.installed]
        if not installed:
            raise InputError("No hay componentes instalados en la configuración")
        self.rho = env.water_density_kg_m3
        self.g = env.gravity_m_s2
        m = np.array([c.quantity * c.mass_kg for c in installed])
        v = np.array([c.quantity * c.volume_m3 for c in installed])
        rg = np.array([c.cg_m for c in installed])
        rb = np.array([c.effective_cb_m for c in installed])
        self.m0 = float(m.sum())
        self.v0 = float(v.sum())
        self.sg0 = m @ rg
        self.sb0 = v @ rb
        loads = config.external_loads
        self.f_ext = math.fsum(load.force_z_n for load in loads)
        self.sf = np.zeros(3)
        for load in loads:
            self.sf += load.force_z_n * np.asarray(load.point_m)
        self.objective = inp.objective
        self.vars: list[_Var] = []
        for i, p in enumerate(inp.points):
            mass, vol = p.mass_volume(1.0)
            pos = p.position_m
            self.vars.append(
                _Var(i, p.step, 0.0, p.max_amount, mass, vol, _scale(pos, mass), _scale(pos, vol))
            )
        for j, mv in enumerate(inp.movables):
            if not 0 <= mv.component_index < len(config.components):
                raise InputError("Componente movible fuera de rango")
            comp = config.components[mv.component_index]
            if not comp.installed:
                raise InputError(f"«{comp.name}» no está instalado: no se puede mover")
            cm = comp.quantity * comp.mass_kg
            cv = comp.quantity * comp.volume_m3
            for axis in mv.axes():
                unit = tuple(1.0 if a == axis else 0.0 for a in range(3))
                self.vars.append(
                    _Var(len(inp.points) + j, mv.step_m, mv.min_shift_m[axis],
                         mv.max_shift_m[axis], 0.0, 0.0, _scale(unit, cm), _scale(unit, cv),
                         axis)
                )  # fmt: skip
        self.n_levers = len(inp.points) + len(inp.movables)
        self.a_mass = np.array([v.a_mass for v in self.vars])
        self.a_vol = np.array([v.a_vol for v in self.vars])
        self.a_sg = np.array([v.a_sg for v in self.vars]).reshape(-1, 3)
        self.a_sb = np.array([v.a_sb for v in self.vars]).reshape(-1, 3)
        self.point_vars = np.array([v.lever < len(inp.points) for v in self.vars], dtype=bool)
        self.lever_of = np.array([v.lever for v in self.vars], dtype=np.int64)

    def evaluate(self, x: Float) -> _Eval:
        """x: (N, k). Devuelve m_eq, cabeceo, escora (°), dz del offset y estabilidad."""
        mass = self.m0 + x @ self.a_mass
        vol = self.v0 + x @ self.a_vol
        sg = self.sg0 + x @ self.a_sg
        sb = self.sb0 + x @ self.a_sb
        with np.errstate(invalid="ignore", divide="ignore"):
            cg = sg / mass[:, None]
            upward = self.rho * self.g * vol + self.f_ext
            p = (self.rho * self.g * sb + self.sf) / upward[:, None]
        off = p - cg
        dx, dy, dz = off[:, 0], off[:, 1], off[:, 2]
        stable = (upward > 0) & (dz > COINCIDENT_CENTRES_M) & (vol > 0) & (mass > 0)
        pitch = np.degrees(np.arctan2(dx, np.hypot(dy, dz)))
        roll = np.degrees(np.arctan2(dy, dz))
        meq = self.rho * vol - mass + self.f_ext / self.g
        return _Eval(meq, pitch, roll, dx, dy, dz, stable)

    def violation(self, ev: _Eval) -> Float:
        """Incumplimiento normalizado (0 = cumple): 0,1 kg, 1° y 5 mm pesan lo mismo."""
        o = self.objective
        v_meq = np.maximum(0, np.maximum(o.net_buoyancy_min_kg - ev.meq,
                                         ev.meq - o.net_buoyancy_max_kg))  # fmt: skip
        v_pitch = np.maximum(0, np.abs(ev.pitch) - o.pitch_tolerance_deg)
        v_roll = np.maximum(0, np.abs(ev.roll) - o.roll_tolerance_deg)
        v_bg = np.maximum(0, o.bg_min_m - ev.dz)
        total = v_meq / 0.1 + v_pitch + v_roll + v_bg / 0.005
        return np.where(ev.stable, total, 1e6)

    def cost(self, x: Float, ev: _Eval) -> tuple[Float, Float, Float]:
        """(coste, masa añadida, nº de cambios) de cada fila."""
        added = np.abs(x[:, self.point_vars]) @ self.a_mass[self.point_vars]
        active = np.abs(x) > _EPS
        lever_active = np.zeros((x.shape[0], self.n_levers), dtype=bool)
        for k in range(x.shape[1]):
            lever_active[:, self.lever_of[k]] |= active[:, k]
        changes = lever_active.sum(axis=1).astype(np.float64)
        moved = np.abs(x[:, ~self.point_vars]).sum(axis=1)
        o = self.objective
        mid = 0.5 * (o.net_buoyancy_min_kg + o.net_buoyancy_max_kg)
        span = max(o.net_buoyancy_max_kg - o.net_buoyancy_min_kg, 0.01)
        closeness = 0.01 * np.abs(ev.meq - mid) / span + 0.001 * (
            np.abs(ev.pitch) + np.abs(ev.roll)
        )
        if o.minimize is Minimize.MASS:
            cost = added + 0.001 * changes
        elif o.minimize is Minimize.CHANGES:
            cost = 10.0 * changes + added
        else:
            cost = 0.5 * changes + added
        return cost + 0.05 * moved + closeness, added, changes

    def lever_key(self, row: Float) -> frozenset[int]:
        return frozenset(int(self.lever_of[k]) for k in range(row.size) if abs(row[k]) > _EPS)


def _scale(v: Sequence[float], s: float) -> Vec3:
    return (v[0] * s, v[1] * s, v[2] * s)


# --- búsqueda --------------------------------------------------------------------------------


class _Pool:
    """Mejor candidato por conjunto de palancas; primero los que cumplen."""

    def __init__(self, model: _Model) -> None:
        self.model = model
        self.best: dict[frozenset[int], tuple[float, float, Float]] = {}
        self.evaluated = 0

    def add(self, x: Float) -> None:
        if x.size == 0:
            return
        self.evaluated += x.shape[0]
        ev = self.model.evaluate(x)
        viol = self.model.violation(ev)
        cost, _, _ = self.model.cost(x, ev)
        # Los que cumplen compiten por coste; los que no, por incumplimiento
        order = np.lexsort((cost, viol))
        seen: set[frozenset[int]] = set()
        for idx in order:
            key = self.model.lever_key(x[idx])
            if key in seen:
                continue
            seen.add(key)
            cand = (float(viol[idx]), float(cost[idx]), x[idx].copy())
            old = self.best.get(key)
            if old is None or (cand[0] > 0, cand[0], cand[1]) < (old[0] > 0, old[0], old[1]):
                self.best[key] = cand

    def ranked(self) -> list[Float]:
        def key(c: tuple[float, float, Float]) -> tuple[bool, float, float]:
            fails = c[0] > 1e-9
            return (fails, c[0] if fails else 0.0, c[1])

        items = sorted(self.best.values(), key=key)
        return [c[2] for c in items]


def _lever_options(model: _Model) -> list[tuple[list[int], Float]]:
    """Para cada palanca: sus variables y la matriz de combinaciones discretas no nulas."""
    out: list[tuple[list[int], Float]] = []
    for lever in range(model.n_levers):
        idx = [k for k, v in enumerate(model.vars) if v.lever == lever]
        if not idx:
            out.append((idx, np.zeros((0, 0))))
            continue
        grids = [model.vars[k].grid() for k in idx]
        mesh = np.array(np.meshgrid(*grids, indexing="ij")).reshape(len(idx), -1).T
        nonzero = mesh[np.any(np.abs(mesh) > _EPS, axis=1)]
        out.append((idx, nonzero))
    return out


def _subset_count(options: list[tuple[list[int], Float]], max_levers: int) -> int:
    """Combinaciones con como mucho `max_levers` palancas activas."""
    sizes = [opt.shape[0] for _, opt in options]
    total = 1  # sin cambios
    for size in range(1, max_levers + 1):
        for subset in itertools.combinations(range(len(sizes)), size):
            n = 1
            for lever in subset:
                n *= sizes[lever]
            total += n
            if total > EXHAUSTIVE_LIMIT:
                return total
    return total


def _exhaustive(model: _Model, pool: _Pool, max_levers: int) -> None:
    """Enumera todas las combinaciones discretas con hasta `max_levers` palancas (exacto)."""
    options = _lever_options(model)
    k = len(model.vars)
    pool.add(np.zeros((1, k)))
    for size in range(1, max_levers + 1):
        for subset in itertools.combinations(range(model.n_levers), size):
            parts = [options[lever] for lever in subset]
            if any(opt.shape[0] == 0 for _, opt in parts):
                continue
            # Producto cartesiano de las filas de cada palanca, por bloques
            counts = [opt.shape[0] for _, opt in parts]
            total = math.prod(counts)
            for start in range(0, total, _CHUNK):
                flat = np.arange(start, min(start + _CHUNK, total))
                x = np.zeros((flat.size, k))
                rest = flat
                for (idx, opt), count in zip(reversed(parts), reversed(counts), strict=True):
                    rows = rest % count
                    rest = rest // count
                    x[:, idx] = opt[rows]
                pool.add(x)


def _optimize(model: _Model, pool: _Pool, max_levers: int) -> None:
    k = len(model.vars)
    o = model.objective
    tan_p = math.tan(math.radians(o.pitch_tolerance_deg))
    tan_r = math.tan(math.radians(o.roll_tolerance_deg))
    dz_min = max(o.bg_min_m, 2 * COINCIDENT_CENTRES_M)
    levers = list(range(model.n_levers))
    pool.add(np.zeros((1, k)))  # sin cambios
    for size in range(1, min(max_levers, model.n_levers) + 1):
        for subset in itertools.combinations(levers, size):
            idx = [i for i, v in enumerate(model.vars) if v.lever in subset]
            if not idx:
                continue

            def full(y: Float, idx: list[int] = idx) -> Float:
                x = np.zeros((1, k))
                x[0, idx] = y
                return x

            def objective(y: Float, idx: list[int] = idx) -> float:
                x = full(y, idx)
                added = float(np.abs(x[0, model.point_vars]) @ model.a_mass[model.point_vars])
                shifts: Float = x[0, ~model.point_vars]
                moved = float(shifts @ shifts)
                return added + 10.0 * moved

            def constraints(y: Float, idx: list[int] = idx) -> Float:
                ev = model.evaluate(full(y, idx))
                dx, dy, dz = float(ev.dx[0]), float(ev.dy[0]), float(ev.dz[0])
                h = math.hypot(dy, dz)
                meq = float(ev.meq[0])
                return np.array([
                    meq - o.net_buoyancy_min_kg,
                    o.net_buoyancy_max_kg - meq,
                    tan_p * h - dx,
                    tan_p * h + dx,
                    tan_r * dz - dy,
                    tan_r * dz + dy,
                    dz - dz_min,
                ])  # fmt: skip

            bounds = [(model.vars[i].lo, model.vars[i].hi) for i in idx]
            starts = [np.zeros(len(idx)), np.array([0.5 * (lo + hi) for lo, hi in bounds])]
            for start in starts:
                y, ok = _slsqp(objective, constraints, start, bounds)
                pool.add(_rounded_neighbours(model, idx, y, k))
                if ok:
                    break  # el segundo punto de partida solo si el primero no converge


def _slsqp(
    objective: Callable[[Float], float],
    constraints: Callable[[Float], Float],
    start: Float,
    bounds: list[tuple[float, float]],
) -> tuple[Float, bool]:
    """SLSQP de SciPy (sin stubs de tipos): solución recortada a los límites y si convergió."""
    from scipy import optimize  # pyright: ignore[reportMissingTypeStubs]

    minimize: Any = optimize.minimize  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        res: Any = minimize(
            objective,
            start,
            method="SLSQP",
            bounds=bounds,
            constraints=[{"type": "ineq", "fun": constraints}],
            options={"maxiter": 200, "ftol": 1e-9},
        )
    lo = np.array([b[0] for b in bounds])
    hi = np.array([b[1] for b in bounds])
    x = np.clip(np.asarray(res.x, dtype=np.float64), lo, hi)
    return x, bool(res.success)


def _rounded_neighbours(model: _Model, idx: list[int], y: Float, k: int) -> Float:
    """Combinaciones de valores discretos alrededor de la solución continua."""
    options: list[list[float]] = []
    wide = len(idx) <= 4
    for i, value in zip(idx, y, strict=True):
        var = model.vars[i]
        base = math.floor(value / var.step + _EPS)
        steps = range(base - 1, base + 3) if wide else range(base, base + 2)
        grid = sorted({min(max(s * var.step, var.lo), var.hi) for s in steps})
        options.append(grid)
    rows = np.array(list(itertools.product(*options)), dtype=np.float64)
    x = np.zeros((rows.shape[0], k))
    x[:, idx] = rows
    return x


# --- aplicación y verificación ---------------------------------------------------------------


def apply_changes(
    config: RovConfiguration, additions: Sequence[Addition], moves: Sequence[Move]
) -> RovConfiguration:
    """Configuración nueva con los cambios aplicados (la de origen no se toca)."""
    components = list(config.components)
    for move in moves:
        comp = components[move.movable.component_index]
        dx, dy, dz = move.shift_m
        cg = (comp.cg_m[0] + dx, comp.cg_m[1] + dy, comp.cg_m[2] + dz)
        cb = (
            None if comp.cb_m is None else (comp.cb_m[0] + dx, comp.cb_m[1] + dy, comp.cb_m[2] + dz)
        )
        components[move.movable.component_index] = replace(comp, cg_m=cg, cb_m=cb)
    for add in additions:
        p = add.point
        ballast = p.kind is MountKind.BALLAST
        components.append(
            Component(
                name=f"{'Lastre' if ballast else 'Espuma'} {p.name}",
                mass_kg=add.mass_kg,
                volume_m3=add.volume_m3,
                cg_m=p.position_m,
                displacement_type=DisplacementType.BALLAST if ballast else DisplacementType.FOAM,
                mass_source=Source.ESTIMATED,
                volume_source=Source.ESTIMATED,
                position_source=Source.ESTIMATED,
                group="solver",
                category="lastre" if ballast else "flotación",
            )
        )
    return RovConfiguration(tuple(components), config.external_loads, config.name)


def _es(value: float, spec: str) -> str:
    """Número con coma decimal, como lo muestra la interfaz."""
    return format(value, spec).replace(".", ",")


def check(result: HydrostaticResult, objective: Objective) -> list[str]:
    """Qué incumple un resultado respecto al objetivo (lista vacía si cumple).

    Los ángulos llevan dos decimales: con uno, «+1,0° (tolerancia ±1°)» parecería cumplir.
    """
    o = objective
    out: list[str] = []
    meq = result.net_buoyancy_kg
    if not o.net_buoyancy_min_kg - 1e-9 <= meq <= o.net_buoyancy_max_kg + 1e-9:
        out.append(
            f"flotabilidad {_es(meq, '+.3f')} kg fuera de [{_es(o.net_buoyancy_min_kg, '+.3f')}; "
            f"{_es(o.net_buoyancy_max_kg, '+.3f')}]"
        )
    att = result.attitude
    offset = result.effective_offset_m
    if att is None or offset is None:
        out.append("sin equilibrio estable")
        return out
    if abs(att.bow_up_deg) > o.pitch_tolerance_deg + 1e-9:
        out.append(
            f"cabeceo {_es(att.bow_up_deg, '+.2f')}° "
            f"(tolerancia ±{_es(o.pitch_tolerance_deg, 'g')}°)"
        )
    if abs(att.heel_starboard_deg) > o.roll_tolerance_deg + 1e-9:
        out.append(
            f"escora {_es(att.heel_starboard_deg, '+.2f')}° "
            f"(tolerancia ±{_es(o.roll_tolerance_deg, 'g')}°)"
        )
    if offset[2] < o.bg_min_m - 1e-9:
        out.append(
            f"BG vertical {_es(offset[2] * 1000, '.1f')} mm < {_es(o.bg_min_m * 1000, '.1f')} mm"
        )
    return out
    if abs(att.bow_up_deg) > o.pitch_tolerance_deg + 1e-9:
        out.append(f"cabeceo {att.bow_up_deg:+.1f}° (tolerancia ±{o.pitch_tolerance_deg:g}°)")
    if abs(att.heel_starboard_deg) > o.roll_tolerance_deg + 1e-9:
        out.append(f"escora {att.heel_starboard_deg:+.1f}° (tolerancia ±{o.roll_tolerance_deg:g}°)")
    if offset[2] < o.bg_min_m - 1e-9:
        out.append(f"BG vertical {offset[2] * 1000:.1f} mm < {o.bg_min_m * 1000:.1f} mm")
    return out


def _decode(
    model: _Model, inp: SolverInput, config: RovConfiguration, row: Float
) -> tuple[list[Addition], list[Move]]:
    additions: list[Addition] = []
    shifts: dict[int, list[float]] = {}
    for k, var in enumerate(model.vars):
        value = float(row[k])
        if abs(value) <= _EPS:
            continue
        if var.lever < len(inp.points):
            p = inp.points[var.lever]
            mass, vol = p.mass_volume(value)
            additions.append(Addition(p, value, mass, vol))
        else:
            j = var.lever - len(inp.points)
            shifts.setdefault(j, [0.0, 0.0, 0.0])[var.axis] += value
    moves = [
        Move(
            inp.movables[j],
            config.components[inp.movables[j].component_index].name,
            (s[0], s[1], s[2]),
        )
        for j, s in sorted(shifts.items())
    ]
    return additions, moves


def solve(config: RovConfiguration, environment: Environment, inp: SolverInput) -> SolverResult:
    """Busca las mejores alternativas. Lanza InputError si la entrada no es válida."""
    if not inp.points and not inp.movables:
        raise InputError("Indica al menos un punto de montaje o un componente movible")
    if not 1 <= inp.alternatives <= 20:
        raise InputError("El número de alternativas debe estar entre 1 y 20")
    base = compute(config, environment)
    model = _Model(config, environment, inp)
    pool = _Pool(model)
    max_levers = max(1, min(inp.max_levers, 4))
    method = inp.method
    if method == "auto":
        size = _subset_count(_lever_options(model), max_levers)
        method = "exhaustive" if size <= EXHAUSTIVE_LIMIT else "optimization"
    if method == "exhaustive":
        _exhaustive(model, pool, max_levers)
    else:
        _optimize(model, pool, max_levers)

    alternatives: list[Alternative] = []
    for row in pool.ranked():
        additions, moves = _decode(model, inp, config, row)
        if not additions and not moves:
            continue  # «no hacer nada» se informa aparte (base_meets)
        modified = apply_changes(config, additions, moves)
        result = compute(modified, environment)
        violations = check(result, inp.objective)
        ev = model.evaluate(row[None, :])
        cost, added, changes = model.cost(row[None, :], ev)
        alternatives.append(
            Alternative(
                additions=tuple(additions),
                moves=tuple(moves),
                result=result,
                meets=not violations,
                violations=tuple(violations),
                added_mass_kg=float(added[0]),
                changes=int(changes[0]),
                score=float(cost[0]),
            )
        )
    # Las que cumplen primero; dentro de cada grupo se mantiene el orden del pool
    alternatives.sort(key=lambda a: not a.meets)
    return SolverResult(
        base=base,
        alternatives=tuple(alternatives[: inp.alternatives]),
        method=method,
        evaluated=pool.evaluated,
        base_meets=not check(base, inp.objective),
    )
