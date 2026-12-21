# TRACE — Instrucciones generales

TRACE es un sistema integral de gestión logística **multicliente** (recepción, almacenamiento, inventario, pedidos,
preparación, despachos, entregas, incidencias, aprobaciones, auditoría, reportes y portal de clientes).
Objetivo: implementarlo de forma incremental, con calidad de código, seguridad, consistencia transaccional y
separación de responsabilidades.

## Stack (obligatorio; no cambiar sin autorización del responsable)

- Backend: Python 3.12+, Flask, SQLAlchemy 2 (Flask-SQLAlchemy), Alembic (Flask-Migrate), Marshmallow, Flask-Smorest, Pytest.
- PostgreSQL: verdad transaccional. MongoDB: eventos y payloads. Arquitectura: **monolito modular** (sin microservicios).
- Integración: patrón Outbox, transacciones e idempotencia.
- Frontend: React, TypeScript, Vite, Tailwind CSS v4, shadcn/ui, React Router, TanStack Query, React Hook Form, Zod.
- Infraestructura: Docker, Docker Compose, GitHub Actions, Playwright.

Reglas técnicas detalladas por área (se cargan al tocar esos archivos): `.claude/rules/backend.md`,
`.claude/rules/database.md`, `.claude/rules/frontend.md`.

## Reglas críticas

- Aislamiento multicliente: todo acceso a datos se filtra por `customer_id` en el backend.
- PostgreSQL como verdad transaccional · idempotencia · patrón Outbox · integridad de inventario.
- Movimientos confirmados inmutables (correcciones compensatorias); sin stock negativo ni reservas duplicadas.

## Reglas de trabajo

1. Investigar únicamente los archivos necesarios para la tarea.
2. Reutilizar componentes, servicios y patrones existentes.
3. No reanalizar módulos ya aprobados sin una razón concreta.
4. No modificar funcionalidades fuera del alcance asignado.
5. Evitar refactorizaciones no solicitadas.
6. No duplicar código ni crear abstracciones innecesarias.
7. No generar documentación extensa.
8. No reproducir archivos completos en las respuestas.
9. Ejecutar las pruebas relacionadas con los cambios.
10. Mantener compatibilidad con los módulos existentes.

## Gestión de agentes (`.claude/agents/`)

| Agente | Archivos que puede modificar |
|---|---|
| `backend` | `backend/app/**` excepto `models.py` y `migrations/` |
| `database` | `backend/app/modules/*/models.py`, `backend/migrations/**`, seeds |
| `frontend` | `frontend/**` |
| `qa` | `backend/tests/**`, `frontend/src/**/*.test.ts(x)`, `tests/e2e/**` |
| `devops` | `compose.yaml`, `infrastructure/**`, `.github/**`, `.env.example`, Dockerfiles |

- Delegar solo tareas independientes; máximo recomendado 2 especialistas simultáneos además del coordinador.
- No delegar exploraciones simples. No asignar dos agentes al mismo archivo a la vez.
- El coordinador define contratos antes de paralelizar, integra y ejecuta las pruebas de integración.
- Cada especialista devuelve resultados resumidos. Los agentes no cambian decisiones de arquitectura.

## Gestión del contexto

- No cargar el historial completo de otros hilos.
- Estado general: `.claude/context/project-state.md` · tarea actual: `.claude/context/current-task.md` ·
  decisiones previas: `.claude/context/decisions.md` · resumen rápido: `TASK_STATE.md`.
- Contratos de API por etapa: `docs/etapa*-contrato.md` (leer solo el de la tarea).
- Leer solamente las instrucciones del especialista asignado. Guardar avances importantes en archivos.

## Calidad

Una tarea no está terminada hasta que la implementación esté hecha, las pruebas pertinentes ejecutadas, no haya
regresiones conocidas y los cambios estén integrados. **No inventar resultados de pruebas.**

## Seguridad

- Nunca eliminar datos, alterar migraciones aplicadas, sobrescribir trabajo ajeno, ejecutar operaciones destructivas
  o publicar cambios irreversibles sin autorización.
- Nunca commitear `.env`, secretos ni credenciales.

## Git

- `main` estable · `develop` integración · `feature/*` funcionalidades · `fix/*` correcciones. No trabajar sobre `main`.
- Commits pequeños y descriptivos. **No hacer commits ni push sin autorización explícita del responsable.**

## Comunicación

Al finalizar una tarea, informar: qué se implementó, archivos modificados, pruebas ejecutadas y resultados,
problemas pendientes y estado de finalización. Respuestas técnicas breves y concretas.

## Comandos

```bash
cp .env.example .env                       # y reemplazar los "change-me"
docker compose up -d --build               # postgres, mongo, backend, frontend
docker compose exec backend flask db upgrade
docker compose exec backend pytest         # pruebas backend
docker compose exec frontend npm test      # pruebas frontend (Vitest)
cd tests/e2e && npx playwright test        # e2e (con la pila levantada)
```

- Backend: http://localhost:5000/api/v1 · Docs OpenAPI: http://localhost:5000/api/docs/swagger
- Frontend: http://localhost:5173
