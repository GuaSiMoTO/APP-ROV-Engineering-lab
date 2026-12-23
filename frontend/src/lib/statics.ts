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
