"""Etapa 9: every relevant operation leaves its audit event (written by PostgreSQL triggers).

Read-only checks over the dataset built once through the real API (``world`` fixture).
"""

from __future__ import annotations

import uuid
from collections import Counter

import pytest

from tests.audit_helpers import audit_rows, entity_rows, get

# entity_type -> expected ``<table>.created`` rows exist after the world flow
OPERATIONS = {
    "products": "alta de producto",
    "product_lots": "alta de lote (recepción con lote)",
    "product_serials": "alta de series (recepción con series)",
    "warehouses": "alta de depósito",
    "locations": "alta de ubicación",
    "receipt_orders": "orden de recepción",
    "receipts": "recepción",
    "receipt_lines": "línea de recepción",
    "receipt_discrepancies": "discrepancia de recepción",
    "inventory_movements": "movimiento de inventario",
    "inventory_reservations": "reserva",
    "operation_requests": "solicitud de pedido",
    "request_approvals": "aprobación",
    "orders": "pedido",
    "order_lines": "línea de pedido",
    "picking_orders": "orden de preparación",
    "picking_lines": "línea de preparación",
    "carriers": "transportista",
    "carrier_services": "servicio de transportista",
    "shipments": "envío",
    "shipment_packages": "paquete",
    "shipment_items": "ítem de envío",
    "dispatches": "despacho",
    "delivery_attempts": "intento de entrega",
    "incidents": "incidencia",
}


@pytest.fixture(scope="module")
def rows(world):
    """Audit rows produced by the API calls of the world (not by the demo seed)."""
    return audit_rows(world["app"], "id > :pre", pre=world["pre_audit_id"])


@pytest.mark.parametrize("entity_type", sorted(OPERATIONS))
def test_operation_generates_its_creation_event(world, rows, entity_type):
    created = [r for r in rows if r["entity_type"] == entity_type and r["operation"] == "INSERT"]
    assert created, f"sin evento de auditoría para: {OPERATIONS[entity_type]}"
    for row in created:
        assert row["event_type"] == f"{entity_type}.created"
        assert row["status_from"] is None
        assert row["changes"], "el INSERT registra los valores nuevos"


def test_every_api_row_is_attributed(world, rows):
    """actor, source, request_id and ip on every row written while serving API requests."""
    assert len(rows) > 100
    admin_id = _user_id(world, "admin@trace.local")
    assert {r["source"] for r in rows} == {"API"}
    assert {r["actor_type"] for r in rows} == {"USER"}
    actors = {r["actor_user_id"] for r in rows}
    assert admin_id in actors and actors <= _all_user_ids(world)
    assert all(r["actor_user_id"] is not None for r in rows)
    assert all(r["request_id"] for r in rows)
    assert {r["ip_address"] for r in rows} == {"127.0.0.1"}
    assert {r["operation"] for r in rows} == {"INSERT", "UPDATE", "DELETE"}


def test_customer_of_the_row_is_recorded(world, rows):
    andina, plata = uuid.UUID(str(world["andina"])), uuid.UUID(str(world["plata"]))
    for table in (
        "products",
        "orders",
        "shipments",
        "incidents",
        "receipts",
        "inventory_movements",
    ):
        scoped = [r for r in rows if r["entity_type"] == table]
        assert scoped and all(r["customer_id"] in (andina, plata) for r in scoped), table
    plata_products = [
        r for r in rows if r["entity_type"] == "products" and r["customer_id"] == plata
    ]
    assert [r["entity_id"] for r in plata_products] == [uuid.UUID(world["plata_product"])]
    # Global entities (no customer): warehouses, carriers.
    assert all(
        r["customer_id"] is None for r in rows if r["entity_type"] in ("warehouses", "carriers")
    )


def test_request_id_is_the_one_the_client_receives(world):
    """The audited request id is the response's ``X-Request-ID`` (traceable from client logs)."""
    client = world["client"]
    response = client.post(
        "/api/v1/products",
        json={
            "sku": f"E9-RID-{world['tag']}",
            "name": "Con request id",
            "unit_of_measure": "UNIT",
            "customer_id": str(world["andina"]),
        },
        headers={**world["headers"]["admin"], "X-Request-ID": f"qa-rid-{world['tag']}"},
    )
    assert response.status_code == 201, response.get_json()
    assert response.headers["X-Request-ID"] == f"qa-rid-{world['tag']}"
    found = entity_rows(world["app"], "products", response.get_json()["id"])
    assert len(found) == 1
    assert found[0]["request_id"] == f"qa-rid-{world['tag']}"
    assert found[0]["actor_user_id"] == _user_id(world, "admin@trace.local")


