// Recorrido principal de la aplicación, como lo haría una persona, sobre una base de datos
// vacía: alta del administrador, ROV, importación del CSV del 10inchRov, edición de una celda,
// derivar y comparar, solver, informe reproducible, ensayo y biblioteca. El visor 3D va en
// visor-3d.spec.ts, que se ejecuta después sobre los mismos datos.
// Las pruebas van en orden y comparten la misma sesión del navegador.
import { expect, test, type Page } from "@playwright/test";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const CSV = resolve(here, "..", "..", "data", "10inchRov", "10inchRov_componentes_provisional.csv");

test.describe.configure({ mode: "serial" });

let page: Page;
let configUrl = "";
const errors: string[] = [];

/** Valor de la flotabilidad neta que muestra el panel de resultados, en kg. */
async function netBuoyancy(): Promise<number> {
  const card = page.locator(".mantine-Card-root", { hasText: "Flotabilidad neta" }).first();
  const text = await card.locator("h2").first().innerText();
  return Number(text.replace(/[^\d,+−-]/g, "").replace("−", "-").replace(",", "."));
}

test.beforeAll(async ({ browser }) => {
  page = await browser.newPage();
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
  page.on("console", (m) => {
    // Los 401 del arranque (aún sin sesión) son esperados.
    if (m.type() === "error" && !m.text().includes("401")) errors.push(m.text());
  });
});

test.afterAll(async () => {
  await page.close();
});

test("primer arranque: alta del administrador", async () => {
  await page.goto("/");
  await expect(page.getByText("Primer arranque")).toBeVisible();
  await page.getByLabel("Usuario").fill("admin");
  await page.getByLabel("Nombre visible").fill("Administración");
  await page.getByLabel("Contraseña", { exact: true }).fill("contraseña-de-prueba");
  await page.getByLabel("Repite la contraseña").fill("contraseña-de-prueba");
  await page.getByRole("button", { name: "Crear administrador y entrar" }).click();
  await expect(page.getByRole("button", { name: "Nuevo ROV" })).toBeVisible();
});

