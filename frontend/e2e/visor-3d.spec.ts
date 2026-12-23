// Visor 3D sobre los datos que deja flujo-principal.spec.ts (el 10inchRov sin formas: cubos).
// Al final, mover piezas en el 3D y guardarlo como escenario (incremento 13).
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

test("mover piezas en el 3D y guardarlo como escenario", async ({ page }) => {
  const errors = watchErrors(page);
  await logIn(page, "/configurations/1");
  await expect(page.getByText("Flotabilidad neta").first()).toBeVisible();
  const card = page.locator(".mantine-Card-root", { hasText: "Vista 3D" });
  await card.getByRole("button", { name: "Ver en 3D" }).click();
  await expect(card.locator("canvas")).toBeVisible({ timeout: 60_000 });

  await card.getByRole("button", { name: "Mover piezas" }).click();
  await expect(card.getByText("Ninguna pieza seleccionada.")).toBeVisible();
  await expect(card.getByRole("button", { name: "Guardar como escenario" })).toBeDisabled();
  // Se elige la pieza en la tabla y se mueve con los campos (con el ratón, sus flechas).
  await page.locator(".ag-row", { hasText: "Bateria _Simu" }).first().locator(".ag-cell").nth(1).click();
  const panel = card.locator(".move-panel");
  await expect(panel.getByText("Bateria _Simu", { exact: true }).first()).toBeVisible();
  const bowUp = panel.getByRole("row", { name: /Proa arriba/ });
  await expect(bowUp.getByRole("cell").nth(2)).toHaveText("=");
  await panel.getByLabel("Mover X proa [mm]").fill("40");
  await panel.getByLabel("Mover X proa [mm]").blur();
  // La neta no cambia, el CG avanza y el ROV cabecea hacia proa.
  await expect(panel.getByText("(+40, 0, 0) mm")).toBeVisible();
  await expect(bowUp.getByRole("cell").nth(2)).not.toHaveText("=");
  await expect(card.getByRole("radio", { name: "Flotando" })).toBeDisabled();

  await panel.getByRole("button", { name: "Guardar como escenario" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Nombre").fill("Batería 40 mm a proa");
  await dialog.getByRole("button", { name: "Crear escenario" }).click();
  await expect(page).toHaveURL(/\/configurations\/\d+$/);
  await expect(page.getByText("Batería 40 mm a proa").first()).toBeVisible();
  await expect(page.getByLabel("Notas de la configuración")).toHaveValue(/Piezas movidas en el visor 3D/);
  // El CG de la batería avanza 40 mm (de 70,1 a 110,1) y su fila lleva la nota del movimiento.
  await expect(page.locator(".ag-row", { hasText: "Bateria _Simu" }).first()).toContainText("110,1");
  const id = page.url().split("/").pop();
  const child = await (await page.request.get(`/api/v1/configurations/${id}`)).json();
  const battery = child.components.find((c: { name: string }) => c.name === "Bateria _Simu");
  expect(battery.notes).toContain("Movido (+40, +0, +0) mm en el visor 3D.");

  expect(errors).toEqual([]);
});

test("nivelar con una pieza", async ({ page }) => {
  const errors = watchErrors(page);
  await logIn(page, "/configurations/1");
  await expect(page.getByText("Flotabilidad neta").first()).toBeVisible();
  const card = page.locator(".mantine-Card-root", { hasText: "Vista 3D" });
  await card.getByRole("button", { name: "Ver en 3D" }).click();
  await expect(card.locator("canvas")).toBeVisible({ timeout: 60_000 });
  await card.getByRole("button", { name: "Mover piezas" }).click();
  const panel = card.locator(".move-panel");

  // La lista de con qué pieza hay que mover menos; un clic elige la batería.
  await panel.getByText("¿Con qué pieza hay que mover menos?").click();
  const ranking = panel.locator(".level-ranking");
  await expect(ranking.getByText("POD_PMMA_Assem")).toBeVisible();
  await ranking.getByText("Bateria _Simu").click();
  await expect(panel.getByText("Bateria _Simu", { exact: true }).first()).toBeVisible();

  // Nivelar: el motor da (+26,2, +10,2) mm con el POD a 3907 g (guía de prueba, paso 22).
  await panel.getByRole("button", { name: "Nivelar con esta pieza" }).click();
  await expect(panel.getByText(/Movida \(\+26,2, \+10,2, 0,0\) mm desde su sitio: 0,0° de proa y 0,0° de escora\./)).toBeVisible();
  await expect(panel.getByText("Nivelado (menos de 1° de cabeceo y de escora).")).toBeVisible();
  await expect(panel.getByText("Ya está nivelado: no hace falta mover nada más.")).toBeVisible();
  await expect(panel.getByLabel("Mover X proa [mm]")).toHaveValue("26,2");

  // Con un límite de 10 mm no llega y lo dice.
  await panel.getByRole("button", { name: "A su sitio" }).click();
  await panel.getByLabel("Como mucho [mm]").fill("10");
  await panel.getByRole("button", { name: "Nivelar con esta pieza" }).click();
  await expect(panel.getByText(/Con ±10 mm no llega: haría falta \(\+26,2, \+10,2, 0,0\) mm/)).toBeVisible();

  expect(errors).toEqual([]);
});
