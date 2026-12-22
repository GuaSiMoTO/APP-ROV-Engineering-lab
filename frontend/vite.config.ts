/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// En desarrollo, /api se reenvía al backend (`rovlab serve`, puerto 8080).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": "http://127.0.0.1:8080" },
  },
  build: { outDir: "dist", emptyOutDir: true, chunkSizeWarningLimit: 2500 },
  // Las pruebas de extremo a extremo (e2e/) son de Playwright, no de vitest.
  test: { include: ["src/**/*.test.{ts,tsx}"] },
});
