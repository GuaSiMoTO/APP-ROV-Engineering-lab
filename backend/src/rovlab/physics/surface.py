"""Flotación en superficie: calado, trimado y escora del ROV flotando (spec §2.11).

Cada componente con forma se describe con celdas (puntos con el volumen que representan,
en el marco del ROV). Una celda se trata como una lámina de espesor `h` perpendicular a la
vertical: la fracción sumergida pasa linealmente de 1 a 0 cuando su centro cruza la
superficie (a ±h/2). Así el volumen sumergido y sus momentos son funciones continuas de la
posición, el error es del orden de la celda y, totalmente sumergido, el resultado coincide
con el del motor hidrostático (la forma se escala al volumen del componente y se centra en
su CB).

El equilibrio es el mínimo de la energía potencial

    E(c, θ, φ) = W·z_G − ρ·g·∫_sumergido z dV − Σ F_k·z_k

con z la altura sobre la superficie: z = n·x − c, n = (sen θ, cos θ sen φ, cos θ cos φ) la
vertical en el marco del ROV (θ proa arriba, φ escora a estribor, como en la actitud
sumergida) y c la altura de la superficie en ese marco. El gradiente de E es el balance de
fuerzas y momentos, y su hessiano da la estabilidad: el área de flotación y la rigidez en
escora y en cabeceo (de la que salen los GM). Se busca con Newton amortiguado desde el ROV
nivelado, que equivale a soltarlo derecho en el agua.
"""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from rovlab.physics.hydrostatics import Attitude, compute
from rovlab.physics.model import Environment, InputError, RovConfiguration, Vec3
from rovlab.physics.notices import Notice, Severity

FloatArray = NDArray[np.float64]

SHAPE_MAGIC = b"ROVSHAPE1\n"
MAX_SHAPE_CELLS = 5_000_000
SHAPE_VOLUME_MISMATCH = 0.2
"""Si el volumen de la forma y el del componente difieren más de un 20 %, se avisa: la
forma se escala igualmente, pero puede que no corresponda a ese componente."""
SHAPE_MISMATCH_MIN_FRACTION = 0.002
LARGE_ANGLE_DEG = 30.0
MAX_ITERATIONS = 100
SILHOUETTE_MAX_CELLS = 220


# --- formas -------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, eq=False)
class Shape:
    """Forma de un componente: celdas en el marco del ROV (m) y su volumen (m³)."""

    points_m: FloatArray  # (n, 3)
    weights_m3: FloatArray  # (n,)
    cell_m: float

    def __post_init__(self) -> None:
        n = len(self.weights_m3)
        if self.points_m.shape != (n, 3):
            raise InputError("Forma no válida: puntos y volúmenes no coinciden")
        if n == 0 or n > MAX_SHAPE_CELLS:
            raise InputError(f"Forma no válida: {n} celdas")
        if not (math.isfinite(self.cell_m) and 0 < self.cell_m < 1):
            raise InputError("Forma no válida: tamaño de celda fuera de rango")
        if not (np.all(np.isfinite(self.points_m)) and np.all(np.isfinite(self.weights_m3))):
            raise InputError("Forma no válida: hay valores no finitos")
        if np.any(self.weights_m3 < 0) or float(self.weights_m3.sum()) <= 0:
            raise InputError("Forma no válida: volúmenes negativos o nulos")

    @property
    def volume_m3(self) -> float:
        return float(self.weights_m3.sum())

    @property
    def centroid_m(self) -> Vec3:
        c = (self.weights_m3[:, None] * self.points_m).sum(axis=0) / self.volume_m3
        return (float(c[0]), float(c[1]), float(c[2]))


def shape_to_bytes(shape: Shape) -> bytes:
    """Serialización estable (mismos datos → mismos bytes, para guardarla por contenido)."""
    header = json.dumps(
        {"cells": len(shape.weights_m3), "cell_m": round(shape.cell_m, 9)},
        sort_keys=True,
    ).encode()
    return b"".join(
        (
            SHAPE_MAGIC,
            header,
            b"\n",
            np.ascontiguousarray(shape.points_m, dtype="<f4").tobytes(),
            np.ascontiguousarray(shape.weights_m3, dtype="<f4").tobytes(),
        )
    )


