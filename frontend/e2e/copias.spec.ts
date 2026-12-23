// Copias de seguridad desde la web (incremento 15): descargar todo en un .zip, subirlo y
// restaurarlo con el servidor en marcha. Va la última: deja los datos como estaban, pero los
// sustituye.
import { expect, test } from "@playwright/test";

test("descargar todo, subir la copia y restaurarla", async ({ page }, testInfo) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
  page.on("console", (m) => {
    if (m.type() === "error" && !m.text().includes("401")) errors.push(m.text());
  });
  await page.goto("/usuarios");
  await page.getByLabel("Usuario").fill("admin");
  await page.getByLabel("Contraseña").fill("contraseña-de-prueba");
  await page.getByRole("button", { name: "Entrar" }).click();
  const section = page.locator(".backups");
  await expect(section.getByText("Copias de seguridad")).toBeVisible();
  await expect(section.getByText("Diaria").first()).toBeVisible(); // la del arranque

  // Todos los datos en un .zip.
  const download = page.waitForEvent("download");
  await section.getByRole("link", { name: "Descargar todo (.zip)" }).click();
  const zip = await download;
  expect(zip.suggestedFilename()).toMatch(/^rovlab-datos_\d{8}-\d{4}\.zip$/);
  const zipPath = testInfo.outputPath(zip.suggestedFilename());
  await zip.saveAs(zipPath);

  // Un ROV creado después de la copia desaparece al restaurarla.
  const created = await page.request.post("/api/v1/rovs", { data: { code: "BORRAR", name: "Después de la copia" } });
  expect(created.status()).toBe(201);

  await section.locator('input[type="file"]').setInputFiles(zipPath);
  await expect(section.getByText(/Copia subida y comprobada: rovlab_.*_subida\.db/)).toBeVisible();
  await expect(section.getByText("Es de esta versión de la aplicación.")).toBeVisible();
  await section.getByRole("button", { name: "Restaurar esta copia" }).click();

  const dialog = page.getByRole("dialog");
  const restore = dialog.getByRole("button", { name: "Restaurar", exact: true });
  await expect(restore).toBeDisabled();
  await dialog.getByLabel(/Entiendo que se sustituyen/).check();
  await restore.click();
  await expect(dialog.getByText("Copia restaurada")).toBeVisible();
  await expect(dialog.getByText(/El estado anterior quedó en rovlab_.*_antes-de-restaurar\.db/)).toBeVisible();
  await dialog.getByRole("button", { name: "Volver a cargar la aplicación" }).click();

  // Sigue con la sesión abierta, sin el ROV nuevo y con la copia «Antes de restaurar».
  await expect(section.getByRole("cell", { name: "Antes de restaurar" }).first()).toBeVisible();
  const codes = ((await (await page.request.get("/api/v1/rovs")).json()) as { code: string }[]).map((r) => r.code);
  expect(codes).not.toContain("BORRAR");
  expect(codes.length).toBeGreaterThan(0);

  // Cada copia de la lista se puede descargar.
  const one = page.waitForEvent("download");
  await section.getByRole("link", { name: /Descargar rovlab_/ }).first().click();
  expect((await one).suggestedFilename()).toMatch(/^rovlab_.*\.db$/);

  expect(errors).toEqual([]);
});
