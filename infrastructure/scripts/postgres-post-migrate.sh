#!/bin/sh
# Se ejecuta DESPUÉS de cada "flask db upgrade" (servicio one-shot "db-grants" de compose.prod.yaml),
# conectado como trace_owner. Idempotente. Endurece lo que los privilegios por defecto otorgan de más:
#   - audit_log: append-only (solo SELECT/INSERT para la app; el trigger ya lo impide, esto es defensa en profundidad).
#   - alembic_version: la app no la toca.
# Requiere PGHOST, PGUSER, PGPASSWORD y PGDATABASE en el entorno.
set -eu

psql -v ON_ERROR_STOP=1 <<'SQL'
-- Asegura los privilegios sobre lo ya existente (por si hubo tablas creadas antes de los defaults).
GRANT USAGE ON SCHEMA public TO trace_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO trace_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO trace_app;

REVOKE ALL ON TABLE alembic_version FROM trace_app;
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON TABLE audit_log FROM trace_app;
SQL
echo "Privilegios de trace_app aplicados."