def shape_from_bytes(data: bytes) -> Shape:
    if not data.startswith(SHAPE_MAGIC):
        raise InputError("No es un fichero de forma de ROV Engineering Lab")
    end = data.find(b"\n", len(SHAPE_MAGIC))
    if end < 0 or end - len(SHAPE_MAGIC) > 1000:
        raise InputError("Cabecera de forma no válida")
    try:
        header = json.loads(data[len(SHAPE_MAGIC) : end])
        n = int(header["cells"])
        cell = float(header["cell_m"])
    except (ValueError, KeyError, TypeError) as exc:
        raise InputError("Cabecera de forma no válida") from exc
    if not 0 < n <= MAX_SHAPE_CELLS:
        raise InputError(f"Forma no válida: {n} celdas")
    body = data[end + 1 :]
    if len(body) != n * 16:
        raise InputError("Forma no válida: tamaño de los datos incorrecto")
    points = np.frombuffer(body, dtype="<f4", count=3 * n).reshape(n, 3).astype(np.float64)
    weights = np.frombuffer(body, dtype="<f4", count=n, offset=12 * n).astype(np.float64)
    return Shape(points_m=points, weights_m3=weights, cell_m=cell)


# --- resultado ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SurfaceComponent:
    index: int  # posición en `config.components`
    name: str
    volume_m3: float
    emerged_fraction: float
    has_shape: bool


@dataclass(frozen=True, slots=True)
class Silhouette:
    """Silueta del ROV flotando, vista de perfil o desde popa, en celdas.

    `rows[k]` son tramos [inicio, longitud, inicio, longitud, ...] de la fila de altura
    v0 + k·cell (k = 0 abajo). u0 y v0 son la esquina de la primera celda; z = 0 es la
    superficie del agua.
    """

    cell_m: float
    u0_m: float
    v0_m: float
    rows: tuple[tuple[int, ...], ...]


@dataclass(frozen=True, slots=True)
class SurfaceResult:
    floats: bool
    reserve_buoyancy_kg: float
    """Flotabilidad neta totalmente sumergido: cuánto peso más podría llevar sin hundirse."""
    attitude: Attitude | None
    submerged_volume_m3: float
    emerged_volume_fraction: float
    waterplane_area_m2: float
    freeboard_m: float
    """Altura del punto más alto sobre el agua."""
    draft_m: float
    """Profundidad del punto más bajo."""
    cg_depth_m: float
    """Profundidad del CG bajo la superficie (negativa si está por encima)."""
    trim_stiffness_nm_per_rad: float | None
    heel_stiffness_nm_per_rad: float | None
    gm_longitudinal_m: float | None
    gm_transverse_m: float | None
    stable: bool
    waterplane_normal: Vec3
    """Vertical en el marco del ROV: la superficie es el plano n·x = waterplane_offset."""
    waterplane_offset_m: float
    shaped_volume_fraction: float
    components: tuple[SurfaceComponent, ...]
    profile: Silhouette | None
    stern: Silhouette | None
    cg_world_m: Vec3 | None
    cb_world_m: Vec3 | None
    iterations: int
    notices: tuple[Notice, ...]


# --- cálculo ------------------------------------------------------------------------------


def _litres(volume_m3: float) -> str:
    return f"{volume_m3 * 1000:.3f}".replace(".", ",")


def _normal(theta: float, phi: float) -> FloatArray:
    ct = math.cos(theta)
    return np.array([math.sin(theta), ct * math.sin(phi), ct * math.cos(phi)])


@dataclass(slots=True)
class _Cells:
    points: FloatArray
    weights: FloatArray
    half: FloatArray  # h/2 de cada celda
    owner: NDArray[np.intp]  # índice del componente


@dataclass(slots=True)
class _State:
    energy: float
    grad: FloatArray
    hess: FloatArray
    volume: float
    s: FloatArray
    frac: FloatArray
    area: float


