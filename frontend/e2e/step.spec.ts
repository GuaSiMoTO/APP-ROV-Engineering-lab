// Importar un STEP desde la web (incremento 11) con el STEP sintético de las pruebas del
// backend (backend/tests/step_sample.py: carcasa con la batería dentro, dos motores, espuma y
// bastidor). Se genera al vuelo con OpenCascade; sin el extra «cad» la prueba se omite.
import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const backend = resolve(here, "..", "..", "backend");
const python = join(backend, ".venv", "Scripts", "python.exe");

function makeStep(folder: string): string | null {
  const path = join(folder, "TestRov.step");
  try {
    execFileSync(python, ["-c", `from step_sample import write_test_step as w; w(__import__("pathlib").Path(r"${path}"))`], {
      env: { ...process.env, PYTHONPATH: join(backend, "tests") },
      stdio: "ignore",
    });
  } catch {
    return null;
  }
  return existsSync(path) ? path : null;
}

const RULES = [
  "patron;tipo;volumen;masa [kg];densidad [kg/m3];fuente_masa",
  "# Reglas del ROV de prueba",
  "Carcasa;estanco;envolvente;;1190;fabricante",
  "Bateria;estanco;;2,5;;medido",
  "Motor;inundado;;0,47;;medido",
  "Espuma;espuma;;;288;fabricante",
  "Bastidor;solido;;;1240;estimado",
].join("\n");

test("STEP desde la web: subir, reglas, generar y crear la configuración", async ({ page }) => {
  const folder = mkdtempSync(join(tmpdir(), "rovlab-e2e-step-"));
  const step = makeStep(folder);
  test.skip(step === null, "Sin OpenCascade (extra «cad») no se puede generar el STEP de prueba");
  const rules = join(folder, "reglas.csv");
  writeFileSync(rules, RULES, "utf-8");
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
  page.on("console", (m) => {
    if (m.type() === "error" && !m.text().includes("401")) errors.push(m.text());
  });

  await page.goto("/");
  await page.getByLabel("Usuario").fill("admin");
  await page.getByLabel("Contraseña").fill("contraseña-de-prueba");
  await page.getByRole("button", { name: "Entrar" }).click();
  await page.getByRole("button", { name: "Nuevo ROV" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Código").fill("TestRov");
  await dialog.getByLabel("Nombre").fill("ROV del STEP sintético");
  await dialog.getByRole("button", { name: "Crear" }).click();
  await page.waitForURL(/\/configurations\/\d+$/);
  await page.getByRole("link", { name: "TestRov" }).click();

  const upload = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "Subir STEP" }).click();
  await (await upload).setFiles(step!);
  await page.waitForURL(/\/step\/\d+$/);
  // Se lee en segundo plano; después aparecen los ejes y las reglas.
  await expect(page.getByText("Ejes y origen")).toBeVisible({ timeout: 90_000 });
  await expect(page.getByText("6 componentes")).toBeVisible();
  await expect(page.getByText("sin regla").first()).toBeVisible();

  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "Cargar CSV de reglas" }).click();
  await (await chooser).setFiles(rules);
  await page.getByRole("dialog").getByRole("button", { name: "Cargar" }).click();
  const axes: [string, string][] = [
    ["X proa (adelante)", "+Z del CAD"],
    ["Y babor (izquierda)", "+X del CAD"],
    ["Z arriba", "+Y del CAD"],
  ];
  for (const [label, option] of axes) {
    await page.getByRole("combobox", { name: label }).click();
    await page.getByRole("option", { name: option, exact: true }).click();
  }
  await expect(page.getByText("listo para generar")).toBeVisible();
  await expect(page.getByText("fila 2: Carcasa")).toBeVisible();

  await page.getByRole("button", { name: "Generar componentes y formas" }).click();
  await expect(page.getByText("al día")).toBeVisible({ timeout: 90_000 });
  await expect(page.getByText(/^6 \(/).or(page.getByText("6", { exact: true })).first()).toBeVisible();

  await page.getByRole("button", { name: "Crear configuración" }).click();
  await page.waitForURL(/\/configurations\/\d+$/);
  await expect(page.getByText("6 componentes")).toBeVisible();
  expect(errors).toEqual([]);
});
