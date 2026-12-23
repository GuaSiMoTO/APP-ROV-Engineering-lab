import { describe, expect, it } from "vitest";

import { DEFAULT_SETTINGS, immersionVolume, toEntry } from "./workshop";

describe("medir en taller", () => {
  it("volumen por pesada sumergida", () => {
    // 4326 g en aire y 838 g sumergido en agua dulce: 3,494 L
    expect(immersionVolume(4326, 838, 998.2)).toBeCloseTo(0.0034943, 6);
    // Si flota, la masa aparente es negativa
    expect(immersionVolume(600, -1600, 998.2)).toBeCloseTo(0.0022040, 6);
  });

  it("de lo tecleado a la medida, con la precisión de la báscula", () => {
    const e = toEntry(7, { massG: 4326, note: "con tornillos" }, { ...DEFAULT_SETTINGS, resolutionG: 2 });
    expect(e).toMatchObject({ component_id: 7, mass_kg: 4.326, mass_sigma_kg: 0.002 });
    expect(e?.note).toBe("báscula ±2 g; con tornillos");
    expect(e?.volume_m3).toBeUndefined();
  });

  it("la pesada sumergida usa la masa en aire tecleada si no hay otra", () => {
    const e = toEntry(1, { massG: 4326, volumeMode: "immersion", waterG: 838 }, DEFAULT_SETTINGS);
    expect(e?.volume_m3).toBeCloseTo(0.0034943, 6);
    expect(e?.volume_sigma_m3).toBeCloseTo((Math.SQRT2 * 0.001) / 998.2, 9);
    expect(e?.note).toContain("pesada sumergida");
  });

  it("la posición necesita las tres coordenadas, y sin nada no hay medida", () => {
    expect(toEntry(1, { x: 10, y: 0 }, DEFAULT_SETTINGS)).toBeNull();
    const e = toEntry(1, { x: 10, y: 0, z: -50 }, DEFAULT_SETTINGS);
    expect(e?.cg_m).toEqual([0.01, 0, -0.05]);
    expect(e?.position_sigma_m).toBe(0.005);
    expect(toEntry(1, {}, DEFAULT_SETTINGS)).toBeNull();
    expect(toEntry(1, { volumeMode: "direct", volumeMl: 0 }, DEFAULT_SETTINGS)).toBeNull();
  });
});
