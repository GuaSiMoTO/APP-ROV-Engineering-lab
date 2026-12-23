// Equilibrio sumergido en el navegador (incremento 13), para mover piezas en el 3D y ver el
// efecto al momento. Son las mismas fórmulas que `physics/hydrostatics.compute` del servidor
// (CG y CB ponderados, punto de aplicación del empuje y las cargas, actitud de equilibrio y
// momentos de cada pieza); lib/statics.test.ts comprueba que dan lo mismo. Al guardar el
// escenario, el servidor lo recalcula todo con el motor.
import type { Configuration, Result } from "../api/client";

export type Vec = [number, number, number];

/** Un componente instalado, con su masa y volumen totales (× cantidad). */
export interface Piece {
  id: number;
  massKg: number;
  volumeM3: number;
  cg: Vec;
  /** CB del componente (el CG si no tiene uno propio). */
  cb: Vec;
}

export interface Load {
  forceN: number;
  point: Vec;
}

export interface Statics {
  totalMassKg: number;
  volumeM3: number;
  buoyancyN: number;
  weightN: number;
  netBuoyancyKg: number;
  cg: Vec;
  cb: Vec;
  bgM: number;
  /** Del CG al punto de aplicación de la resultante hacia arriba (empuje y cargas). */
  offset: Vec | null;
  attitude: { bowUpDeg: number; heelStarboardDeg: number } | null;
  stiffnessNmPerRad: number | null;
  /** Momentos de cabeceo y escora de cada pieza respecto al CG (N·m), como «Qué mueve el trimado». */
  moments: Map<number, { pitch: number; heel: number }>;
}

/** Como `COINCIDENT_CENTRES_M` del motor. */
const COINCIDENT_M = 1e-6;
const DEG = 180 / Math.PI;

const add = (a: Vec, b: Vec): Vec => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
const sub = (a: Vec, b: Vec): Vec => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const norm = (v: Vec) => Math.hypot(v[0], v[1], v[2]);

function weighted(weights: number[], points: Vec[]): Vec {
  let w = 0;
  const s: Vec = [0, 0, 0];
  weights.forEach((wi, i) => {
    const p = points[i]!;
    w += wi;
    s[0] += wi * p[0];
    s[1] += wi * p[1];
    s[2] += wi * p[2];
  });
  return [s[0] / w, s[1] / w, s[2] / w];
}

/** Equilibrio con las piezas desplazadas `shifts` (m, marco del ROV): se mueven su CG y su CB. */
export function statics(
  pieces: Piece[],
  loads: Load[],
  rho: number,
  g: number,
  shifts: ReadonlyMap<number, Vec> = new Map(),
): Statics {
  const moved = pieces.map((p) => {
    const d = shifts.get(p.id);
    return d ? { ...p, cg: add(p.cg, d), cb: add(p.cb, d) } : p;
  });
  const masses = moved.map((p) => p.massKg);
  const volumes = moved.map((p) => p.volumeM3);
  const totalMassKg = masses.reduce((a, b) => a + b, 0);
  const volumeM3 = volumes.reduce((a, b) => a + b, 0);
  const cg = weighted(masses, moved.map((p) => p.cg));
  const cb = weighted(volumes, moved.map((p) => p.cb));
  const buoyancyN = rho * g * volumeM3;
  const weightN = totalMassKg * g;
  const external = loads.reduce((a, l) => a + l.forceN, 0);
  const upward = buoyancyN + external;

  let offset: Vec | null = null;
  let attitude: Statics["attitude"] = null;
  let stiffness: number | null = null;
  if (upward > 0) {
    const p = weighted([buoyancyN, ...loads.map((l) => l.forceN)], [cb, ...loads.map((l) => l.point)]);
    offset = sub(p, cg);
    const length = norm(offset);
    if (length >= COINCIDENT_M && offset[2] > COINCIDENT_M) {
      const [dx, dy, dz] = offset;
      attitude = { bowUpDeg: Math.atan2(dx, Math.hypot(dy, dz)) * DEG, heelStarboardDeg: Math.atan2(dy, dz) * DEG };
      stiffness = upward * length;
    }
  }

  const moments = new Map<number, { pitch: number; heel: number }>();
  for (const p of moved) {
    const up = rho * p.volumeM3 * g;
    const down = p.massKg * g;
    moments.set(p.id, {
      pitch: up * (p.cb[0] - cg[0]) - down * (p.cg[0] - cg[0]),
      heel: up * (p.cb[1] - cg[1]) - down * (p.cg[1] - cg[1]),
    });
  }

  return {
    totalMassKg,
    volumeM3,
    buoyancyN,
    weightN,
    netBuoyancyKg: (buoyancyN - weightN + external) / g,
    cg,
    cb,
    bgM: norm(sub(cb, cg)),
    offset,
    attitude,
    stiffnessNmPerRad: stiffness,
    moments,
  };
}

