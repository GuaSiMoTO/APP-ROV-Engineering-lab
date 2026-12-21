import type { DisplacementType, Severity, Source } from "../api/client";

export const TYPE_LABEL: Record<DisplacementType, string> = {
  solid: "Sólido",
  watertight: "Estanco",
  flooded: "Inundado",
  foam: "Espuma",
  ballast: "Lastre",
  cable: "Cable",
  trapped_air: "Aire atrapado",
};

export const TYPE_HELP: Record<DisplacementType, string> = {
  solid: "Desplaza su volumen de material",
  watertight: "Desplaza el volumen exterior de la envolvente; la masa incluye su contenido",
  flooded: "Solo cuenta el material; el agua interior no empuja",
  foam: "Volumen exterior de la espuma",
  ballast: "Plomo, acero…",
  cable: "Tramo de cable dentro del sistema",
  trapped_air: "Aire que puede cambiar o desplazarse (genera aviso)",
};

export const SOURCE_LABEL: Record<Source, string> = {
  measured: "Medido",
  cad: "CAD",
  solidworks: "SolidWorks",
  openscad: "OpenSCAD",
  manufacturer: "Fabricante",
  estimated: "Estimado",
};

export const SEVERITY_LABEL: Record<Severity, string> = {
  info: "Info",
  warning: "Aviso",
  critical: "Crítico",
};

export const SEVERITY_COLOR: Record<Severity, string> = {
  info: "blue",
  warning: "orange",
  critical: "red",
};

export const TYPE_ORDER = Object.keys(TYPE_LABEL) as DisplacementType[];
export const SOURCE_ORDER = Object.keys(SOURCE_LABEL) as Source[];
