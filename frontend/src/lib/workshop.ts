// Funciones puras de «Medir en taller» (incremento 12): de lo tecleado a la medida de la API.
import type { PlanStep, WorkshopEntry } from "../api/client";
import { fmt } from "./units";

export type Variable = PlanStep["variable"];

/** Lo tecleado para un componente. Masas en g, volumen en mL, posición en mm. */
export interface Draft {
  massG?: number | null;
  volumeMode?: "direct" | "immersion";
  volumeMl?: number | null;
  airG?: number | null;
  waterG?: number | null;
  x?: number | null;
  y?: number | null;
  z?: number | null;
  note?: string;
  show?: Variable[];
}

export interface WorkshopSettings {
  /** Precisión de la báscula (±), en g: es la σ de cada pesada. */
  resolutionG: number;
  /** Densidad del agua del cubo para la pesada sumergida. */
  bucketRho: number;
  /** Precisión con que se mide la posición, en mm. */
  positionMm: number;
}

export const DEFAULT_SETTINGS: WorkshopSettings = { resolutionG: 1, bucketRho: 998.2, positionMm: 5 };

export const VARIABLE_VERB: Record<Variable, string> = {
  mass: "Pesar en aire",
  volume: "Medir el volumen",
  position: "Medir la posición del CG",
};

export const VARIABLE_NOUN: Record<Variable, string> = { mass: "masa", volume: "volumen", position: "posición" };

export const isNum = (v: number | null | undefined): v is number => typeof v === "number" && Number.isFinite(v);

/** Volumen por inmersión: (masa en aire − masa aparente sumergido) / ρ, en m³. */
export function immersionVolume(airG: number, waterG: number, rho: number): number {
  return (airG - waterG) / 1000 / rho;
}

/** La medida para la API, o null si no hay nada que guardar. */
export function toEntry(id: number, d: Draft, s: WorkshopSettings): WorkshopEntry | null {
  const e: WorkshopEntry = { component_id: id, note: "" };
  const how: string[] = [];
  if (isNum(d.massG) && d.massG > 0) {
    e.mass_kg = d.massG / 1000;
    e.mass_sigma_kg = s.resolutionG / 1000;
    how.push(`báscula ±${fmt(s.resolutionG, s.resolutionG < 1 ? 1 : 0)} g`);
  }
  if (d.volumeMode === "immersion") {
    const air = isNum(d.airG) ? d.airG : d.massG;
    if (isNum(air) && isNum(d.waterG)) {
      const v = immersionVolume(air, d.waterG, s.bucketRho);
      if (v > 0) {
        e.volume_m3 = v;
        e.volume_sigma_m3 = (Math.SQRT2 * s.resolutionG) / 1000 / s.bucketRho;
        how.push(
          `pesada sumergida: ${fmt(air, 1)} g en aire y ${fmt(d.waterG, 1)} g sumergido, agua de ${fmt(s.bucketRho, 1)} kg/m³`,
        );
      }
    }
  } else if (isNum(d.volumeMl) && d.volumeMl > 0) {
    e.volume_m3 = d.volumeMl / 1e6;
  }
  if (isNum(d.x) && isNum(d.y) && isNum(d.z)) {
    e.cg_m = [d.x / 1000, d.y / 1000, d.z / 1000];
    e.position_sigma_m = s.positionMm / 1000;
  }
  if (e.mass_kg === undefined && e.volume_m3 === undefined && e.cg_m === undefined) return null;
  const note = [...how, d.note?.trim() ?? ""].filter(Boolean).join("; ");
  if (note) e.note = note.slice(0, 500);
  return e;
}

