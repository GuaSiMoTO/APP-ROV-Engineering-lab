import { describe, expect, it } from "vitest";

import { levelRanking, levelWith, statics, type LevelPlan, type Load, type Piece } from "./statics";

// Valores de referencia calculados con el motor del servidor (physics/hydrostatics.compute)
// para esta misma configuración: casco estanco con CB propio, batería, dos espumas (cantidad 2),
// una luz sin instalar (no entra) y el tether como carga externa, en agua de 1025 kg/m³.
const PIECES: Piece[] = [
  { id: 1, massKg: 6.0, volumeM3: 0.0055, cg: [0.02, 0, -0.03], cb: [0.03, 0, 0.01] },
  { id: 2, massKg: 2.5, volumeM3: 0.0012, cg: [-0.15, 0.01, -0.12], cb: [-0.15, 0.01, -0.12] },
  { id: 3, massKg: 0.6, volumeM3: 0.002, cg: [0.1, -0.02, 0.15], cb: [0.1, -0.02, 0.15] },
];
const LOADS: Load[] = [{ forceN: -1.5, point: [-0.25, 0, 0.05] }];
const G = 9.80665;

describe("equilibrio en el navegador", () => {
  it("da lo mismo que el motor", () => {
    const s = statics(PIECES, LOADS, 1025, G);
    expect(s.totalMassKg).toBeCloseTo(9.1, 12);
    expect(s.netBuoyancyKg).toBeCloseTo(-0.33545743194668826, 12);
    expect(s.cg[0]).toBeCloseTo(-0.02142857142857143, 12);
    expect(s.cb[2]).toBeCloseTo(0.02425287356321839, 12);
    expect(s.bgM).toBeCloseTo(0.07967456070344019, 12);
    expect(s.attitude!.bowUpDeg).toBeCloseTo(35.363502750499045, 9);
    expect(s.attitude!.heelStarboardDeg).toBeCloseTo(-4.0357172041320135, 9);
    expect(s.stiffnessNmPerRad).toBeCloseTo(7.043292675329171, 9);
    expect(s.moments.get(2)!.pitch).toBeCloseTo(1.601286, 6);
    expect(s.moments.get(3)!.heel).toBeCloseTo(-0.304707, 6);
  });

  it("mover la batería 100 mm a proa mueve su CG y su CB", () => {
    const s = statics(PIECES, LOADS, 1025, G, new Map([[2, [0.1, 0, 0]]]));
    expect(s.cg[0]).toBeCloseTo(0.006043956043956047, 12);
    expect(s.cb[0]).toBeCloseTo(0.03505747126436782, 12);
    expect(s.attitude!.bowUpDeg).toBeCloseTo(26.95815684791036, 9);
    expect(s.attitude!.heelStarboardDeg).toBeCloseTo(-4.0357172041320135, 9);
    expect(s.netBuoyancyKg).toBeCloseTo(-0.33545743194668826, 12); // mover no cambia la neta
    expect(s.moments.get(2)!.pitch).toBeCloseTo(0.697996, 6);
  });

  it("sin equilibrio estable no hay actitud", () => {
    // Todo el peso arriba: el CB queda por debajo del CG.
    const top: Piece[] = [
      { id: 1, massKg: 5, volumeM3: 0.001, cg: [0, 0, 0.2], cb: [0, 0, 0.2] },
      { id: 2, massKg: 0.1, volumeM3: 0.006, cg: [0, 0, -0.1], cb: [0, 0, -0.1] },
    ];
    const s = statics(top, [], 1000, G);
    expect(s.attitude).toBeNull();
    expect(s.stiffnessNmPerRad).toBeNull();
  });
});

