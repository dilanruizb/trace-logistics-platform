import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { RouterProvider } from "react-router/dom"

import { AppProviders } from "@/app/providers"
import { createAppRouter } from "@/app/router"
import "@/index.css"

const router = createAppRouter()

const rootElement = document.getElementById("root")
if (!rootElement) throw new Error("No se encontró el elemento #root")

createRoot(rootElement).render(
  <StrictMode>
    <AppProviders>
      <RouterProvider router={router} />
    </AppProviders>
  </StrictMode>
)
