import { useLocalStorage } from "@mantine/hooks";

import type { WaterChoice } from "../api/client";

/** Agua elegida para calcular; se recuerda entre sesiones en este navegador. */
export function useWater(): [WaterChoice | null, (w: WaterChoice) => void] {
  const [water, setWater] = useLocalStorage<WaterChoice | null>({
    key: "rovlab.water",
    defaultValue: null,
  });
  return [water, setWater];
}

export function useBgMin(): [number | null, (v: number | null) => void] {
  const [value, setValue] = useLocalStorage<number | null>({
    key: "rovlab.bgMinMm",
    defaultValue: null,
  });
  return [value, setValue];
}
