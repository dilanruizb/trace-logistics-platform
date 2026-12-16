"""Flask extensions. Every extension instance lives here (see CLAUDE.md)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from flask_cors import CORS
from flask_jwt_extended import JWTManager
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from pymongo import MongoClient
from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

from app.core.errors import TraceApi

if TYPE_CHECKING:
    from flask import Flask
    from pymongo.database import Database

# Deterministic constraint names so Alembic migrations are stable and reviewable.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Declarative base for every SQLAlchemy model."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class MongoClientExtension:
    """Minimal PyMongo integration. The client is created lazily on first use."""

    def __init__(self, app: Flask | None = None) -> None:
        self._uri: str | None = None
        self._db_name: str | None = None
        self._client: MongoClient[Any] | None = None
        if app is not None:
            self.init_app(app)

    def init_app(self, app: Flask) -> None:
        self._uri = app.config.get("MONGO_URI")
        self._db_name = app.config.get("MONGO_DB", "trace_events")
        self.close()
        app.extensions["mongo"] = self

    @property
    def client(self) -> MongoClient[Any]:
        if self._client is None:
            if not self._uri:
                raise RuntimeError("MONGO_URI no está configurado.")
            self._client = MongoClient(self._uri, serverSelectionTimeoutMS=2000, tz_aware=True)
        return self._client

    @property
    def db(self) -> Database[Any]:
        return self.client[self._db_name or "trace_events"]

    def ping(self) -> bool:
        """Raise if MongoDB is unreachable; return True otherwise."""
        self.client.admin.command("ping")
        return True

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None


db = SQLAlchemy(model_class=Base)
migrate = Migrate()
jwt = JWTManager()
cors = CORS()
mongo = MongoClientExtension()
api = TraceApi()