class _Problem:
    def __init__(
        self,
        cells: _Cells,
        weight_n: float,
        cg: FloatArray,
        loads: list[tuple[float, FloatArray]],
        rho_g: float,
    ) -> None:
        self.cells = cells
        self.w = weight_n
        self.g = cg
        self.loads = loads
        self.rho_g = rho_g
        self.load_force = math.fsum(f for f, _ in loads)
        self.load_moment = sum((f * p for f, p in loads), np.zeros(3))

    def submerged(self, s: FloatArray) -> tuple[FloatArray, FloatArray]:
        """Fracción sumergida de cada celda y ∫ z dV de su parte sumergida."""
        h2 = self.cells.half
        w = self.cells.weights
        frac = np.clip(0.5 - s / (2 * h2), 0.0, 1.0)
        top = np.minimum(s + h2, 0.0)
        low = s - h2
        q = np.where(low < 0, w / (4 * h2) * (top * top - low * low), 0.0)
        return frac, q

    def state(self, x: FloatArray) -> _State:
        c, theta, phi = float(x[0]), float(x[1]), float(x[2])
        n = _normal(theta, phi)
        p = self.cells.points
        s = p @ n - c
        frac, q = self.submerged(s)
        w = self.cells.weights
        wf = w * frac
        volume = float(wf.sum())
        moment = wf @ p
        energy = (
            self.w * (float(n @ self.g) - c)
            - self.rho_g * float(q.sum())
            - float(n @ self.load_moment)
            + self.load_force * c
        )
        grad_c = -self.w + self.rho_g * volume + self.load_force
        grad_n = self.w * self.g - self.rho_g * moment - self.load_moment
        # Hessiano: solo las celdas que cortan la superficie (f' = −1/h).
        ramp = (frac > 0) & (frac < 1)
        k = w[ramp] / (2 * self.cells.half[ramp])  # w/h
        pr = p[ramp]
        area = float(k.sum())
        h_cc = self.rho_g * area
        h_cn = -self.rho_g * (k @ pr)
        h_nn = self.rho_g * (pr.T * k) @ pr

        st, ct = math.sin(theta), math.cos(theta)
        sp, cp = math.sin(phi), math.cos(phi)
        dn = np.array([[ct, -st * sp, -st * cp], [0.0, ct * cp, -ct * sp]])  # ∂n/∂θ, ∂n/∂φ
        d2 = np.array(
            [
                [-n, np.array([0.0, -st * cp, st * sp])],
                [np.array([0.0, -st * cp, st * sp]), np.array([0.0, -ct * sp, -ct * cp])],
            ]
        )
        grad = np.array([grad_c, grad_n @ dn[0], grad_n @ dn[1]])
        hess = np.empty((3, 3))
        hess[0, 0] = h_cc
        hess[0, 1:] = hess[1:, 0] = dn @ h_cn
        hess[1:, 1:] = dn @ h_nn @ dn.T + np.einsum("ijk,k->ij", d2, grad_n)
        return _State(energy, grad, hess, volume, s, frac, area)


def _initial_offset(problem: _Problem, target_volume: float) -> float:
    """Altura de la superficie con el ROV nivelado para desplazar `target_volume`."""
    z = problem.cells.points[:, 2]
    lo = float((z - problem.cells.half).min()) - 1e-6
    hi = float((z + problem.cells.half).max()) + 1e-6
    w, h = problem.cells.weights, 2 * problem.cells.half
    for _ in range(60):
        mid = (lo + hi) / 2
        volume = float(w @ np.clip(0.5 - (z - mid) / h, 0.0, 1.0))
        if abs(volume - target_volume) <= 1e-12 * target_volume:
            return mid
        if volume < target_volume:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def _descend(problem: _Problem, x0: FloatArray, length: float) -> tuple[FloatArray, _State, int]:
    """Newton amortiguado sobre E. Escala: c en unidades de `length`, ángulos en rad."""
    scale = np.array([length, 1.0, 1.0])
    x = x0.copy()
    st = problem.state(x)
    tol_force = 1e-9 * problem.w
    tol_moment = 1e-9 * problem.w * length
    for iteration in range(1, MAX_ITERATIONS + 1):
        g = st.grad * scale
        h = st.hess * np.outer(scale, scale)
        if abs(st.grad[0]) < tol_force and np.all(np.abs(st.grad[1:]) < tol_moment):
            return x, st, iteration
        evals, evecs = np.linalg.eigh(h)
        floor = max(1e-9 * float(np.abs(evals).max()), 1e-12 * problem.w * length)
        step = -(evecs @ ((evecs.T @ g) / np.maximum(np.abs(evals), floor)))
        # No girar más de 0,3 rad por paso ni moverse más de una eslora.
        biggest = max(float(np.abs(step[1:]).max()) / 0.3, abs(float(step[0])))
        if biggest > 1:
            step /= biggest
        t = 1.0
        while True:
            candidate = x + t * step * scale
            new = problem.state(candidate)
            if new.energy <= st.energy - 1e-4 * t * abs(float(g @ step)) or t < 1e-6:
                break
            t /= 2
        if t < 1e-6:
            return x, st, iteration
        x, st = candidate, new
    return x, st, MAX_ITERATIONS


