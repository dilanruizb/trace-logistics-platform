"""Controlled demo data. Never run in production (the CLI command blocks it)."""

from app.seeds.catalog import seed_catalog_demo
from app.seeds.demo import seed_demo
from app.seeds.warehouses import seed_warehouses_demo

__all__ = ["seed_catalog_demo", "seed_demo", "seed_warehouses_demo"]
