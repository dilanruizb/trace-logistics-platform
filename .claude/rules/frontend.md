---
paths:
  - "frontend/**"
---

# Reglas frontend (TRACE)

- Estructura: `src/features/<modulo>/` (pantallas y hooks) · `src/components/ui/` (shadcn/ui) · `src/services/`
  (cliente HTTP) · `src/types/` (contratos compartidos con la API; ver `docs/etapa*-contrato.md`).
- React Router, TanStack Query (datos remotos), React Hook Form + Zod (formularios), Tailwind CSS v4.
- Sin datos ficticios: todo viene de la API real. Ocultar un botón no reemplaza la autorización del backend.
- Estados de carga, vacío y error claros; confirmación para acciones críticas; diseño responsive.
- Verificación: `npm run lint`, `npm run typecheck`, `npm test`, `npm run build`; e2e en `tests/e2e/` (Playwright).
