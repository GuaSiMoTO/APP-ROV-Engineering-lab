// Kit para la sesión con el técnico (incremento 12) sobre los datos de flujo-principal.spec.ts:
// el plan de medidas del 10inchRov, una pesada con su vista previa, la versión nueva con el
// dato medido, la hoja para imprimir y una respuesta a las preguntas para el técnico.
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

test("medir en taller: plan, vista previa y versión nueva con la pesada", async ({ page }) => {
  const errors = watchErrors(page);
  await logIn(page, "/configurations/1");
  await page.getByRole("link", { name: "Medir en taller" }).click();
  await expect(page).toHaveURL(/\/configurations\/1\/medir$/);
  await expect(page.getByText("Ahora la flotabilidad neta es")).toBeVisible();
  await expect(page.getByText(/Midiendo los \d+ datos del plan quedaría en/)).toBeVisible();

  // La primera tarjeta es lo que más reduce la incertidumbre: se pesa.
  const first = page.locator(".mantine-Card-root", { hasText: "Pesar en aire." }).first();
  const name = (await first.locator("p").first().innerText()).trim();
  await first.getByLabel("Masa medida en aire [g]").fill("4400");
  await expect(page.getByText("Con 1 componente medido:")).toBeVisible();
  await expect(page.getByText("Masa estimada")).toBeVisible();
  // Se guarda en el navegador: al recargar sigue ahí.
  await page.reload();
  await expect(page.getByLabel("Masa medida en aire [g]").first()).toHaveValue("4400");

  await page.getByRole("button", { name: "Guardar como versión nueva" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Nombre").fill("Pesadas del taller");
  await dialog.getByRole("button", { name: "Crear versión" }).click();
  await page.waitForURL(/\/configurations\/\d+$/);
  await expect(page.getByRole("heading", { name: /Pesadas del taller/ }).first()).toBeVisible();
  const id = Number(new URL(page.url()).pathname.split("/").at(-1));
  const child = await page.evaluate(async (cid) => (await fetch(`/api/v1/configurations/${cid}`)).json(), id);
  const measured = child.components.find((c: { name: string }) => c.name === name);
  expect(measured.mass_kg).toBeCloseTo(4.4, 6);
  expect(measured.mass_source).toBe("measured");
  expect(measured.notes).toContain("Medido en taller");
  expect(child.parent_id).toBe(1);

  // Lo tecleado se borra al guardar.
  await page.goto("/configurations/1/medir");
  await expect(page.getByText("Teclea alguna medida para ver cómo cambia el resultado.")).toBeVisible();

  await page.getByRole("link", { name: "Hoja para imprimir" }).click();
  await expect(page.getByRole("heading", { name: /Hoja de medidas/ })).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "Qué medir" })).toBeVisible();
  await expect(page.getByText("El ROV entero")).toBeVisible();
  await expect(page.getByText(/^Q5\./)).toBeVisible();
  expect(errors).toEqual([]);
});

test("preguntas para el técnico: responder y marcar como resuelta", async ({ page }) => {
  const errors = watchErrors(page);
  await logIn(page, "/preguntas");
  await expect(page.getByRole("heading", { name: "Preguntas para el técnico" })).toBeVisible();
  await expect(page.getByText("Abiertas (8)")).toBeVisible();
  const q5 = page.locator(".mantine-Card-root", { has: page.getByLabel("Respuesta a Q5") });
  await q5.getByLabel("Respuesta a Q5").fill("X del CAD va a babor.");
  await q5.getByRole("button", { name: "Responder" }).click();
  await expect(page.getByText("Abiertas (7)")).toBeVisible();
  await page.getByText(/^Respondidas \(1\)/).click();
  const answered = page.locator(".mantine-Card-root", { hasText: "X del CAD va a babor." });
  await expect(answered.getByText("Respondida", { exact: true })).toBeVisible();
  await answered.getByRole("button", { name: "Acciones de Q5" }).click();
  await page.getByRole("menuitem", { name: "Marcar como resuelta" }).click();
  await expect(page.getByText("Resueltas (1)")).toBeVisible();
  expect(errors).toEqual([]);
});
