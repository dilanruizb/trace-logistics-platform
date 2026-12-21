#!/bin/sh
# Producción: crea los roles de PostgreSQL la primera vez que se inicializa el volumen.
#
#   POSTGRES_USER   (administrador de bootstrap, superusuario) -> solo init, backup/restore y emergencias.
#   trace_owner     dueño de la base y del esquema; lo usan SOLO las migraciones (servicio "migrate").
#   trace_app       rol de la aplicación: DML (SELECT/INSERT/UPDATE/DELETE) y uso de secuencias.
#                   NO es dueño de nada, NO tiene TRUNCATE, ni DDL, ni REFERENCES/TRIGGER.
#
# Los privilegios sobre tablas que crean las migraciones se otorgan con ALTER DEFAULT PRIVILEGES
# (a nombre de trace_owner); postgres-post-migrate.sh endurece audit_log y alembic_version.
set -eu

: "${TRACE_OWNER_PASSWORD:?definir TRACE_OWNER_PASSWORD}"
: "${TRACE_APP_PASSWORD:?definir TRACE_APP_PASSWORD}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
     -v db="$POSTGRES_DB" -v owner_pw="$TRACE_OWNER_PASSWORD" -v app_pw="$TRACE_APP_PASSWORD" <<'SQL'
CREATE ROLE trace_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'owner_pw';
CREATE ROLE trace_app   LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'app_pw';
ALTER DATABASE :"db" OWNER TO trace_owner;
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db" TO trace_app;
SQL

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
ALTER SCHEMA public OWNER TO trace_owner;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO trace_app;

ALTER DEFAULT PRIVILEGES FOR ROLE trace_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO trace_app;
ALTER DEFAULT PRIVILEGES FOR ROLE trace_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO trace_app;
SQL
