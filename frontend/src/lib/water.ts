import { useLocalStorage } from "@mantine/hooks";

import type { EnvironmentPreset, WaterChoice } from "../api/client";
import { fmt } from "./units";

/** Agua elegida para calcular; se recuerda entre sesiones en este navegador. */
export function useWater(): [WaterChoice | null, (w: WaterChoice) => void] {
  const [water, setWater] = useLocalStorage<WaterChoice | null>({
    key: "rovlab.water",
    defaultValue: null,
  });
  return [water, setWater];
}

/** Profundidad de cálculo en m (0 = sin compresión). Se recuerda en este navegador. */
export function useDepth(): [number, (v: number) => void] {
  const [value, setValue] = useLocalStorage<number>({ key: "rovlab.depthM", defaultValue: 0 });
  return [value, setValue];
}

export function useBgMin(): [number | null, (v: number | null) => void] {
  const [value, setValue] = useLocalStorage<number | null>({
    key: "rovlab.bgMinMm",
    defaultValue: null,
  });
  return [value, setValue];
}

/** «Agua dulce (20 °C) (ρ = 998,2 kg/m³)» o «agua de ρ = 1001,5 kg/m³». */
export function waterName(water: WaterChoice, environments: EnvironmentPreset[]): string {
  if ("environmentId" in water) {
    const e = environments.find((x) => x.id === water.environmentId);
    if (e) return `${e.name} (ρ = ${fmt(e.water_density_kg_m3, 1)} kg/m³)`;
    return "el agua elegida";
  }
  return `agua de ρ = ${fmt(water.rho, 1)} kg/m³`;
}
