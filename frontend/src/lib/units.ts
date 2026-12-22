// Unidades de la interfaz. La API trabaja en SI (kg, m³, m); aquí se convierte para
// mostrar y se interpreta lo que escribe el usuario: «250 g», «1,2 L», «340 mm».

export type Quantity = "mass" | "volume" | "length" | "force" | "density";

const FACTORS: Record<Quantity, Record<string, number>> = {
  mass: { mg: 1e-6, g: 1e-3, kg: 1 },
  volume: {
    mm3: 1e-9,
    "mm³": 1e-9,
    ml: 1e-6,
    cm3: 1e-6,
    "cm³": 1e-6,
    cc: 1e-6,
    l: 1e-3,
    dm3: 1e-3,
    "dm³": 1e-3,
    m3: 1,
    "m³": 1,
  },
  length: { mm: 1e-3, cm: 1e-2, m: 1 },
  force: { n: 1, kn: 1e3, kgf: 9.80665 },
  density: { "kg/m3": 1, "kg/m³": 1, "g/cm3": 1000, "g/cm³": 1000, "g/ml": 1000, "kg/l": 1000 },
};

/** Unidad en la que se muestra cada magnitud. */
export const DISPLAY_UNIT: Record<Quantity, string> = {
  mass: "kg",
  volume: "L",
  length: "mm",
  force: "N",
  density: "kg/m³",
};

export class ParseError extends Error {}

/** «1,5» o «1.5» → 1.5. Rechaza separadores de miles ambiguos como «1.234,5». */
export function parseNumber(text: string): number {
  const t = text.trim().replace(/\s+/g, "");
  if (t === "") throw new ParseError("Valor vacío");
  if (t.includes(",") && t.includes(".")) {
    throw new ParseError(`«${text}»: usa coma o punto decimal, no los dos`);
  }
  const normalised = t.replace(",", ".");
  if (!/^[-+]?(\d+\.?\d*|\.\d+)(e[-+]?\d+)?$/i.test(normalised)) {
    throw new ParseError(`«${text}» no es un número`);
  }
  return Number(normalised);
}

/**
 * Interpreta un valor con unidad opcional y lo devuelve en SI.
 * Sin unidad se usa la de visualización (DISPLAY_UNIT).
 */
export function parseQuantity(text: string, quantity: Quantity): number {
  const match = /^\s*([-+]?[\d.,]+(?:e[-+]?\d+)?)\s*([^\d\s].*)?$/i.exec(text);
  if (!match) throw new ParseError(`«${text}» no es un número`);
  const value = parseNumber(match[1] ?? "");
  const unitText = (match[2] ?? DISPLAY_UNIT[quantity]).trim().toLowerCase().replace(/\s+/g, "");
  const factor = FACTORS[quantity][unitText];
  if (factor === undefined) {
    const valid = Object.keys(FACTORS[quantity]).join(", ");
    throw new ParseError(`Unidad «${match[2]}» no válida aquí (${valid})`);
  }
  return value * factor;
}

/** SI → unidad de visualización. */
export function toDisplay(valueSi: number, quantity: Quantity): number {
  const unit = DISPLAY_UNIT[quantity].toLowerCase();
  return valueSi / (FACTORS[quantity][unit] ?? 1);
}

const formatters = new Map<string, Intl.NumberFormat>();

/** Número en formato español (coma decimal). */
export function fmt(
  value: number | null | undefined,
  decimals = 2,
  opts: { sign?: boolean } = {},
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  const key = `${decimals}|${opts.sign ? 1 : 0}`;
  let f = formatters.get(key);
  if (!f) {
    f = new Intl.NumberFormat("es-ES", {
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals,
      signDisplay: opts.sign ? "exceptZero" : "auto",
      useGrouping: false,
    });
    formatters.set(key, f);
  }
  const rounded = Math.abs(value) < 0.5 * 10 ** -decimals ? 0 : value;
  return f.format(rounded);
}

/** Valor en SI mostrado en la unidad de visualización. */
export function fmtQ(
  valueSi: number | null | undefined,
  quantity: Quantity,
  decimals: number,
  opts: { sign?: boolean } = {},
): string {
  if (valueSi === null || valueSi === undefined) return "—";
  return fmt(toDisplay(valueSi, quantity), decimals, opts);
}

/** «0,25» o «0.25» → 0.25; null si está vacío; NaN si todavía no es un número («-», «5,»…). */
export function parseTyped(v: string | number): number | null {
  if (typeof v === "number") return v;
  const t = v.trim();
  if (t === "") return null;
  if (!/^[-+]?\d*[.,]?\d*$/.test(t) || /^[-+]?[.,]?$/.test(t)) return Number.NaN;
  return Number(t.replace(",", "."));
}
