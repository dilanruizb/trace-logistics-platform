"""Idempotent demo warehouses and locations (Etapa 4).

Master data only: it never creates stock, receipts or inventory movements. Two warehouses with a
small storage hierarchy (zone > aisle > shelf > level > positions) and the special locations
RECEIVING, INSPECTION, DAMAGED, DISPATCH (Etapa 5: picking staging area) and RETURNS (Etapa 6:
destination of returned shipments, goods enter in INSPECTION status); the newer ones are added to
existing demo warehouses on the next run. Rows are matched by natural keys (warehouse code, location
``full_code``) and never overwritten.
"""

from __future__ import annotations

from typing import TypedDict

import sqlalchemy as sa

from app.extensions import db
from app.modules.warehouses.models import STORABLE_LOCATION_TYPES, Location, Warehouse


class _LocationSpec(TypedDict, total=False):
    path: tuple[str, ...]  # codes from the root; the last one is the location's own code
    location_type: str
    special_purpose: str
    name: str


WAREHOUSES: tuple[dict[str, str], ...] = (
    {
        "code": "DEP-CENTRAL",
        "name": "Depósito Central",
        "address": "Av. de los Constituyentes 4500",
        "city": "Ciudad Autónoma de Buenos Aires",
        "province": "Buenos Aires",
        "country_code": "AR",
    },
    {
        "code": "DEP-NORTE",
        "name": "Depósito Norte",
        "address": "Ruta Nacional 9 km 1290",
        "city": "San Miguel de Tucumán",
        "province": "Tucumán",
        "country_code": "AR",
    },
)

# Same layout in every demo warehouse. Parents are listed before their children.
LOCATIONS: tuple[_LocationSpec, ...] = (
    {"path": ("A",), "location_type": "ZONE", "name": "Zona de almacenamiento A"},
    {"path": ("A", "01"), "location_type": "AISLE", "name": "Pasillo 01"},
    {"path": ("A", "01", "E1"), "location_type": "SHELF", "name": "Estantería 1"},
    {"path": ("A", "01", "E1", "N1"), "location_type": "LEVEL", "name": "Nivel 1"},
    {"path": ("A", "01", "E1", "N1", "P01"), "location_type": "POSITION"},
    {"path": ("A", "01", "E1", "N1", "P02"), "location_type": "POSITION"},
    {"path": ("A", "01", "E1", "N2"), "location_type": "LEVEL", "name": "Nivel 2"},
    {"path": ("A", "01", "E1", "N2", "P01"), "location_type": "POSITION"},
    {"path": ("A", "01", "E1", "N2", "P02"), "location_type": "POSITION"},
    {
        "path": ("RECEPCION",),
        "location_type": "SPECIAL",
        "special_purpose": "RECEIVING",
        "name": "Playa de recepción",
    },
    {
        "path": ("INSPECCION",),
        "location_type": "SPECIAL",
        "special_purpose": "INSPECTION",
        "name": "Área de inspección",
    },
    {
        "path": ("AVERIADOS",),
        "location_type": "SPECIAL",
        "special_purpose": "DAMAGED",
        "name": "Mercadería dañada",
    },
    # Etapa 5: staging area where picked goods wait for dispatch.
    {
        "path": ("DESPACHO",),
        "location_type": "SPECIAL",
        "special_purpose": "DISPATCH",
        "name": "Área de despacho",
    },
    # Etapa 6: where returned shipments are received (always as INSPECTION stock).
    {
        "path": ("DEVOLUCIONES",),
        "location_type": "SPECIAL",
        "special_purpose": "RETURNS",
        "name": "Devoluciones",
    },
)


def seed_warehouses_demo() -> dict[str, int]:
    """Create the demo warehouses and locations if missing, and commit.

    A newly created warehouse gets ``settings.default_receiving_location_id`` pointing to its
    RECEIVING location; existing warehouses are left untouched.
    """
    created = {"warehouses": 0, "locations": 0}
    session = db.session
    try:
        for data in WAREHOUSES:
            warehouse = session.scalar(sa.select(Warehouse).where(Warehouse.code == data["code"]))
            is_new = warehouse is None
            if warehouse is None:
                warehouse = Warehouse(**data, is_active=True, settings={})
                session.add(warehouse)
                session.flush()
                created["warehouses"] += 1

            by_full_code: dict[str, Location] = {}
            for spec in LOCATIONS:
                path = spec["path"]
                full_code = "/".join((warehouse.code, *path))
                location = session.scalar(
                    sa.select(Location).where(
                        Location.warehouse_id == warehouse.id, Location.full_code == full_code
                    )
                )
                if location is None:
                    parent_full_code = "/".join((warehouse.code, *path[:-1]))
                    parent = by_full_code.get(parent_full_code) if len(path) > 1 else None
                    location = Location(
                        warehouse_id=warehouse.id,
                        parent_id=parent.id if parent is not None else None,
                        location_type=spec["location_type"],
                        special_purpose=spec.get("special_purpose"),
                        code=path[-1],
                        full_code=full_code,
                        name=spec.get("name"),
                        is_storable=spec["location_type"] in STORABLE_LOCATION_TYPES,
                    )
                    session.add(location)
                    session.flush()
                    created["locations"] += 1
                by_full_code[full_code] = location

            if is_new:
                receiving = by_full_code[f"{warehouse.code}/RECEPCION"]
                warehouse.settings = {
                    **warehouse.settings,
                    "default_receiving_location_id": str(receiving.id),
                }
        session.commit()
    except Exception:
        session.rollback()
        raise
    return created