describe("nivelar con una pieza", () => {
  const plan = (id: number, axes: "both" | "pitch" | "heel", maxM = 1, shifts = new Map<number, [number, number, number]>()) =>
    levelWith(PIECES, LOADS, 1025, G, shifts, id, axes, maxM);

  it("mover la batería la deja a 0° de cabeceo y de escora, sin cambiar la neta", () => {
    const p = plan(2, "both") as LevelPlan;
    expect(p.limited).toBe(false);
    expect(p.after.attitude!.bowUpDeg).toBeCloseTo(0, 9);
    expect(p.after.attitude!.heelStarboardDeg).toBeCloseTo(0, 9);
    expect(p.after.netBuoyancyKg).toBeCloseTo(-0.33545743194668826, 12);
    expect(p.shift[2]).toBe(0);
    // La batería pesa más de lo que flota: para bajar la proa (35° → 0°) va a proa.
    expect(p.shift[0]).toBeGreaterThan(0);
  });

  it("solo el cabeceo deja la escora como estaba, y parte de lo ya movido", () => {
    const moved = new Map<number, [number, number, number]>([[2, [0.1, 0, 0.02]]]);
    const p = plan(2, "pitch", 1, moved) as LevelPlan;
    expect(p.after.attitude!.bowUpDeg).toBeCloseTo(0, 9);
    expect(p.shift[1]).toBe(0);
    expect(p.shift[2]).toBe(0.02);
    expect(p.delta[0]).toBeCloseTo(p.shift[0] - 0.1, 12);
    const heelBefore = statics(PIECES, LOADS, 1025, G, moved).attitude!.heelStarboardDeg;
    // La escora es atan2(dy, dz): no depende de dx.
    expect(p.after.attitude!.heelStarboardDeg).toBeCloseTo(heelBefore, 9);
  });

  it("con un límite corto no llega y lo dice", () => {
    const p = plan(2, "both", 0.01) as LevelPlan;
    expect(p.limited).toBe(true);
    expect(Math.abs(p.shift[0])).toBeCloseTo(0.01, 12);
    expect(Math.abs(p.needed[0])).toBeGreaterThan(0.01);
    expect(p.after.attitude!.bowUpDeg).toBeGreaterThan(1);
  });

  it("una pieza que ni flota ni pesa respecto al conjunto no sirve", () => {
    const s = statics(PIECES, LOADS, 1025, G);
    const upward = s.buoyancyN + LOADS[0]!.forceN;
    // Volumen elegido para que ρ·g·V/U = m/M: moverla desplaza igual el CG y el empuje.
    const massKg = 0.5;
    const volumeM3 = ((massKg / (s.totalMassKg + massKg)) * upward) / (1025 * G);
    const neutral: Piece = { id: 9, massKg, volumeM3, cg: [0, 0, 0], cb: [0, 0, 0] };
    const pieces = [...PIECES, neutral];
    // El empuje total incluye el de la pieza: se ajusta por punto fijo.
    let v = volumeM3;
    for (let i = 0; i < 50; i++) {
      const t = statics([...PIECES, { ...neutral, volumeM3: v }], LOADS, 1025, G);
      v = ((massKg / t.totalMassKg) * (t.buoyancyN + LOADS[0]!.forceN)) / (1025 * G);
    }
    pieces[3] = { ...neutral, volumeM3: v };
    expect(levelWith(pieces, LOADS, 1025, G, new Map(), 9, "both", 1)).toBe("neutral");
    expect(levelWith(pieces, LOADS, 1025, G, new Map(), 42, "both", 1)).toBe("no-piece");
  });

  it("la lista empieza por la pieza que hay que mover menos", () => {
    const r = levelRanking(PIECES, LOADS, 1025, G, new Map(), "both");
    expect(r.map((x) => x.id)).toHaveLength(3);
    for (let i = 1; i < r.length; i++) expect(r[i]!.distanceM).toBeGreaterThanOrEqual(r[i - 1]!.distanceM);
    const best = plan(r[0]!.id, "both") as LevelPlan;
    expect(Math.hypot(best.delta[0], best.delta[1])).toBeCloseTo(r[0]!.distanceM, 12);
  });
});
