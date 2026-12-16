"""Controlled demo data. Never run in production (the CLI command blocks it)."""

from app.seeds.demo import seed_demo

__all__ = ["seed_demo"]