/** Piezas y cargas de una configuración, con los volúmenes del resultado (a su profundidad). */
export function piecesOf(config: Configuration, result: Result): { pieces: Piece[]; loads: Load[] } {
  const volumeAt = new Map(
    result.contributions
      .filter((c) => c.component_id !== null && c.component_id !== undefined)
      .map((c) => [c.component_id!, c.volume_m3]),
  );
  const pieces = config.components
    .filter((c) => c.installed)
    .map((c) => ({
      id: c.id,
      massKg: c.mass_kg * c.quantity,
      volumeM3: volumeAt.get(c.id) ?? c.volume_m3 * c.quantity,
      cg: c.cg_m as Vec,
      cb: (c.cb_m ?? c.cg_m) as Vec,
    }));
  const loads = config.external_loads.map((l) => ({ forceN: l.force_z_n, point: l.point_m as Vec }));
  return { pieces, loads };
}

// Nivelar con una pieza (incremento 14). Mover la pieza k una distancia s desplaza el punto de
// aplicación del empuje ρ·g·V_k·s/U y el CG m_k·s/M, así que el offset cambia exactamente
// s·(ρ·g·V_k/U − m_k/M): basta resolver una ecuación lineal por eje para anular su parte
// horizontal (dx = 0 deja la proa a 0°; dy = 0, la escora). La Z no cambia el nivel.

/** Qué se nivela: cabeceo y escora (X e Y), solo el cabeceo (X) o solo la escora (Y). */
export type LevelAxes = "both" | "pitch" | "heel";

export type LevelFailure =
  /** La pieza no está entre las instaladas. */
  | "no-piece"
  /** Sin equilibrio estable (CB por debajo del CG): moverla en horizontal no lo arregla. */
  | "unstable"
  /** Su peso y su empuje se compensan: moverla no inclina el ROV. */
  | "neutral";

export interface LevelPlan {
  id: number;
  /** Desplazamiento total de la pieza que nivela (m), sin el límite. */
  needed: Vec;
  /** El que se propone: `needed` recortado a ±maxM en cada eje. */
  shift: Vec;
  limited: boolean;
  /** Cuánto hay que moverla desde donde está ahora (m). */
  delta: Vec;
  after: Statics;
}

/** Cuánto se mueve el offset por cada metro que se mueve la pieza (adimensional). */
function leverOf(piece: Piece, base: Statics, loads: Load[], rho: number, g: number): number {
  const upward = base.buoyancyN + loads.reduce((a, l) => a + l.forceN, 0);
  return (rho * g * piece.volumeM3) / upward - piece.massKg / base.totalMassKg;
}

/** Dónde poner la pieza `id` para dejar el ROV nivelado, partiendo de los movimientos `shifts`. */
export function levelWith(
  pieces: Piece[],
  loads: Load[],
  rho: number,
  g: number,
  shifts: ReadonlyMap<number, Vec>,
  id: number,
  axes: LevelAxes,
  maxM: number,
): LevelPlan | LevelFailure {
  const piece = pieces.find((p) => p.id === id);
  if (!piece) return "no-piece";
  const base = statics(pieces, loads, rho, g, shifts);
  if (!base.offset || !base.attitude) return "unstable";
  const k = leverOf(piece, base, loads, rho, g);
  if (Math.abs(k) < 1e-6) return "neutral";
  const current = shifts.get(id) ?? ([0, 0, 0] as Vec);
  const delta: Vec = [axes === "heel" ? 0 : -base.offset[0] / k, axes === "pitch" ? 0 : -base.offset[1] / k, 0];
  const needed = add(current, delta);
  const clamp = (v: number) => Math.max(-maxM, Math.min(maxM, v));
  const shift: Vec = [clamp(needed[0]), clamp(needed[1]), needed[2]];
  const limited = shift[0] !== needed[0] || shift[1] !== needed[1];
  const next = new Map(shifts);
  next.set(id, shift);
  return { id, needed, shift, limited, delta: sub(shift, current), after: statics(pieces, loads, rho, g, next) };
}

/** Las piezas con las que se nivela moviéndolas menos, de menor a mayor distancia. */
export function levelRanking(
  pieces: Piece[],
  loads: Load[],
  rho: number,
  g: number,
  shifts: ReadonlyMap<number, Vec>,
  axes: LevelAxes,
): { id: number; delta: Vec; distanceM: number }[] {
  const base = statics(pieces, loads, rho, g, shifts);
  if (!base.offset || !base.attitude) return [];
  const [dx, dy] = base.offset;
  const out: { id: number; delta: Vec; distanceM: number }[] = [];
  for (const p of pieces) {
    const k = leverOf(p, base, loads, rho, g);
    if (Math.abs(k) < 1e-6) continue;
    const delta: Vec = [axes === "heel" ? 0 : -dx / k, axes === "pitch" ? 0 : -dy / k, 0];
    out.push({ id: p.id, delta, distanceM: Math.hypot(delta[0], delta[1]) });
  }
  return out.sort((a, b) => a.distanceM - b.distanceM);
}