def _reduced_stiffness(h: FloatArray) -> FloatArray | None:
    """Rigidez en cabeceo y escora con el desplazamiento constante (complemento de Schur)."""
    if h[0, 0] <= 0:
        return None
    return h[1:, 1:] - np.outer(h[1:, 0], h[0, 1:]) / h[0, 0]


def _silhouette(u: FloatArray, v: FloatArray, cell: float) -> Silhouette:
    span = max(float(u.max() - u.min()), float(v.max() - v.min()), 1e-6)
    cell = max(cell, span / SILHOUETTE_MAX_CELLS)
    u0 = float(u.min()) - cell / 2
    v0 = float(v.min()) - cell / 2
    iu = np.floor((u - u0) / cell).astype(np.int64)
    iv = np.floor((v - v0) / cell).astype(np.int64)
    nu = int(iu.max()) + 1
    nv = int(iv.max()) + 1
    grid = np.zeros((nv, nu), dtype=bool)
    grid[iv, iu] = True
    rows: list[tuple[int, ...]] = []
    for row in grid:
        padded = np.concatenate(([False], row, [False]))
        edges = np.flatnonzero(np.diff(padded.astype(np.int8)))
        starts, ends = edges[0::2], edges[1::2]
        rows.append(tuple(int(x) for pair in zip(starts, ends - starts, strict=True) for x in pair))
    return Silhouette(cell_m=cell, u0_m=u0, v0_m=v0, rows=tuple(rows))


