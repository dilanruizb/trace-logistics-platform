# TRACE — Plataforma de gestión y trazabilidad logística

Plataforma web multicliente para recepción, almacenamiento, inventario, pedidos, despachos, entregas,
incidencias, aprobaciones, auditoría y reportes. Monolito modular: Flask + PostgreSQL + MongoDB en el
backend y React + TypeScript en el frontend.

> Estado: **Etapa 11 — integraciones, calidad final y despliegue (rama `feature/release-readiness`, pendiente de revisión).**
> Notificaciones en la aplicación y por correo (SMTP opcional; sin configurar se informa `SKIPPED`, nunca «enviado»),
> webhooks salientes firmados con HMAC y protección SSRF, worker `flask notifications dispatch`, `/health/ready`,
> pantalla de roles y permisos, `compose.prod.yaml` con roles de BD separados (`trace_owner` / `trace_app`), scripts de
> backup y restore probados, CI con auditoría de dependencias y secretos, y workflow de despliegue manual.
> Procedimientos en [docs/operacion.md](docs/operacion.md); hallazgos en [docs/etapa11-seguridad.md](docs/etapa11-seguridad.md);
> mediciones en [docs/etapa11-rendimiento.md](docs/etapa11-rendimiento.md). Las integraciones reales con APIs de
> transportistas y sistemas de clientes siguen pendientes (solo existen las interfaces).
> Etapa 10: portal, 14 reportes, 8 indicadores y exportación CSV/XLSX.
> Contratos: [Etapa 3](docs/etapa3-catalogo-contrato.md) · [Etapa 4](docs/etapa4-inventario-contrato.md) ·
> [Etapa 5](docs/etapa5-pedidos-contrato.md) · [Etapa 6](docs/etapa6-despachos-contrato.md) ·
> [Etapa 7](docs/etapa7-entregas-contrato.md) · [Etapa 8](docs/etapa8-incidencias-contrato.md) ·
> [Etapa 9](docs/etapa9-auditoria-contrato.md) ·
> [Etapa 10](docs/etapa10-reportes-contrato.md) ·
> [Etapa 11](docs/etapa11-integraciones-contrato.md).

## Requisitos

- Docker y Docker Compose v2
- (Opcional, para trabajar fuera de Docker) Python 3.12+, Node.js 22+

## Puesta en marcha

```bash
cp .env.example .env          # reemplazar TODOS los valores "change-me"
docker compose up -d --build  # postgres, mongo, backend, frontend
docker compose exec backend flask db upgrade
docker compose exec backend flask mongo init-indexes
docker compose exec backend flask seed demo          # solo dev: clientes, usuarios y catálogo de demo (sin stock)
docker compose exec backend flask users create-admin --email admin@empresa.com   # primer admin real
```

Usuarios de demo (contraseña `SEED_DEMO_PASSWORD`, por defecto `Trace-Demo-2026!`, bloqueado en producción):
`admin@`, `supervisor@`, `operador@` (solo Distribuidora Andina), `auditor@`, `cliente.andina@` y `cliente.plata@` `trace.local`.

| Servicio | URL |
|---|---|
| Frontend | http://localhost:5173 |
| API | http://localhost:5000/api/v1 |
| Salud | http://localhost:5000/api/v1/health |
| OpenAPI (Swagger UI) | http://localhost:5000/api/docs/swagger |

Los puertos se publican solo en `127.0.0.1`. La base `trace_test` para las pruebas se crea automáticamente
la primera vez que se inicializa el volumen de PostgreSQL.

## Pruebas

```bash
docker compose exec backend ruff check .
docker compose exec backend pytest
docker compose exec frontend npm run lint
docker compose exec frontend npm run typecheck
docker compose exec frontend npm test

# End-to-end (con la pila levantada)
cd tests/e2e && npm ci && npx playwright install chromium && npx playwright test
```

## Estructura

```
backend/            Flask (app factory, módulos en app/modules/*, migraciones Alembic, pytest)
frontend/           React + Vite + Tailwind + shadcn/ui
infrastructure/     Dockerfiles, nginx y scripts
tests/e2e/          Playwright
.github/workflows/  CI (backend, frontend, e2e)
.claude/agents/     Agentes especializados del equipo
```

Reglas de arquitectura, negocio, seguridad y Git: ver [CLAUDE.md](CLAUDE.md).

## Imágenes de producción

```bash
docker build -f infrastructure/docker/backend.Dockerfile --target prod backend
docker build -f infrastructure/docker/frontend.Dockerfile --target prod \
  --build-context nginx-config=infrastructure/docker frontend
```

En `APP_ENV=production` el backend no arranca si `SECRET_KEY` o `JWT_SECRET_KEY` faltan, valen `change-me`
o tienen menos de 32 caracteres. Detrás de un proxy corporativo con CA propia, ambos Dockerfiles aceptan el
secreto de build opcional `--secret id=ca_cert,src=/ruta/ca.crt` (no queda guardado en la imagen).