test("nuevo ROV con su configuración «Base»", async () => {
  await page.getByRole("button", { name: "Nuevo ROV" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Código").fill("10inchRov");
  await dialog.getByLabel("Nombre").fill("ROV de 10 pulgadas");
  await dialog.getByRole("button", { name: "Crear" }).click();
  await page.waitForURL(/\/configurations\/\d+$/);
  configUrl = new URL(page.url()).pathname;
  await expect(page.getByRole("heading", { name: /Base/ }).first()).toBeVisible();
});

test("importar el CSV del 10inchRov y ver el resultado", async () => {
  await page.getByRole("button", { name: "Importar", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.locator('input[type="file"]').setInputFiles(CSV);
  await expect(dialog.getByRole("cell", { name: "Bateria _Simu" }).first()).toBeVisible();
  await dialog.getByRole("button", { name: "Importar", exact: true }).click();
  await expect(page.getByText(/Importados \d+ componentes/)).toBeVisible();

  // Sin agua elegida no se calcula: se elige como lo haría una persona (y queda recordada).
  await expect(page.getByText("Elige el agua (arriba) para calcular")).toBeVisible();
  await page.getByPlaceholder("Elige el agua").click();
  await page.getByRole("option", { name: "Agua dulce (20 °C)" }).click();
  await expect(page.getByText("Flotabilidad neta").first()).toBeVisible();
  // El 10inchRov provisional flota algo más de un kilo y queda con la popa caída.
  const net = await netBuoyancy();
  expect(net).toBeGreaterThan(0.5);
  expect(net).toBeLessThan(3);
  await expect(page.getByText(/Proa ARRIBA/).first()).toBeVisible();
});

test("editar la masa de un componente recalcula el resultado", async () => {
  const before = await netBuoyancy();
  // La tabla solo dibuja las filas visibles: la carcasa POD está entre las primeras.
  const nameRow = page.locator("[row-id]", { hasText: "POD_PMMA_Assem" }).first();
  await expect(nameRow).toBeVisible();
  const rowId = await nameRow.getAttribute("row-id");
  // La masa en kg es la sexta columna (instalado, nombre, grupo, tipo, cantidad, masa).
  const mass = page.locator(`[row-id="${rowId}"] [aria-colindex="6"]`).first();
  await expect(mass).toHaveText("3,407");
  await mass.dblclick();
  await page.keyboard.press("ControlOrMeta+a");
  await page.keyboard.type("3907 g");
  await page.keyboard.press("Enter");
  await expect(mass).toHaveText("3,907");
  // 0,5 kg más en la carcasa: medio kilo menos de flotabilidad.
  await expect.poll(netBuoyancy).toBeCloseTo(before - 0.5, 2);
});

test("crear una versión, cambiarla y compararla con la de origen", async () => {
  await page.getByRole("button", { name: "Crear versión a partir de esta" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("textbox").first().fill("Sin la luz 1");
  await dialog.getByRole("button", { name: "Crear" }).click();
  await page.waitForURL((u) => /\/configurations\/\d+$/.test(u.pathname) && u.pathname !== configUrl);
  const originId = configUrl.split("/").pop();
  const childId = new URL(page.url()).pathname.split("/").pop();
  await page.goto(`/comparar?ids=${originId},${childId}`);
  await expect(page.getByText("Flotabilidad neta [kg]")).toBeVisible();
});

test("solver: un punto de montaje y propuestas de lastre", async () => {
  await page.goto(configUrl);
  await page.getByRole("link", { name: "Solver" }).click();
  const points = page.locator(".mantine-Card-root", { hasText: "Puntos de montaje" });
  await points.getByRole("button", { name: "Añadir punto" }).click();
  const nums = points.locator("tbody tr").last().locator("input.mantine-NumberInput-input");
  await nums.nth(0).fill("380");
  await nums.nth(1).fill("0");
  await nums.nth(2).fill("-100");
  await page.getByRole("button", { name: "Buscar alternativas" }).click();
  await expect(page.getByText("Propuesta 1")).toBeVisible();
});

test("informe de la configuración que se reproduce", async () => {
  await page.goto(configUrl);
  await page.getByRole("button", { name: "Informe", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("Se congelará la configuración")).toBeVisible();
  await dialog.getByRole("button", { name: "Generar" }).click();
  // Generar el informe incluye el Monte Carlo: puede tardar.
  await expect(page.getByText("Hipótesis del cálculo")).toBeVisible({ timeout: 90_000 });
  await page.getByRole("button", { name: "Comprobar que se reproduce" }).click();
  await expect(page.getByText(/da exactamente los mismos números/)).toBeVisible({ timeout: 90_000 });
});

test("ensayo con una pesada en aire y su análisis", async () => {
  await page.goto(configUrl);
  await page.getByRole("button", { name: "Registrar ensayo" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Nombre").fill("Tanque del taller");
  await dialog.getByRole("button", { name: "Crear ensayo" }).click();
  await expect(page.getByText("Configuración ensayada")).toBeVisible();
  await page.getByRole("button", { name: "Añadir medición" }).click();
  await page.getByRole("menuitem", { name: /Pesada en aire/ }).click();
  const weighing = page.getByRole("dialog");
  await weighing.getByLabel("Masa [kg]").fill("16,9");
  await weighing.getByRole("button", { name: "Guardar" }).click();
  await expect(weighing).toBeHidden();
  await expect(page.getByText("Modelo frente a medido")).toBeVisible();
  const row = page.getByRole("row", { name: /Masa \[kg\]/ });
  await expect(row).toContainText("16,900");
  await expect(page.getByText(/El modelo coincide con el ensayo/)).toBeVisible();
});

test("biblioteca: materiales iniciales", async () => {
  await page.getByRole("link", { name: "Biblioteca" }).click();
  await expect(page.getByText("R-3318").first()).toBeVisible();
  await expect(page.getByText("PLA").first()).toBeVisible();
});

test("sin errores en la consola del navegador", () => {
  expect(errors).toEqual([]);
});
