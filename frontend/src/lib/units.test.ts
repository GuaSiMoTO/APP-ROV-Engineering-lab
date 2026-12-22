import { describe, expect, it } from "vitest";

import { fmt, ParseError, parseNumber, parseQuantity, parseTyped, toDisplay } from "./units";

describe("parseNumber", () => {
  it.each([
    ["1,5", 1.5],
    ["1.5", 1.5],
    [" -3 ", -3],
    [",5", 0.5],
    ["2e-3", 0.002],
  ])("«%s» → %d", (text, expected) => {
    expect(parseNumber(text)).toBeCloseTo(expected);
  });

  it.each(["", "1.234,5", "abc", "1,2,3"])("rechaza «%s»", (text) => {
    expect(() => parseNumber(text)).toThrow(ParseError);
  });
});

describe("parseQuantity", () => {
  it("usa la unidad de visualización si no se indica", () => {
    expect(parseQuantity("340", "length")).toBeCloseTo(0.34);
    expect(parseQuantity("1,2", "volume")).toBeCloseTo(0.0012);
    expect(parseQuantity("2,5", "mass")).toBeCloseTo(2.5);
  });

  it("convierte la unidad escrita", () => {
    expect(parseQuantity("250 g", "mass")).toBeCloseTo(0.25);
    expect(parseQuantity("250g", "mass")).toBeCloseTo(0.25);
    expect(parseQuantity("1,2 L", "volume")).toBeCloseTo(0.0012);
    expect(parseQuantity("173 cm³", "volume")).toBeCloseTo(173e-6);
    expect(parseQuantity("0,3 m", "length")).toBeCloseTo(0.3);
    expect(parseQuantity("-72 mm", "length")).toBeCloseTo(-0.072);
  });

  it("rechaza unidades de otra magnitud", () => {
    expect(() => parseQuantity("3 mm", "mass")).toThrow(/Unidad/);
  });
});

describe("formato", () => {
  it("usa coma decimal y signo opcional", () => {
    expect(fmt(1.23456, 2)).toBe("1,23");
    expect(fmt(0.581, 3, { sign: true })).toBe("+0,581");
    expect(fmt(-0.0001, 2, { sign: true })).toBe("0,00");
    expect(fmt(null)).toBe("—");
    expect(fmt(12345.6, 1)).toBe("12345,6");
  });

  it("convierte de SI a la unidad mostrada", () => {
    expect(toDisplay(0.0012, "volume")).toBeCloseTo(1.2);
    expect(toDisplay(0.34, "length")).toBeCloseTo(340);
  });
});

describe("parseTyped (lo que entrega NumberInput mientras se escribe)", () => {
  it.each([
    [5, 5],
    ["0,25", 0.25],
    ["5,0", 5],
    ["-0,1", -0.1],
  ])("«%s» → %d", (text, expected) => {
    expect(parseTyped(text)).toBeCloseTo(expected);
  });
  it("vacío es null", () => {
    expect(parseTyped("")).toBeNull();
  });
  it.each(["-", ",", "5,", "abc"])("«%s» todavía no es un número", (text) => {
    const n = parseTyped(text);
    if (text === "5,") expect(n).toBe(5); // «5,» ya vale 5; la coma se conserva en el texto
    else expect(Number.isNaN(n)).toBe(true);
  });
});
