// Visor 3D sobre los datos que deja flujo-principal.spec.ts (el 10inchRov sin formas: cubos).
import { expect, test, type Page } from "@playwright/test";

function watchErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
  page.on("console", (m) => {
    if (m.type() === "error" && !m.text().includes("401")) errors.push(m.text());
  });
  return errors;
}

async function logIn(page: Page, url: string) {
  await page.addInitScript(() => localStorage.setItem("rovlab.water", JSON.stringify({ environmentId: 1 })));
  await page.goto(url);
  await page.getByLabel("Usuario").fill("admin");
  await page.getByLabel("Contraseña").fill("contraseña-de-prueba");
  await page.getByRole("button", { name: "Entrar" }).click();
}

test("vista 3D: posturas, colores y selección sincronizada con la tabla", async ({ page }) => {
  const errors = watchErrors(page);
  await logIn(page, "/configurations/1");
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
  // Mapa de calor del momento de cada pieza, con su leyenda.
  await card.getByText("Cabeceo", { exact: true }).click();
  await expect(card.getByText("levanta la proa", { exact: true })).toBeVisible();
  await expect(card.getByText(/máx\. [\d,]+ N·m por pieza/)).toBeVisible();
  await card.getByText("Escora", { exact: true }).click();
  await expect(card.getByText("escora a babor", { exact: true })).toBeVisible();
  await card.getByText("Tipo", { exact: true }).click();
  await card.getByText("Nivelado").click();

  // Un clic en el centro del modelo selecciona una pieza en la tabla.
  await canvas.scrollIntoViewIfNeeded();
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

test("solver: la propuesta animada en 3D", async ({ page }) => {
  const errors = watchErrors(page);
  await logIn(page, "/configurations/1/solver");
  const points = page.locator(".mantine-Card-root", { hasText: "Puntos de montaje" });
  await points.getByRole("button", { name: "Añadir punto" }).click();
  const nums = points.locator("tbody tr").last().locator("input.mantine-NumberInput-input");
  await nums.nth(0).fill("380");
  await nums.nth(1).fill("0");
  await nums.nth(2).fill("-100");
  await page.getByRole("button", { name: "Buscar alternativas" }).click();

  const proposal = page.locator(".mantine-Card-root", { hasText: "Propuesta 1" });
  await proposal.getByRole("button", { name: "Ver en 3D" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.locator("canvas")).toBeVisible({ timeout: 60_000 });
  await expect(dialog.getByText("No se ha podido mostrar")).toHaveCount(0);
  // Se reproduce sola: del ROV como está al ROV con el lastre, ya enderezado.
  await expect(dialog.getByText(/así se queda con la propuesta/)).toBeVisible();
  await expect(dialog.getByText(/g plomo/)).toBeVisible();
  await dialog.getByText("Ahora", { exact: true }).click();
  await expect(dialog.getByText(/Ahora: así se queda sumergido/)).toBeVisible();
  await expect(dialog.getByText(/g plomo/)).toHaveCount(0);
  await dialog.getByRole("button", { name: "Reproducir" }).click();
  await expect(dialog.getByText(/así se queda con la propuesta/)).toBeVisible();

  expect(errors).toEqual([]);
});
