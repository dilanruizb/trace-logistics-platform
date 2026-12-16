import { defineConfig, devices } from "@playwright/test"

// Requiere la pila levantada: docker compose up -d
// E2E_BASE_URL apunta al frontend; PLAYWRIGHT_CHANNEL=chrome usa el Chrome del sistema en vez del Chromium descargado.
const baseURL = process.env.E2E_BASE_URL ?? "http://localhost:5173"
const channel = process.env.PLAYWRIGHT_CHANNEL || undefined

export default defineConfig({
  testDir: "./specs",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], channel } },
    { name: "mobile", use: { ...devices["Pixel 7"], channel } },
  ],
})