def surface_equilibrium(
    config: RovConfiguration,
    environment: Environment,
    shapes: Sequence[Shape | None],
) -> SurfaceResult:
    """Equilibrio flotando en superficie. `shapes` va en el orden de `config.components`."""
    if len(shapes) != len(config.components):
        raise InputError("Hace falta una forma (o None) por componente")
    hydro = compute(config, environment)
    rho_g = environment.water_density_kg_m3 * environment.gravity_m_s2
    notices: list[Notice] = []

    pts: list[FloatArray] = []
    wts: list[FloatArray] = []
    halves: list[FloatArray] = []
    owners: list[NDArray[np.intp]] = []
    names: list[str] = []
    indices: list[int] = []
    volumes: list[float] = []
    has_shape: list[bool] = []
    shapeless_volume = 0.0
    shapeless_names: list[str] = []
    mismatches: list[tuple[str, float, float, int]] = []
    for position, (comp, shape) in enumerate(zip(config.components, shapes, strict=True)):
        if not comp.installed or comp.volume_m3 <= 0:
            continue
        idx = len(names)
        indices.append(position)
        volume = comp.quantity * comp.volume_m3
        cb = np.array(comp.effective_cb_m)
        names.append(comp.name)
        volumes.append(volume)
        has_shape.append(shape is not None)
        if shape is None:
            # Cubo del mismo volumen centrado en el CB.
            shapeless_volume += volume
            shapeless_names.append(comp.name)
            pts.append(cb[None, :])
            wts.append(np.array([volume]))
            halves.append(np.array([volume ** (1 / 3) / 2]))
            owners.append(np.array([idx], dtype=np.intp))
            continue
        mismatches.append((comp.name, shape.volume_m3, comp.volume_m3, comp.quantity))
        offset = cb - np.array(shape.centroid_m)
        pts.append(shape.points_m + offset)
        wts.append(shape.weights_m3 * (volume / shape.volume_m3))
        halves.append(np.full(len(shape.weights_m3), shape.cell_m / 2))
        owners.append(np.full(len(shape.weights_m3), idx, dtype=np.intp))

    total_volume = math.fsum(volumes)
    if total_volume <= 0:
        raise InputError("El volumen desplazado total debe ser mayor que cero")
    for name, shape_volume, volume, quantity in mismatches:
        # Solo si la diferencia es apreciable en el conjunto (no por la celda en piezas mínimas).
        relative = volume / shape_volume - 1
        if (
            abs(relative) > SHAPE_VOLUME_MISMATCH
            and quantity * abs(volume - shape_volume) > SHAPE_MISMATCH_MIN_FRACTION * total_volume
        ):
            notices.append(
                Notice(
                    "shape_volume_mismatch",
                    Severity.WARNING,
                    f"El volumen de su forma ({_litres(shape_volume)} L) y el del componente "
                    f"({_litres(volume)} L) difieren un {abs(relative) * 100:.0f} %: se escala "
                    "la forma, pero comprueba que sea la suya.",
                    name,
                )
            )
    cells = _Cells(
        points=np.concatenate(pts),
        weights=np.concatenate(wts),
        half=np.concatenate(halves),
        owner=np.concatenate(owners),
    )
    shaped_fraction = 1 - shapeless_volume / total_volume
    if shapeless_names:
        shown = ", ".join(shapeless_names[:5]) + (" ..." if len(shapeless_names) > 5 else "")
        notices.append(
            Notice(
                "shapeless_components",
                Severity.WARNING if shapeless_volume / total_volume > 0.05 else Severity.INFO,
                f"{len(shapeless_names)} componente(s) sin forma ({_litres(shapeless_volume)} L, "
                f"{shapeless_volume / total_volume * 100:.0f} % del volumen) se tratan como "
                f"cubos del mismo volumen centrados en su CB: {shown}.",
            )
        )

    loads = [(load.force_z_n, np.array(load.point_m)) for load in config.external_loads]
    problem = _Problem(cells, hydro.weight_n, np.array(hydro.cg_m), loads, rho_g)
    target = (hydro.weight_n - problem.load_force) / rho_g
    reserve = hydro.net_force_n / environment.gravity_m_s2

    def empty(floats: bool) -> SurfaceResult:
        return SurfaceResult(
            floats=floats,
            reserve_buoyancy_kg=reserve,
            attitude=None,
            submerged_volume_m3=total_volume if not floats else 0.0,
            emerged_volume_fraction=0.0,
            waterplane_area_m2=0.0,
            freeboard_m=0.0,
            draft_m=0.0,
            cg_depth_m=0.0,
            trim_stiffness_nm_per_rad=None,
            heel_stiffness_nm_per_rad=None,
            gm_longitudinal_m=None,
            gm_transverse_m=None,
            stable=False,
            waterplane_normal=(0.0, 0.0, 1.0),
            waterplane_offset_m=0.0,
            shaped_volume_fraction=shaped_fraction,
            components=tuple(
                SurfaceComponent(i, n, v, 0.0, s)
                for i, n, v, s in zip(indices, names, volumes, has_shape, strict=True)
            ),
            profile=None,
            stern=None,
            cg_world_m=None,
            cb_world_m=None,
            iterations=0,
            notices=tuple(notices),
        )

    if target >= total_volume:
        notices.insert(
            0,
            Notice(
                "sinks",
                Severity.CRITICAL,
                "La flotabilidad neta no es positiva: el ROV no flota, se hunde.",
            ),
        )
        return empty(False)
    if target <= 0:
        notices.insert(
            0,
            Notice(
                "no_weight",
                Severity.CRITICAL,
                "Las cargas externas sostienen todo el peso: el ROV no se apoya en el agua.",
            ),
        )
        return empty(False)

    extent = cells.points.max(axis=0) - cells.points.min(axis=0)
    length = max(float(extent.max()), 0.05)
    x0 = np.array([_initial_offset(problem, target), 0.0, 0.0])
    x, st, iterations = _descend(problem, x0, length)
    # Si se queda en un equilibrio inestable (p. ej. derecho con el CG alto), se empuja en la
    # dirección en que cae y se sigue bajando, como haría el ROV al soltarlo.
    for _ in range(3):
        k2 = _reduced_stiffness(st.hess)
        if k2 is None:
            break
        evals, evecs = np.linalg.eigh(k2)
        if evals[0] > 0:
            break
        if not any(n.code == "upright_unstable" for n in notices):
            notices.append(
                Notice(
                    "upright_unstable",
                    Severity.WARNING,
                    "Derecho no es estable flotando: se inclina hasta la posición que se indica.",
                )
            )
        kick = evecs[:, 0] * 0.05
        x, st, more = _descend(problem, x + np.array([0.0, kick[0], kick[1]]), length)
        iterations += more
    theta, phi = float(x[1]), float(x[2])
    phi = math.remainder(phi, 2 * math.pi)

    converged = abs(st.grad[0]) < 1e-6 * problem.w and bool(
        np.all(np.abs(st.grad[1:]) < 1e-6 * problem.w * length)
    )
    if not converged:
        notices.append(
            Notice(
                "surface_not_converged",
                Severity.CRITICAL,
                "No se ha encontrado una posición de equilibrio flotando; los valores son "
                "los del último intento.",
            )
        )

    trim_k = heel_k = gm_l = gm_t = None
    stable = False
    k2 = _reduced_stiffness(st.hess)
    if k2 is not None:
        trim_k, heel_k = float(k2[0, 0]), float(k2[1, 1])
        displacement = rho_g * st.volume
        gm_l, gm_t = trim_k / displacement, heel_k / displacement
        stable = converged and bool(np.all(np.linalg.eigvalsh(k2) > 0))
    if converged and not stable:
        notices.append(
            Notice(
                "surface_unstable",
                Severity.CRITICAL,
                "La posición de equilibrio encontrada flotando es inestable (GM negativo).",
            )
        )
    if max(abs(theta), abs(phi)) > math.radians(LARGE_ANGLE_DEG):
        notices.append(
            Notice(
                "surface_large_angle",
                Severity.WARNING,
                f"Flotando se inclina más de {LARGE_ANGLE_DEG:.0f}°: comprueba que la forma "
                "esté completa (piezas sin forma o mal colocadas cambian mucho el resultado).",
            )
        )

    n = _normal(theta, phi)
    c = float(x[0])
    w = cells.weights
    submerged_by_comp = np.bincount(cells.owner, weights=w * st.frac, minlength=len(names))
    components = tuple(
        SurfaceComponent(
            index=indices[i],
            name=names[i],
            volume_m3=volumes[i],
            emerged_fraction=max(0.0, min(1.0, 1 - float(submerged_by_comp[i]) / volumes[i])),
            has_shape=has_shape[i],
        )
        for i in range(len(names))
    )

    # Marco del mundo: e1 = proa horizontal, e3 = n, e2 = e3 × e1 (babor).
    e1 = np.array(
        [math.cos(theta), -math.sin(theta) * math.sin(phi), -math.sin(theta) * math.cos(phi)]
    )
    e2 = np.cross(n, e1)
    p = cells.points
    world_x, world_y, world_z = p @ e1, p @ e2, p @ n - c
    shaped = np.asarray(has_shape)[cells.owner]
    profile = stern = None
    if shaped.any():
        cell = float(cells.half[shaped].min()) * 2
        profile = _silhouette(world_x[shaped], world_z[shaped], cell)
        stern = _silhouette(-world_y[shaped], world_z[shaped], cell)

    def to_world(a: FloatArray) -> Vec3:
        return (float(a @ e1), float(a @ e2), float(a @ n - c))

    cb_sub = ((w * st.frac) @ p) / st.volume
    cg_world = to_world(np.array(hydro.cg_m))
    return SurfaceResult(
        floats=True,
        reserve_buoyancy_kg=reserve,
        attitude=Attitude(bow_up_rad=theta, heel_starboard_rad=phi),
        submerged_volume_m3=st.volume,
        emerged_volume_fraction=1 - st.volume / total_volume,
        waterplane_area_m2=st.area,
        freeboard_m=float((st.s + cells.half).max()),
        draft_m=float(-(st.s - cells.half).min()),
        cg_depth_m=-cg_world[2],
        trim_stiffness_nm_per_rad=trim_k,
        heel_stiffness_nm_per_rad=heel_k,
        gm_longitudinal_m=gm_l,
        gm_transverse_m=gm_t,
        stable=stable,
        waterplane_normal=(float(n[0]), float(n[1]), float(n[2])),
        waterplane_offset_m=c,
        shaped_volume_fraction=shaped_fraction,
        components=components,
        profile=profile,
        stern=stern,
        cg_world_m=cg_world,
        cb_world_m=to_world(cb_sub),
        iterations=iterations,
        notices=tuple(notices),
    )
