// Visor 3D sobre los datos que deja flujo-principal.spec.ts (el 10inchRov sin formas: cubos).
import { expect, test } from "@playwright/test";

test("vista 3D: posturas, colores y selección sincronizada con la tabla", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
  page.on("console", (m) => {
    if (m.type() === "error" && !m.text().includes("401")) errors.push(m.text());
  });
  await page.addInitScript(() => localStorage.setItem("rovlab.water", JSON.stringify({ environmentId: 1 })));

  await page.goto("/configurations/1");
  await page.getByLabel("Usuario").fill("admin");
  await page.getByLabel("Contraseña").fill("contraseña-de-prueba");
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(page.getByText("Flotabilidad neta").first()).toBeVisible();

  const card = page.locator(".mantine-Card-root", { hasText: "Vista 3D" });
  await card.getByRole("button", { name: "Ver en 3D" }).click();
  const canvas = card.locator("canvas");
  await expect(canvas).toBeVisible({ timeout: 60_000 });
  await expect(card.getByText(/0 de \d+ componentes con forma/)).toBeVisible();
  await expect(card.getByText("No se ha podido mostrar")).toHaveCount(0);
  // Flechas de empuje y peso, y el par que hace girar al ROV nivelado (popa caída).
  await expect(card.getByLabel("Fuerzas")).toBeChecked();
  await expect(card.getByText(/Par: levanta la proa/)).toBeVisible();

  // Sin formas importadas no hay flotación en superficie: «Flotando» queda desactivado.
  await expect(card.getByRole("radio", { name: "Flotando" })).toBeDisabled();
  await card.getByText("Sumergido en reposo").click();
  await card.getByText("Flota / pesa").click();
  await card.getByText("Nivelado").click();

  // Un clic en el centro del modelo selecciona una pieza en la tabla.
  await page.waitForTimeout(1500);
  const box = await canvas.boundingBox();
  if (!box) throw new Error("El lienzo 3D no tiene tamaño");
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
  await expect(page.locator(".ag-row-selected").first()).toBeVisible();

  // El modelo se puede descargar como .glb.
  const download = page.waitForEvent("download");
  await card.getByRole("link", { name: ".glb" }).click();
  expect((await download).suggestedFilename()).toMatch(/\.glb$/);

  expect(errors).toEqual([]);
});
