// Servidor para las pruebas de extremo a extremo: `rovlab serve` con una carpeta de datos
// vacía y temporal (nunca la real), sin copias diarias. Lo arranca y lo para Playwright.
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..", "..");
const exe = join(root, "backend", ".venv", process.platform === "win32" ? "Scripts/rovlab.exe" : "bin/rovlab");
if (!existsSync(exe)) {
  console.error(`No existe ${exe}: crea antes el entorno del backend (ver README.md).`);
  process.exit(1);
}
if (!existsSync(join(root, "frontend", "dist", "index.html"))) {
  console.error("No existe frontend/dist: compila antes la web con `npm run build`.");
  process.exit(1);
}

const port = process.env.ROVLAB_E2E_PORT ?? "8097";
// Playwright para el servidor a la fuerza y la limpieza del final no siempre llega a
// ejecutarse: se borran aquí los datos de tandas anteriores.
for (const name of readdirSync(tmpdir())) {
  if (name.startsWith("rovlab-e2e-")) {
    try {
      rmSync(join(tmpdir(), name), { recursive: true, force: true });
    } catch {
      // En uso por otra tanda: se queda.
    }
  }
}
const data = mkdtempSync(join(tmpdir(), "rovlab-e2e-"));
console.log(`Datos de prueba en ${data}`);

// Con copias (en DATOS/backups), para probar descargarlas, subirlas y restaurarlas (copias.spec.ts).
const child = spawn(exe, ["serve", "--datos", data, "--puerto", port], {
  stdio: "inherit",
});
const cleanup = () => {
  try {
    rmSync(data, { recursive: true, force: true });
  } catch {
    // SQLite puede tener aún el fichero abierto un instante: lo borrará el sistema.
  }
};
for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, () => {
    child.kill();
  });
}
child.on("exit", (code) => {
  cleanup();
  process.exit(code ?? 0);
});
