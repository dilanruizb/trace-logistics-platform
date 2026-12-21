#!/bin/sh
# Producción: crea el usuario de la aplicación en MongoDB (solo readWrite sobre MONGO_DB, sin
# privilegios de administración). El root (MONGO_INITDB_ROOT_*) queda para backup/restore.
set -eu
: "${MONGO_APP_USER:?definir MONGO_APP_USER}"
: "${MONGO_APP_PASSWORD:?definir MONGO_APP_PASSWORD}"
: "${MONGO_DB:?definir MONGO_DB}"

mongosh --quiet -u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" \
        --authenticationDatabase admin --eval '
  const target = db.getSiblingDB(process.env.MONGO_DB);
  target.createUser({
    user: process.env.MONGO_APP_USER,
    pwd: process.env.MONGO_APP_PASSWORD,
    roles: [{ role: "readWrite", db: process.env.MONGO_DB }],
  });
  print("Usuario de aplicación creado en " + process.env.MONGO_DB);
'
