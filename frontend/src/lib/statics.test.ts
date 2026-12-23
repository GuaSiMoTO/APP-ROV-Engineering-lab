import { describe, expect, it } from "vitest";

import { statics, type Load, type Piece } from "./statics";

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