def test_shipment_status_transitions_are_chained(world):
    history = entity_rows(world["app"], "shipments", world["shipA"])
    assert history[0]["event_type"] == "shipments.created"
    assert history[0]["status_from"] is None and history[0]["status_to"]
    transitions = [r for r in history if r["event_type"] == "shipments.status_changed"]
    assert transitions, "el envío cambió de estado"
    previous = history[0]["status_to"]
    for row in history[1:]:
        if row["event_type"] == "shipments.status_changed":
            assert row["status_from"] == previous
            assert row["status_to"] != row["status_from"]
            assert set(row["changes"]["status"]) == {"old", "new"}
            assert row["changes"]["status"]["new"] == row["status_to"]
            previous = row["status_to"]
        else:
            assert row["status_from"] is None and row["status_to"] is None
    assert previous == "DELIVERED"
    # Shipment B went the other way.
    final_b = [r for r in entity_rows(world["app"], "shipments", world["shipB"]) if r["status_to"]][
        -1
    ]
    assert final_b["status_to"] in ("RETURNED", "FAILED_DELIVERY")


def test_order_and_incident_status_changes(world):
    order = [r for r in entity_rows(world["app"], "orders", world["order"]) if r["status_to"]]
    assert order[0]["event_type"] == "orders.created"
    assert [r["status_from"] for r in order[1:]] == [r["status_to"] for r in order[:-1]]
    assert order[-1]["status_to"] in (
        "SHIPPED",
        "PARTIALLY_SHIPPED",
        "DELIVERED",
        "PARTIALLY_DELIVERED",
        "COMPLETED",
    )
    incident = entity_rows(world["app"], "incidents", world["inc1"])
    assert incident[0]["event_type"] == "incidents.created"
    assert incident[0]["status_to"] == "OPEN"


def test_updates_record_only_changed_columns(world, rows):
    updates = [r for r in rows if r["operation"] == "UPDATE"]
    assert updates
    for row in updates:
        assert row["changes"], row
        for column, change in row["changes"].items():
            assert set(change) == {"old", "new"}, (row["entity_type"], column)
            assert change["old"] != change["new"]
        # Noise columns never appear.
        assert not {"updated_at", "row_version"} & set(row["changes"])
    inserts = [r for r in rows if r["operation"] == "INSERT"]
    assert not any({"updated_at", "row_version"} & set(r["changes"]) for r in inserts)


def test_password_hash_never_in_changes(world, rows):
    """Passwords/tokens are redacted everywhere: only the column name is kept."""
    users = [r for r in audit_rows(world["app"]) if r["entity_type"] == "users"]
    assert users
    inserts = [r for r in users if r["operation"] == "INSERT"]
    assert inserts and all("password_hash" in r["redacted_columns"] for r in inserts)
    every = audit_rows(world["app"])
    for row in every:
        assert "password_hash" not in row["changes"], row["entity_type"]
        flat = str(row["changes"])
        assert "argon2" not in flat and "$argon" not in flat and "$2b$" not in flat
    assert not any("token_hash" in r["changes"] or "secret" in "".join(r["changes"]) for r in every)


def test_login_is_audited_with_the_user_as_actor(world):
    """``users.last_login_at`` changes at login: attributed to the user logging in."""
    admin_id = _user_id(world, "admin@trace.local")
    logins = [
        r
        for r in entity_rows(world["app"], "users", admin_id)
        if r["operation"] == "UPDATE" and "last_login_at" in r["changes"]
    ]
    assert logins
    assert all(r["actor_user_id"] == admin_id and r["source"] == "API" for r in logins)


def test_seed_rows_before_the_api_calls_are_system(world):
    """The demo seed (no request context) is attributed by fallback: no actor, SYSTEM, UNKNOWN."""
    seeded = audit_rows(world["app"], "id <= :pre", pre=world["pre_audit_id"])
    assert seeded
    assert Counter((r["source"], r["actor_type"]) for r in seeded) == {
        ("UNKNOWN", "SYSTEM"): len(seeded)
    }


def test_world_chain_is_valid_through_the_api(world):
    result = get(world["client"], "/audit/integrity", world["headers"]["auditor"], last=10000)
    assert result["ok"] is True and result["first_broken"] is None
    assert result["checked"] >= 150


def _user_id(world, email: str):
    from tests.audit_helpers import sql

    return uuid.UUID(str(sql(world["app"], "SELECT id FROM users WHERE email = :e", e=email)))


def _all_user_ids(world):
    from tests.audit_helpers import audit_rows as _rows

    return {r["entity_id"] for r in _rows(world["app"], "entity_type = 'users'")}
