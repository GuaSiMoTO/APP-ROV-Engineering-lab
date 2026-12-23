// Comparar ROV (incremento 16), sobre los datos de las pruebas anteriores: el 10inchRov con sus
// versiones y un ROV vacío que se crea aquí.
import { expect, test } from "@playwright/test";

test("comparar ROV: estado, qué falta y elegir la configuración", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
  page.on("console", (m) => {
    if (m.type() === "error" && !m.text().includes("401")) errors.push(m.text());
  });
  await page.addInitScript(() => localStorage.setItem("rovlab.water", JSON.stringify({ environmentId: 1 })));
  await page.goto("/");
  await page.getByLabel("Usuario").fill("admin");
  await page.getByLabel("Contraseña").fill("contraseña-de-prueba");
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(page.getByRole("button", { name: "Nuevo ROV" })).toBeVisible();
  const created = await page.request.post("/api/v1/rovs", { data: { code: "VACIO", name: "Sin componentes" } });
  expect(created.status()).toBe(201);
  await page.reload();

  await page.getByRole("link", { name: "Comparar ROV" }).click();
  await expect(page).toHaveURL(/\/comparar-rov$/);
  const ten = page.locator(".fleet-row", { hasText: "10inchRov" });
  const empty = page.locator(".fleet-row", { hasText: "VACIO" });
  // El 10inchRov va primero (hay que corregirlo) y el vacío, después.
  await expect(page.locator(".fleet-row").first()).toContainText("10inchRov");
  await expect(ten.getByText("Corregir")).toBeVisible();
  // Con la última modificada (el escenario con la batería 40 mm a proa) cae la proa.
  await expect(ten.getByText(/(Popa|Proa) caída [\d,]+° \(tolerancia 1,0°\)/)).toBeVisible();
  await expect(ten.getByRole("link", { name: "→ solver" }).first()).toHaveAttribute("href", /\/configurations\/\d+\/solver$/);
  await expect(empty.getByText("Sin datos")).toBeVisible();
  await expect(empty.getByText(/Sin componentes: importa/)).toBeVisible();

  // Elegir «Base» (con el POD a 3907 g: +0,081 kg y 14,2° de popa caída) en lugar de la última.
  await ten.getByRole("combobox", { name: "Configuración de 10inchRov" }).click();
  await page.getByRole("option", { name: /^Base( 🔒)?$/ }).click();
  await expect(ten.getByText("Usar la última modificada")).toBeVisible();
  await expect(ten.getByText("+0,081 kg")).toBeVisible();
  await expect(ten.getByText(/^\+14,2° ±/)).toBeVisible();
  await expect(ten.getByText("Popa caída 14,2° (tolerancia 1,0°)")).toBeVisible();
  await expect(ten.getByText("no concluyente", { exact: true })).toBeVisible();
  // Se recuerda al volver.
  await page.reload();
  await expect(ten.getByText("Popa caída 14,2° (tolerancia 1,0°)")).toBeVisible();
  await ten.getByText("Usar la última modificada").click();
  await expect(ten.getByText("la última modificada")).toBeVisible();

  expect(errors).toEqual([]);
});
