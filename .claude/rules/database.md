---
paths:
  - "backend/app/modules/*/models.py"
  - "backend/app/core/models_base.py"
  - "backend/migrations/**"
  - "backend/app/seeds/**"
---

# Reglas de base de datos (TRACE)

- PostgreSQL es la verdad transaccional; MongoDB solo eventos, bitácoras de integración y payloads externos.
- Modelos SQLAlchemy 2 (`Mapped[...]`, `mapped_column`). Toda tabla de datos de clientes con `customer_id` NOT NULL, FK e índice.
- Datos maestros con `is_active` (sin borrado físico). Timestamps `created_at`/`updated_at` en UTC.
- Movimientos append-only (la base rechaza UPDATE/DELETE). Saldos con `CHECK (qty >= 0)`; `UNIQUE` contra duplicados.
- Migraciones Alembic revisadas a mano; nunca modificar una migración ya aplicada. Verificar `flask db upgrade` y
  `flask db downgrade` sobre base limpia.
- Seeds solo con datos de demo controlados (el frontend no usa datos ficticios).
