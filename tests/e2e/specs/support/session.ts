import { expect, type Page } from "@playwright/test"

/** Contraseña de los usuarios de demo (seed `flask seed demo`). Solo para entornos locales/CI. */
export const DEMO_PASSWORD = process.env.E2E_DEMO_PASSWORD ?? "Trace-Demo-2026!"

export const ADMIN = { email: "admin@trace.local", name: "Admin TRACE" }
export const ANDINA = {
  email: "cliente.andina@trace.local",
  name: "Carla Andina",
  customer: "Distribuidora Andina S.A.",
}
export const PLATA_CUSTOMER = "Comercial del Plata S.R.L."

/** Completa el formulario de login (la página ya debe estar en /login). */
export async function submitLogin(page: Page, email: string, password = DEMO_PASSWORD) {
  await page.getByLabel("Email", { exact: true }).fill(email)
  await page.getByLabel("Contraseña", { exact: true }).fill(password)
  await page.getByRole("button", { name: "Ingresar" }).click()
}

/** Inicia sesión desde /login y espera a que se muestre el menú del usuario. */
export async function login(page: Page, user: { email: string; name: string }) {
  await page.goto("/login")
  await submitLogin(page, user.email)
  await expect(page.getByRole("button", { name: `Menú de usuario: ${user.name}` })).toBeVisible()
}

export async function logout(page: Page, user: { name: string }) {
  await page.getByRole("button", { name: `Menú de usuario: ${user.name}` }).click()
  await page.getByRole("menuitem", { name: "Cerrar sesión" }).click()
  await expect(page).toHaveURL(/\/login$/)
}
