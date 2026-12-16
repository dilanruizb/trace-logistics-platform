# TRACE — Reglas del proyecto

TRACE es una plataforma web de gestión y trazabilidad logística **multicliente**: recepción, almacenamiento,
inventario, pedidos, preparación, despachos, entregas, incidencias, aprobaciones, auditoría, reportes y portal de clientes.

## Stack obligatorio (no cambiar sin autorización del responsable)

- **Backend:** Python 3.12+, Flask, SQLAlchemy 2 (vía Flask-SQLAlchemy), Alembic (vía Flask-Migrate), Marshmallow,
  Flask-Smorest, PostgreSQL, MongoDB (PyMongo), Pytest.
- **Frontend:** React, TypeScript, Vite, Tailwind CSS v4, shadcn/ui, React Router, TanStack Query, React Hook Form, Zod.
- **Infraestructura:** Docker, Docker Compose, Git, GitHub, GitHub Actions, Playwright.

## Arquitectura

- **Monolito modular.** Nada de microservicios.
- Cada módulo de negocio vive en `backend/app/modules/<modulo>/` y se separa en:
  `models.py` (SQLAlchemy) · `schemas.py` (Marshmallow) · `services.py` (reglas de negocio) ·
  `routes.py` (Blueprint de Flask-Smorest, sin lógica de negocio) · `repositories.py` solo si aporta valor.
- Infraestructura transversal en `backend/app/core/` (config, errores, seguridad, tenancy, auditoría).
- Extensiones (db, migrate, api, jwt, cors, mongo) solo en `backend/app/extensions.py`.
- **PostgreSQL es la fuente de verdad transaccional.** MongoDB solo para eventos, bitácoras de integración y payloads externos.
- Toda la API bajo `/api/v1`. Errores con formato único:
  `{"error": {"code": "<snake_case>", "message": "<texto>", "details": {...}}}`.
- Frontend: `src/features/<modulo>/` para pantallas y hooks del módulo; `src/components/ui/` para shadcn/ui;
  `src/services/` para el cliente HTTP; `src/types/` para contratos compartidos con la API.

## Reglas de negocio críticas (se implementan en el backend, nunca solo en el frontend)

- Ningún cliente puede ver datos de otro: **todo acceso a datos se filtra por `customer_id` en el servicio/consulta**.
- Toda mercadería pertenece a un cliente. Productos identificables por SKU y código de barras/QR; lotes y series.
- Recepciones parciales permitidas; discrepancias ⇒ incidencia; cantidades discrepantes **no** quedan disponibles.
- Movimientos confirmados son inmutables: las correcciones generan **registros compensatorios**.
- Saldos y movimientos se actualizan en la **misma transacción**. Sin stock negativo ni reservas duplicadas bajo
  concurrencia (bloqueos de fila `SELECT ... FOR UPDATE` y restricciones `CHECK`/`UNIQUE` en la base).
- Diferenciar existencia física, disponible, reservado, bloqueado, en inspección y en tránsito.
- Pedidos divisibles en varios envíos; entregas parciales; evidencias de entrega validadas.
- Aprobaciones configurables con segregación de funciones (sin autoaprobación cuando se requiera).
- Datos maestros con estado activo/inactivo (no borrado físico).
- Acciones críticas registradas en auditoría.

## Seguridad

- Contraseñas con hash seguro (argon2/bcrypt). JWT de acceso corto + refresh con rotación.
- Autorización por roles y permisos en cada endpoint. Validación de toda entrada con Marshmallow/Zod.
- Solo ORM/consultas parametrizadas (nunca SQL concatenado). CORS restringido a `CORS_ORIGINS`.
- **Nunca** commitear `.env`, secretos ni credenciales. En `production` la app no arranca con secretos por defecto.
- Archivos/evidencias: validar tipo MIME, extensión y tamaño.

## Calidad

- Cada funcionalidad: implementación + validaciones + manejo de errores + pruebas + integración + verificación.
- Un módulo no está terminado porque compile: debe tener pruebas que pasen.
- **No inventar resultados de pruebas.** Solo afirmar lo que se ejecutó y verificó.
- Corregir defectos antes de avanzar con funcionalidades dependientes.
- Sin datos ficticios en el frontend: los datos de demo vienen de seeds y de la API real.

## Git

- `main` estable · `develop` integración · `feature/*` funcionalidades · `fix/*` correcciones.
- No trabajar directamente sobre `main`. Commits pequeños y descriptivos.
- **No hacer commits ni push sin autorización explícita del responsable.**

## Agentes (`.claude/agents/`)

| Agente | Archivos que puede modificar |
|---|---|
| `backend-developer` | `backend/app/**` excepto `models.py` y `migrations/` |
| `database-engineer` | `backend/app/modules/*/models.py`, `backend/migrations/**`, seeds |
| `frontend-developer` | `frontend/**` |
| `qa-engineer` | `backend/tests/**`, `frontend/src/**/*.test.ts(x)`, `tests/e2e/**` |
| `devops-security-engineer` | `compose.yaml`, `infrastructure/**`, `.github/**`, `.env.example`, Dockerfiles |

El coordinador define contratos (endpoints, esquemas, tipos) antes de paralelizar, evita que dos agentes toquen el
mismo archivo, revisa e integra, y ejecuta las pruebas de integración. Los agentes no cambian decisiones de arquitectura.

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
