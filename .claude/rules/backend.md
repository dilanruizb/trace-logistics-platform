---
paths:
  - "backend/**"
---

# Reglas backend (TRACE)

- Módulo de negocio en `backend/app/modules/<modulo>/`: `models.py` (SQLAlchemy) · `schemas.py` (Marshmallow) ·
  `services.py` (reglas de negocio) · `routes.py` (Blueprint Flask-Smorest, sin lógica) · `repositories.py` solo si aporta.
- Transversal en `backend/app/core/` (config, errores, seguridad, tenancy, auditoría). Extensiones solo en `app/extensions.py`.
- API bajo `/api/v1`. Error único: `{"error": {"code": "<snake_case>", "message": "<texto>", "details": {...}}}`.
- Aislamiento: todo acceso a datos filtra por `customer_id` en servicio/consulta (helpers en `app/core/tenancy.py`;
  fuera de alcance → 404, `customer_id` ajeno → 403). Cada endpoint exige permiso (`require_permission`).
- Inventario: saldos y movimientos en la misma transacción, `SELECT ... FOR UPDATE`; sin stock negativo ni reservas
  duplicadas. Movimientos confirmados inmutables: corrección = registro compensatorio. Diferenciar físico,
  disponible, reservado, bloqueado, en inspección y en tránsito. Cantidades discrepantes no quedan disponibles.
- Toda mercadería pertenece a un cliente; productos por SKU y código de barras/QR, con lotes y series.
- Recepciones parciales permitidas; discrepancias ⇒ incidencia. Pedidos divisibles en varios envíos; entregas
  parciales; evidencias de entrega validadas. Datos maestros activo/inactivo (sin borrado físico).
- Idempotencia (`Idempotency-Key`) en operaciones que la requieran. Acciones críticas ⇒ auditoría (`app/core/events.py`).
- Aprobaciones con segregación de funciones (sin autoaprobación cuando se requiera).
- Seguridad: argon2/bcrypt, JWT corto + refresh con rotación, solo ORM/consultas parametrizadas, CORS por `CORS_ORIGINS`,
  archivos validados por MIME, extensión y tamaño; en `production` no arranca con secretos por defecto.
- Pruebas: `docker compose exec backend pytest <archivos>`; nunca en paralelo sobre `trace_test`.
