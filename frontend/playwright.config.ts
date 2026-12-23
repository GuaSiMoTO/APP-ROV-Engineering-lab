import { defineConfig } from "@playwright/test";

// Pruebas de extremo a extremo: la web compilada (frontend/dist) servida por `rovlab serve`
// con datos vacíos en una carpeta temporal. Se usa el Chrome instalado (no se descargan
// navegadores). Uso: `npm run e2e` (o scripts\e2e.ps1, que compila antes).
const port = process.env.ROVLAB_E2E_PORT ?? "8097";

export default defineConfig({
  testDir: "e2e",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 120_000,
  expect: { timeout: 20_000 },
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    channel: "chrome",
    headless: true,
    viewport: { width: 1600, height: 1100 },
    locale: "es-ES",
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
  projects: [
    { name: "principal", testMatch: "flujo-principal.spec.ts" },
    // Importar un STEP desde la web, con el STEP sintético de las pruebas del backend.
    { name: "STEP", testMatch: "step.spec.ts", dependencies: ["principal"] },
    // Medir en taller, hoja para imprimir y preguntas para el técnico (incremento 12).
    { name: "taller", testMatch: "taller.spec.ts", dependencies: ["principal"] },
    {
      // WebGL por software, para el visor 3D sin tarjeta gráfica. Solo aquí: con estas
      // opciones Chrome lo dibuja todo con la CPU y el resto de pruebas irían muy lentas.
      name: "visor 3D",
      testMatch: "visor-3d.spec.ts",
      dependencies: ["principal"],
      use: {
        launchOptions: { args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] },
      },
    },
    // Comparar ROV, con los datos que dejan las anteriores.
    { name: "flota", testMatch: "flota.spec.ts", dependencies: ["principal", "STEP", "taller", "visor 3D"] },
    // Copias de seguridad: subir y restaurar cambia los datos, así que va la última.
    { name: "copias", testMatch: "copias.spec.ts", dependencies: ["principal", "STEP", "taller", "visor 3D", "flota"] },
  ],
  webServer: {
    command: "node e2e/serve.mjs",
    url: `http://127.0.0.1:${port}/api/v1/health`,
    reuseExistingServer: false,
    timeout: 60_000,
    stdout: "pipe",
    stderr: "pipe",
  },
});
